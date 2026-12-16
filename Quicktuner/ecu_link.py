"""rusEFI CRC-envelope serial interface; requires exact firmware .ini.

Safety: matching firmware INI required; single-cell VE/ignition writes with readback verification.
Burn is always explicit. v0.8.8 map edits/Burn were reported working on uaEFI PRO F7; v0.8.9 gauges need real-ECU validation.
"""
import binascii
import math
import re
import struct
from dataclasses import dataclass

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    serial = None
    list_ports = None


class ProtocolError(Exception):
    pass


def ports():
    return [p.device for p in list_ports.comports()] if list_ports else []


def _linevalue(text, key):
    m = re.search(r'^\s*' + re.escape(key) + r'\s*=\s*(.+)$', text, re.M | re.I)
    return m.group(1).split(';')[0].strip() if m else None


def _section(text, name):
    match = re.search(r'^\s*\[' + re.escape(name) + r'\]\s*$', text, re.M | re.I)
    if not match:
        raise ProtocolError(f'INIに[{name}]がありません')
    next_match = re.search(r'^\s*\[\w+\]\s*$', text[match.end():], re.M)
    return text[match.end():match.end() + next_match.start()] if next_match else text[match.end():]


@dataclass
class Field:
    page: int
    offset: int
    fmt: str
    count: int
    multiplier: float = 1.
    adder: float = 0.
    unresolved_display_scale: str = ""

    @property
    def width(self):
        return struct.calcsize('<' + self.fmt)

    @property
    def size(self):
        return self.count * self.width

    def decode(self, raw):
        if len(raw) != self.size:
            raise ProtocolError('取得したデータサイズが一致しません')
        return [x * self.multiplier + self.adder for x in struct.unpack('<' + self.fmt * self.count, raw)]

    def encode(self, val):
        base = (val - self.adder) / self.multiplier
        if self.fmt in ('B', 'b', 'H', 'h', 'I', 'i'):
            base = round(base)
        return struct.pack('<' + self.fmt, base)


TYPES = {'U08': 'B', 'S08': 'b', 'U16': 'H', 'S16': 'h', 'U32': 'I', 'S32': 'i', 'F32': 'f'}

def _split_ini_fields(value):
    """Split INI fields only on top-level commas; expressions contain commas."""
    result, buf = [], []
    braces = parens = 0
    quote = False
    for ch in value:
        if ch == '"':
            quote = not quote
        elif not quote:
            if ch == '{': braces += 1
            elif ch == '}': braces -= 1
            elif ch == '(': parens += 1
            elif ch == ')': parens -= 1
            elif ch == ',' and braces == 0 and parens == 0:
                result.append(''.join(buf).strip())
                buf = []
                continue
        buf.append(ch)
    if quote or braces or parens:
        raise ProtocolError('INIの括弧・引用符が閉じられていません')
    result.append(''.join(buf).strip())
    return result




def _field(section, name, page, length=None):
    line = _linevalue(section, name)
    if not line:
        raise ProtocolError(f'INIに{name}がありません')
    parts = _split_ini_fields(line)
    if len(parts) < 3 or parts[0].lower() not in ('array', 'scalar'):
        raise ProtocolError(f'{name}のINI形式が未対応')
    if parts[1] not in TYPES:
        raise ProtocolError(f'{name}: データ型 {parts[1]} は未対応')
    try:
        offset = int(parts[2], 0)
    except ValueError as exc:
        raise ProtocolError(f'{name}のオフセットが数値ではありません') from exc
    cnt = 1
    idx = 3
    if parts[0].lower() == 'array':
        m = re.fullmatch(r'\[\s*(\d+)(?:\s*x\s*(\d+))?\s*\]', parts[3], re.I)
        if not m:
            raise ProtocolError(f'{name}の配列次元が未対応')
        cnt = int(m.group(1)) * int(m.group(2) or 1)
        idx = 4
    if length and cnt != length:
        raise ProtocolError(f'{name}の要素数が異なります: {cnt}')
    # INI multiplicative display scaling and additive translation.
    # Expressions are refused so a different build cannot be guessed at.
    factor = 1.
    adder = 0.
    if len(parts) > idx + 1:
        try:
            factor = float(parts[idx + 1].strip(' {}'))
            adder = float(parts[idx + 2].strip(' {}'))
        except (ValueError, IndexError) as exc:
            # rusEFI uses expressions that depend on tune settings for the VE
            # Y-axis unit (e.g. metric kPa vs psi or load mode).  The binary
            # bins are still readable; do NOT assume dynamic DISPLAY scaling.
            if name in ('veLoadBins', 'ignitionLoadBins', 'lambdaLoadBins') and len(parts) > idx + 2 and parts[idx + 2].strip(' {}') in ('0', '0.0'):
                dynamic = parts[idx + 1]
                factor, adder = 1., 0.
            else:
                expr = parts[idx + 1] if len(parts) > idx + 1 else '(missing)'
                raise ProtocolError(f'{name}の換算式は未対応です: {expr[:180]}') from exc
    if factor == 0:
        raise ProtocolError('ゼロ換算率')
    return Field(page, offset, TYPES[parts[1]], cnt, factor, adder, dynamic if 'dynamic' in locals() else '')


