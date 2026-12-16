"""Write a standard TunerStudio MSQ from a firmware-matched INI and page-0 image.

No last-known MSQ template is used: all values are decoded from the ECU's
pre-edit page-0 snapshot. Most noMsqSave fields are excluded; the four display aliases present in
rusEFI's own saved MSQs are intentionally included. GPPWM note strings are
preserved. Only a complete conversion succeeds; ambiguous fields fail closed.
"""
from __future__ import annotations

import ast
from decimal import Decimal, ROUND_HALF_UP
from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET

from ecu_link import ProtocolError, TYPES, _section, _split_ini_fields, _linevalue

NS = 'http://www.msefi.com/:msq'
ET.register_namespace('', NS)

# These four noMsqSave fields are still serialized by the rusEFI tuner MSQ
# exporter. Their content aliases EXISTING page-0 bytes; no extra ECU data
# is created. All other transient/noMsqSave fields remain excluded.
DISPLAY_ALIASES_IN_MSQ = frozenset({
    'wueAnalyzeTargetTable', 'wueAnalyzeCltFuelCorr',
    'targetMixtureAdder1Display', 'targetMixtureAdder2Display',
})
# Only the four page-0 string notes seen in the matching official MSQ.
GPPWM_NOTES_IN_MSQ = frozenset({
    'gpPwmNote1', 'gpPwmNote2', 'gpPwmNote3', 'gpPwmNote4',
})


def _find_ternary(expr):
    depth = 0
    q = -1
    for i, c in enumerate(expr):
        if c == '(':
            depth += 1
        elif c == ')':
            depth -= 1
        elif c == '?' and depth == 0:
            q = i
            break
    if q < 0:
        return None
    # Skip nested ternaries while finding the matching colon.
    depth = 0
    nested = 0
    for i in range(q + 1, len(expr)):
        ch = expr[i]
        if ch == '(': depth += 1
        elif ch == ')': depth -= 1
        elif depth == 0 and ch == '?': nested += 1
        elif depth == 0 and ch == ':':
            if nested:
                nested -= 1
            else:
                return expr[:q], expr[q+1:i], expr[i+1:]
    raise ProtocolError('INI数式の三項条件が閉じられていません')


def _numeric(expr, variables):
    expr = expr.strip()
    if expr.startswith('{') and expr.endswith('}'):
        expr = expr[1:-1].strip()
    # Remove a balanced enclosing parenthesis to support nested ternaries.
    if expr.startswith('(') and expr.endswith(')'):
        depth = 0
        encloses = True
        for i, ch in enumerate(expr):
            depth += (ch == '(') - (ch == ')')
            if depth == 0 and i != len(expr)-1:
                encloses = False
                break
        if encloses:
            return _numeric(expr[1:-1], variables)
    tern = _find_ternary(expr)
    if tern:
        c, a, b = tern
        return _numeric(a if _numeric(c, variables) else b, variables)
    expr = expr.replace('&&', ' and ').replace('||', ' or ')
    expr = re.sub(r'(?<![!=<>])!(?!=)', ' not ', expr).strip()
    try:
        node = ast.parse(expr, mode='eval').body
    except SyntaxError as exc:
        raise ProtocolError(f'未対応のINI数式: {expr[:120]}') from exc
    def visit(n):
        if isinstance(n, ast.Constant) and type(n.value) in (int,float,bool):
            return n.value
        if isinstance(n, ast.Name) and n.id in variables:
            return variables[n.id]
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add,ast.Sub,ast.Mult,ast.Div)):
            l, r = visit(n.left), visit(n.right)
            return ({ast.Add: lambda:l+r, ast.Sub:lambda:l-r, ast.Mult:lambda:l*r, ast.Div:lambda:l/r}[type(n.op)])()
        if isinstance(n, ast.UnaryOp) and isinstance(n.op,(ast.USub,ast.UAdd,ast.Not)):
            v=visit(n.operand)
            return -v if isinstance(n.op,ast.USub) else (+v if isinstance(n.op,ast.UAdd) else not v)
        if isinstance(n, ast.BoolOp) and isinstance(n.op,(ast.And,ast.Or)):
            vals=[bool(visit(x)) for x in n.values]
            return all(vals) if isinstance(n.op,ast.And) else any(vals)
        if isinstance(n,ast.Compare) and len(n.ops)==1 and len(n.comparators)==1:
            l,r=visit(n.left),visit(n.comparators[0])
            return {ast.Eq:l==r,ast.NotEq:l!=r,ast.Lt:l<r,ast.Gt:l>r,ast.LtE:l<=r,ast.GtE:l>=r}.get(type(n.ops[0]),None)
        raise ProtocolError(f'未対応のINI数式要素: {expr[:120]}')
    value=visit(node)
    if not isinstance(value,(int,float,bool)):
        raise ProtocolError('INI数式の結果が数値ではありません')
    return float(value)


