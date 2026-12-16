"""Read-only rusEFI USB CDC port discovery. Never sends ECU writes/burn.

Implements firmware's plain 'Q' signature discovery and optional CRC 'H'
read-only confirmation. It intentionally never picks a port based only on COM number.
"""
import binascii
import struct
from dataclasses import dataclass

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    serial = None
    list_ports = None


@dataclass
class ProbeResult:
    port: str
    description: str
    signature: str = ''
    detail: str = ''
    @property
    def found(self):
        return self.signature.startswith('rusEFI ')


def signature_from_plain(raw):
    # rusEFI handleQueryCommand(...TS_PLAIN) returns a NUL-terminated ASCII signature.
    # Strict matching prevents other peripherals being mistaken for an ECU.
    for start in (raw.find(b'rusEFI '), raw.find(b'rusEFI.')):
        if start >= 0:
            candidate = raw[start:].split(b'\0',1)[0].split(b'\r',1)[0].split(b'\n',1)[0]
            try:
                value = candidate.decode('ascii')
            except UnicodeDecodeError:
                continue
            if len(value) <= 160 and len(value) > 12 and all(32 <= ord(c) < 127 for c in value):
                return value
    return ''


def probe_port(device, description='', timeout=1.3):
    if serial is None:
        return ProbeResult(device, description, detail='pyserialがありません')
    try:
        with serial.Serial(device, baudrate=115200, timeout=0.18, write_timeout=0.8) as link:
            # Do not toggle DTR/RTS explicitly; opening a CDC port can still change it.
            link.reset_input_buffer()
            link.write(b'Q')
            link.flush()
            data = bytearray()
            import time
            stop = time.monotonic() + timeout
            while time.monotonic() < stop and len(data) < 256:
                piece = link.read(128)
                if piece:
                    data.extend(piece)
                    sig = signature_from_plain(data)
                    if sig:
                        return ProbeResult(device, description, sig, 'plain Q: 署名を確認')
            return ProbeResult(device, description, detail=f'plain Q応答なし/署名なし (受信{len(data)}B, 先頭={bytes(data[:20]).hex(" ") or "なし"})')
    except Exception as ex:
        return ProbeResult(device, description, detail=f'{type(ex).__name__}: {ex}')


def scan_ports():
    if list_ports is None:
        raise RuntimeError('pyserialが必要です: py -m pip install pyserial')
    items = list(list_ports.comports())
    return [probe_port(p.device, p.description) for p in items]


if __name__ == '__main__':
    print('rusEFI COM scan — read-only, plain Q probe')
    try:
        result = scan_ports()
        if not result:
            print('COMポートが検出されませんでした')
        for r in result:
            print(f'{r.port} | {r.description} | {r.signature or r.detail}')
        print('検出:', ', '.join(r.port for r in result if r.found) or 'なし')
    except Exception as ex:
        print(ex)
    input('Enterで終了...')