def _output_field(section, name):
    line = _linevalue(section, name)
    if not line:
        raise ProtocolError(f'OutputChannelsに{name}がありません')
    parts = _split_ini_fields(line)
    if len(parts) < 3 or parts[0] != 'scalar' or parts[1] not in TYPES:
        raise ProtocolError(f'{name}: OutputChannels型に非対応')
    off = int(parts[2], 0)
    mult, add = 1., 0.
    if len(parts) >= 6:
        try:
            mult, add = float(parts[4].strip(' {}')), float(parts[5].strip(' {}'))
        except ValueError as exc:
            raise ProtocolError(f'{name}: 換算式に非対応') from exc
    return Field(0, off, TYPES[parts[1]], 1, mult, add)


class Definition:
    def __init__(self, path, expected_cells=256):
        with open(path, encoding='utf-8-sig', errors='replace') as file:
            txt = file.read()
        const = _section(txt, 'Constants')
        self.signature = (_linevalue(const, 'signature') or _linevalue(txt, 'signature') or '').strip('"')
        if not self.signature.startswith('rusEFI ') and not self.signature.startswith('rusEFI.'):
            raise ProtocolError('INIのファームウェア署名を読み取れません')
        # Field declarations in [Constants] might use `page = 1` switches.
        page = 0
        defs = {}
        for raw in const.splitlines():
            line = raw.split(';')[0].strip()
            m = re.match(r'^page\s*=\s*(\d+)\s*$', line)
            if m:
                page = int(m.group(1)) - 1  # INI page 1 -> protocol page 0
                continue
            m = re.match(r'^(veTable|veRpmBins|veLoadBins|ignitionTable|ignitionRpmBins|ignitionLoadBins|lambdaLoadBins|lambdaRpmBins)\s*=', line)
            if m:
                defs[m.group(1)] = _field(line, m.group(1), page,
                                           expected_cells if m.group(1) in ('veTable', 'ignitionTable') else None)
        if not {'veTable', 'veRpmBins', 'veLoadBins'}.issubset(defs):
            raise ProtocolError('INIのVEテーブル/軸定義が不足しています')
        if not {'ignitionTable','ignitionRpmBins','ignitionLoadBins'}.issubset(defs):
            raise ProtocolError('INIの点火マップ・軸定義が不足しています')
        self.ignition = defs['ignitionTable']
        self.ignition_rpm_bins = defs['ignitionRpmBins']
        self.ignition_load_bins = defs['ignitionLoadBins']
        # Explicit, firmware-matched lambda table.  The INI's display scale is
        # conditional on the TunerStudio lambda/AFR preference.  Its raw bytes
        # are ALWAYS 0.1 gasoline AFR: 147 => 14.7 AFR => lambda 1.0.
        # Never evaluate or use the TunerStudio display preference here.
        source = re.search(r'^\s*lambdaTable\s*=\s*(.+)$', const, re.M)
        if not source:
            raise ProtocolError('lambdaTable定義がありません')
        spec = _split_ini_fields(source.group(1).split(';')[0].strip())
        if not (len(spec) >= 7 and spec[0] == 'array' and spec[1] == 'U08'
                and spec[2] == '9416' and spec[3] == '[16x16]'
                and spec[6] == '0'):
            raise ProtocolError('未検証のlambdaTable定義です。AFR書込は使用できません')
        if not {'lambdaRpmBins','lambdaLoadBins'}.issubset(defs):
            raise ProtocolError('目標AFRの軸定義が不足しています')
        self.afr = Field(0, 9416, 'B', 256, 0.1, 0)
        self.afr_rpm_bins = defs['lambdaRpmBins']
        self.afr_load_bins = defs['lambdaLoadBins']
        self.ve = defs['veTable']
        self.rpm_bins = defs['veRpmBins']
        self.load_bins = defs['veLoadBins']
        output = _section(txt, 'OutputChannels')
        self.rpm = _output_field(output, 'RPMValue')
        # rusEFI convention: MapPressure. No fallback to alternate ambiguous data.
        self.map = _output_field(output, 'MAPValue')
        # These are read-only live gauges. The EXACT matching firmware INI
        # provides offsets/types/scaling; a missing channel is not guessed.
        # correctedIgnitionAdvance is ignition timing after global correction
        # (before any per-cylinder trims), not the base ignition table value.
        self.live_fields = {'rpm': self.rpm, 'map': self.map}
        for key, channel in (
                ('timing', 'correctedIgnitionAdvance'),
                ('coolant', 'coolant'),
                ('tps', 'TPSValue'),
                ('intake', 'intake')):
            if _linevalue(output, channel) is not None:
                self.live_fields[key] = _output_field(output, channel)
        self.unavailable_live_channels = [
            channel for key, channel in (
                ('timing', 'correctedIgnitionAdvance'),
                ('coolant', 'coolant'),
                ('tps', 'TPSValue'),
                ('intake', 'intake'))
            if key not in self.live_fields]

        # Measured bank-1 oxygen sensor value on gasoline AFR scale.
        # Prefer the explicit gasoline-scale channel; older firmware can use
        # measured lambda x 14.7. Never substitute a target or bank-2 value.
        for channel, units, factor in (
                ('afrGasolineScale', ('afr',), 1.0),
                ('lambdaValue', ('', 'lambda', 'λ'), 14.7)):
            try:
                line = _linevalue(output, channel)
                if not line:
                    continue
                parts = _split_ini_fields(line)
                if len(parts) < 6 or parts[3].strip('"').lower() not in units:
                    raise ProtocolError('unsupported measured AFR units or scaling')
                field = _output_field(output, channel)
                if not (0 <= field.offset <= 65536-field.size and math.isfinite(field.multiplier)
                        and field.multiplier > 0 and math.isfinite(field.adder)):
                    raise ProtocolError('invalid measured AFR definition')
                field.multiplier *= factor
                field.adder *= factor
                if not (math.isfinite(field.multiplier) and math.isfinite(field.adder)):
                    raise ProtocolError('invalid converted AFR scaling')
                self.live_fields['measured_afr'] = field
                break
            except (ProtocolError, ValueError, OverflowError):
                continue
        else:
            self.unavailable_live_channels.append('afrGasolineScale/lambdaValue')