def _lookup_macro_options(defines, text):
    text = text.strip()
    if text.startswith('$'):
        name = text[1:]
        if name not in defines:
            raise ProtocolError(f'INI定義マクロがありません: {name}')
        text = defines[name]
    # Some generated rusEFI INI builds have a missing final quote on the
    # literal INVALID entry. Accept only that exact known harmless case.
    if text.count('\"') % 2 and text.endswith('\"INVALID'):
        text += '\"'
    parts = _split_ini_fields(text)
    # Explicit `0="name",22="another"` maps are sparse.
    options = {}
    for index, item in enumerate(parts):
        item = item.strip()
        m = re.fullmatch(r'(\d+)\s*=\s*(.+)', item)
        if m:
            value_id = int(m.group(1))
            label = m.group(2).strip().strip('"')
        else:
            value_id = index
            label = item.strip('"')
        options[value_id] = label
    return options


def _page_one_definitions(text):
    const = _section(text, 'Constants')
    defines={}
    for line in const.splitlines():
        m = re.match(r'^\s*#define\s+(\w+)\s*=\s*(.*)',line)
        if m: defines[m.group(1)] = m.group(2).split(';',1)[0].strip()
    fields=[]
    current_page=None
    for line in const.splitlines():
        n = re.match(r'^\s*page\s*=\s*(\d+)\b', line)
        if n:
            current_page=int(n.group(1))
            continue
        if current_page != 1:
            continue
        m = re.match(r'^\s*(\w+)\s*=\s*(bits|scalar|array|string)\s*,',line)
        if not m: continue
        name,kind=m.groups()
        parts=_split_ini_fields(line.split('=',1)[1].split(';',1)[0])
        # Some generated definitions have an optional blank field between
        # the type and offset (observed for i2c1_speed).
        if len(parts)>4 and parts[2]=='' and parts[3].strip().isdigit():
            parts.pop(2)
        # All transient fields except four official display aliases are
        # excluded. Keep the GPPWM notes, but not unreviewed string fields.
        if 'noMsqSave' in parts and name not in DISPLAY_ALIASES_IN_MSQ:
            continue
        if kind == 'string':
            if name not in GPPWM_NOTES_IN_MSQ:
                continue
            if len(parts) != 4 or parts[1] != 'ASCII':
                raise ProtocolError(f'{name}: 未検証の文字列定義')
        elif len(parts) < 3 or parts[1] not in TYPES:
            raise ProtocolError(f'{name}: 未対応のINI型')
        fields.append((name,kind,parts))
    return fields,defines


def _get(raw,offset,fmt,count=1):
    size=struct.calcsize('<'+fmt)*count
    if offset<0 or offset+size>len(raw):
        raise ProtocolError(f'設定イメージ領域外の読み取り：{offset}+{size}/{len(raw)}')
    return struct.unpack_from('<'+fmt*count,raw,offset)


def _environment(raw):
    return {
        'useMetricOnInterface': bool(_get(raw,12,'I')[0] & 2),
        'useLambdaOnInterface': bool(_get(raw,12,'I')[0] & 4),
        'fuelAlgorithm': _get(raw,456,'B')[0] & 7,
        'veOverrideMode': _get(raw,1609,'B')[0] & 3,
        'ignOverrideMode': _get(raw,1636,'B')[0] & 7,
        'afrOverrideMode': _get(raw,1611,'B')[0] & 7,
    }