class ECU:
    def __init__(self, port, baud=115200):
        if serial is None:
            raise ProtocolError('pyserialが未インストールです')
        self.ser = serial.Serial(port, baudrate=baud, timeout=1.5, write_timeout=1.5)

    def close(self):
        self.ser.close()

    def _read(self, n):
        out = self.ser.read(n)
        if len(out) != n:
            raise ProtocolError(f'ECU応答タイムアウト ({len(out)}/{n} バイト)')
        return out

    def command(self, cmd, payload=b''):
        data = cmd + payload
        packet = struct.pack('>H', len(data)) + data + struct.pack('>I', binascii.crc32(data) & 0xffffffff)
        self.ser.write(packet)
        head = self._read(2)
        size = struct.unpack('>H', head)[0]
        if size < 1 or size > 8192:
            raise ProtocolError(f'ECU応答フレーム長が不正（先頭={head.hex(" " )}, 長さ={size}）。'
                                '通信先ポートまたはプロトコルが異なる可能性があります。')
        reply = self._read(size)
        crc = struct.unpack('>I', self._read(4))[0]
        if binascii.crc32(reply) & 0xffffffff != crc:
            raise ProtocolError('ECU応答CRC不一致')
        code, body = reply[0], reply[1:]
        if code not in (0, 4, 7):
            raise ProtocolError(f'ECU応答エラー 0x{code:02x}: {body[:40]!r}')
        return code, body

    def signature(self):
        _, result = self.command(b'S')
        return result.decode('ascii', 'replace').strip('\0 \r\n')

    def live(self, rpm, map_field):
        offset = min(rpm.offset, map_field.offset)
        end = max(rpm.offset + rpm.size, map_field.offset + map_field.size)
        if end-offset > 256:
            # Separate reads for widely spaced channels.
            a = self._output(rpm.offset, rpm.size)
            b = self._output(map_field.offset, map_field.size)
            return rpm.decode(a)[0], map_field.decode(b)[0]
        blob = self._output(offset, end-offset)
        return (rpm.decode(blob[rpm.offset-offset:rpm.offset-offset+rpm.size])[0],
                map_field.decode(blob[map_field.offset-offset:map_field.offset-offset+map_field.size])[0])

    def live_channels(self, channels):
        """Read INI-bound live scalar channels with only CRC-checked O commands.

        Nearby fields are batched into <=256-byte requests; distant fields
        (such as correctedIgnitionAdvance) use a separate read. No map/config
        writes take place. The same offset is never inferred across builds.
        """
        if not channels:
            return {}
        ordered = sorted(channels.items(), key=lambda kv: kv[1].offset)
        for name, field in ordered:
            if field.page != 0 or field.count != 1 or field.offset < 0 or field.size < 1:
                raise ProtocolError(f'ライブ値{name}のINI定義が未対応です')
        groups = []
        for name, field in ordered:
            end = field.offset + field.size
            if groups and end - groups[-1][0] <= 256 and field.offset <= groups[-1][1] + 32:
                groups[-1][1] = max(groups[-1][1], end)
                groups[-1][2].append((name, field))
            else:
                groups.append([field.offset, end, [(name, field)]])
        values = {}
        for first, end, items in groups:
            blob = self._output(first, end-first)
            for name, field in items:
                start = field.offset-first
                values[name] = field.decode(blob[start:start + field.size])[0]
        return values

    def _output(self, off, size):
        _, body = self.command(b'O', struct.pack('<HH', off, size))
        if len(body) != size:
            raise ProtocolError('出力データ長が一致しません')
        return body

    def read_field(self, field):
        buf = bytearray()
        for offset in range(0, field.size, 256):
            n = min(256, field.size - offset)
            _, result = self.command(b'R', struct.pack('<HHH', field.page, field.offset+offset, n))
            if len(result) != n:
                raise ProtocolError('設定データの読取長が一致しません')
            buf.extend(result)
        return bytes(buf)

    def read_ve_load_mode(self):
        """Read official INI bit fields: page1 offsets 456 and 1609.

        Return (fuel_algorithm, ve_override).  Only MAP-mode is safe for
        live MAP tracking.  No configuration values are written.
        """
        algorithm = self.read_field(Field(0, 456, 'B', 1))[0] & 0x07
        override = self.read_field(Field(0, 1609, 'B', 1))[0] & 0x03
        return int(algorithm), int(override)

    def read_ignition_load_mode(self):
        algorithm = self.read_field(Field(0,456,'B',1))[0] & 0x07
        override = self.read_field(Field(0,1636,'B',1))[0] & 0x07
        return int(algorithm), int(override)

    def read_afr_load_mode(self):
        algorithm = self.read_field(Field(0,456,'B',1))[0] & 0x07
        override = self.read_field(Field(0,1611,'B',1))[0] & 0x07
        return int(algorithm), int(override)

    def read_rpm_only(self, rpm_field):
        raw = self._output(rpm_field.offset, rpm_field.size)
        return rpm_field.decode(raw)[0]

    def write_one(self, field, index, value):
        raw = field.encode(value)
        offset = field.offset + field.width * index
        code, result = self.command(b'C', struct.pack('<HHH', field.page, offset, len(raw)) + raw)
        if code != 0:
            raise ProtocolError(f'ECUがセル書込を承認しませんでした（応答 0x{code:02x}）')
        _, check = self.command(b'R', struct.pack('<HHH', field.page, offset, len(raw)))
        if check != raw:
            raise ProtocolError('書込直後の読戻しが一致しません。変更を中止してください')

    def burn(self, page):
        code, _ = self.command(b'B', struct.pack('<H', page))
        if code != 4:
            raise ProtocolError(f'Burn成功応答ではありません（応答 0x{code:02x}）')