def _format_lambda_table_raw(raw_value: int) -> str:
    """Match rusEFI's MSQ lambda table precision without losing the U08 value.

    INI: lambdaTable = U08, display scale 1/147 when lambda mode is on.
    rusEFI's reference exporter writes 3 fractional places at most (e.g.
    170 -> 1.156, 147 -> 1.0). The display 'digits' expression resolves
    to 2, but is NOT the MSQ serialization precision.

    Always verify the serialized value round-trips to exactly the same byte.
    """
    if not 0 <= raw_value <= 255:
        raise ProtocolError('lambdaTable: U08生値が範囲外です')
    displayed = Decimal(raw_value) / Decimal(147)
    formatted = f'{displayed:.3f}'.rstrip('0').rstrip('.')
    if '.' not in formatted:
        formatted += '.0'
    reconstructed = int((Decimal(formatted) * Decimal(147)).to_integral_value(rounding=ROUND_HALF_UP))
    if reconstructed != raw_value:
        raise ProtocolError(f'lambdaTable: 生値{raw_value}がMSQ丸めで{reconstructed}に変化します。Burn禁止')
    return formatted


def _format(value,digits):
    if digits.isdigit():
        return f'{value:.{min(10,int(digits))}f}'
    # Keep numeric precision even when the INI uses a UI expression for digits.
    return f'{value:.6g}'


def render_msq(ini_path: Path, signature: str, page0: bytes) -> bytes:
    """Convert exactly the ECU snapshot into a page-0 MSQ (no template)."""
    text=Path(ini_path).read_text(encoding='utf-8-sig',errors='replace')
    expected=_linevalue(text,'signature')
    if not expected or expected.strip('"')!=signature:
        raise ProtocolError('MSQ作成時のINI署名がECUと一致しません')
    page_size_match=re.search(r'^\s*pageSize\s*=\s*([\d]+)',text,re.M)
    if not page_size_match:
        raise ProtocolError('INIにpageSize定義がありません')
    page_size=int(page_size_match.group(1))
    if page_size != len(page0) or not 512 <= page_size <= 65535:
        raise ProtocolError(f'MSQ設定領域サイズ不一致: {len(page0)} / {page_size}')
    env=_environment(page0)
    fields,defines=_page_one_definitions(text)
    root=ET.Element(f'{{{NS}}}msq')
    ET.SubElement(root,f'{{{NS}}}page')
    page=ET.SubElement(root,f'{{{NS}}}page',{'number':'0','size':str(page_size)})
    written=0
    for name,kind,parts in fields:
        fmt=TYPES.get(parts[1],None)
        try:off=int(parts[2],0)
        except ValueError as exc:raise ProtocolError(f'{name}: オフセット不正') from exc
        attrib={'name':name}
        if kind=='bits':
            spec=re.fullmatch(r'\[(\d+):(\d+)\]',parts[3].strip())
            if not spec:
                raise ProtocolError(f'{name}: ビット定義を読めません')
            lo,hi=map(int,spec.groups())
            mask=(1<<(hi-lo+1))-1
            value=(_get(page0,off,fmt)[0] >> lo)&mask
            opts=_lookup_macro_options(defines,','.join(parts[4:]))
            if value not in opts:
                raise ProtocolError(f'{name}: INIに列挙値 {value} がありません')
            payload=f'"{opts[value]}"'
        elif kind=='string':
            size=int(parts[3])
            if not 1 <= size <= 65535 or off < 0 or off+size > len(page0):
                raise ProtocolError(f'{name}: 文字列領域外')
            # The official rusEFI MSQ stores notes as plain text, not as
            # quoted enumerations. XML metacharacters are escaped by ET.
            data=page0[off:off+size].split(b'\0',1)[0]
            if any(b < 32 or b > 126 for b in data):
                raise ProtocolError(f'{name}: ASCII以外の文字列を検出したためMSQ保存を中止')
            payload=data.decode('ascii')
        else:
            if kind=='array':
                dims=re.fullmatch(r'\[(\d+)(?:x(\d+))?\]',parts[3])
                if not dims:
                    raise ProtocolError(f'{name}: 配列形状不正')
                first=int(dims.group(1))
                second=int(dims.group(2)) if dims.group(2) else None
                # In the official MSQ, INI [columns x rows] is emitted as
                # rows=second, cols=first (e.g. [8x2] -> 2 rows x 8 cols).
                # A one-dimensional [16] array is 16 rows x 1 column.
                rows,cols=(second,first) if second is not None else (first,1)
                count=rows*cols
                attr_index=4
                attrib.update({'rows':str(rows),'cols':str(cols)})
            else:
                count=1
                attr_index=3
            if len(parts)<attr_index+6:
                raise ProtocolError(f'{name}: INI数値パラメータ不足')
            unit=parts[attr_index].strip().strip('"')
            scale=_numeric(parts[attr_index+1],env)
            translate=_numeric(parts[attr_index+2],env)
            digits=parts[attr_index+5].strip()
            if not 0 < abs(scale) < 1000000:
                raise ProtocolError(f'{name}: 不正な倍率')
            attrib.update({'digits':digits,'units':unit})
            raw_values = _get(page0,off,fmt,count)
            if name == 'lambdaTable' and env['useLambdaOnInterface']:
                # Check the precise field definition before using the rusEFI
                # U08 lambda encoding. Do not silently guess another layout.
                if (kind != 'array' or fmt != 'B' or count != 256 or
                        off != 9416 or abs(scale - 1 / 147) > 1e-12 or
                        translate != 0):
                    raise ProtocolError('lambdaTable: 未検証のECU定義を検出。MSQ作成中止')
                nums = [_format_lambda_table_raw(x) for x in raw_values]
            else:
                nums=[_format(x*scale+translate,digits) for x in raw_values]
            payload=nums[0] if count==1 else '\n'+'\n'.join('         '+' '.join(nums[i*cols:(i+1)*cols]) for i in range(rows))+'\n'
        el=ET.SubElement(page,f'{{{NS}}}constant',attrib)
        el.text=payload
        written+=1
    # Don't present a partial MSQ file as a restorable full ECU tune.
    if written < 1800:
        raise ProtocolError(f'MSQ定義が不足しています: {written}項目')
    d=re.search(r'\.(20\d{2})\.(\d{2})\.(\d{2})\.',signature)
    date=''.join(d.groups()) if d else 'unknown'
    ET.SubElement(root,f'{{{NS}}}versionInfo',{'firmwareInfo':date,'nPages':'1','signature':signature,'version':'5.0'})
    ET.SubElement(root,f'{{{NS}}}bibliography',{'author':'Quicktuner for rusEFI '+date,'writeDate':datetime.now().isoformat(timespec='seconds')})
    ET.SubElement(root,f'{{{NS}}}settings')
    ET.SubElement(root,f'{{{NS}}}userComments')
    xml=ET.tostring(root,encoding='utf-8',xml_declaration=True)
    ET.fromstring(xml)
    return xml


def save_before_burn(directory: Path, ini: Path, signature: str, snapshot: bytes):
    backup = directory/'backup'
    backup.mkdir(parents=True,exist_ok=True)
    data = render_msq(ini,signature,snapshot)
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S')
    # Exclusive creation: never overwrite even when two burns share a second.
    for suffix in range(1000):
        name=stamp+(f'_{suffix}' if suffix else '')
        path=backup/(name+'.msq')
        rawpath=backup/(name+'.bin')
        if path.exists() or rawpath.exists():
            continue
        # Preserve the exact primary configuration page as a second backup.
        # .bin is NOT directly importable by rusEFI tuner.
        try:
            with rawpath.open('xb') as f:
                f.write(snapshot);f.flush();os.fsync(f.fileno())
            with path.open('xb') as f:
                f.write(data);f.flush();os.fsync(f.fileno())
            parsed=ET.parse(path).getroot()
            if parsed.find('.//{*}versionInfo').attrib.get('signature') != signature:
                raise ProtocolError('バックアップMSQの署名検証に失敗しました')
            if rawpath.read_bytes()!=snapshot:
                raise ProtocolError('バックアップ生データの読み戻し照合に失敗しました')
            return path
        except FileExistsError:
            rawpath.unlink(missing_ok=True)
            continue
        except Exception:
            path.unlink(missing_ok=True)
            rawpath.unlink(missing_ok=True)
            raise
    raise ProtocolError('バックアップファイル名が重複しています')
