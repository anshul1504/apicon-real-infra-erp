"""Minimal, dependency-free .xlsx writer (Office Open XML) for TL-01 Tally batches: inline strings, numbers, a bold header.
Output is byte-for-byte deterministic for the same rows (fixed zip timestamps), so a re-export of a frozen batch is identical."""
import io
import zipfile
from datetime import date, datetime
from decimal import Decimal
from xml.sax.saxutils import escape

EPOCH = (1980, 1, 1, 0, 0, 0)


def _col(n):
    s = ''
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell(ref, v, bold=False):
    st = ' s="1"' if bold else ''
    if v is None or v == '': return f'<c r="{ref}"{st}/>'
    if isinstance(v, bool): v = 'Yes' if v else 'No'
    if isinstance(v, (int, float, Decimal)) and not bold: return f'<c r="{ref}"><v>{v}</v></c>'
    if isinstance(v, (date, datetime)): v = v.strftime('%d-%m-%Y')
    txt = escape(str(v)).replace('\n', '&#10;')
    return f'<c r="{ref}" t="inlineStr"{st}><is><t xml:space="preserve">{txt}</t></is></c>'


def _sheet(rows):
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
    for i, r in enumerate(rows, start=1):
        out.append(f'<row r="{i}">' + ''.join(_cell(f'{_col(j)}{i}', v, bold=(i == 1)) for j, v in enumerate(r, start=1)) + '</row>')
    out.append('</sheetData></worksheet>')
    return ''.join(out)


def workbook(sheets):
    """sheets: [(name, [header, *rows])] → bytes"""
    names = [escape(n[:31]) for n, _ in sheets]
    files = {
        '[Content_Types].xml': '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + ''.join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(1, len(sheets) + 1))
        + '</Types>',
        '_rels/.rels': '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        'xl/workbook.xml': '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
        + ''.join(f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(names, start=1)) + '</sheets></workbook>',
        'xl/_rels/workbook.xml.rels': '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + ''.join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1))
        + f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
        'xl/styles.xml': '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2"><font><sz val="10"/><name val="Calibri"/></font><font><b/><sz val="10"/><name val="Calibri"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
        '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
        '<cellXfs count="2"><xf fontId="0"/><xf fontId="1" applyFont="1"/></cellXfs></styleSheet>',
    }
    for i, (_, rows) in enumerate(sheets, start=1): files[f'xl/worksheets/sheet{i}.xml'] = _sheet(rows)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, body in files.items():
            info = zipfile.ZipInfo(name, EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, body.encode('utf-8'))
    return buf.getvalue()


def read_rows(content, sheet=1):
    """Read back inline-string / number cells (used by tests and acknowledgement round-trips)."""
    import re
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        xml = z.read(f'xl/worksheets/sheet{sheet}.xml').decode()
    rows = []
    for r in re.findall(r'<row [^>]*>(.*?)</row>', xml):
        cells = []
        for m in re.finditer(r'<c r="[A-Z]+\d+"[^>]*?(?:/>|>(.*?)</c>)', r):
            inner = m.group(1) or ''
            t = re.search(r'<t[^>]*>(.*?)</t>', inner) or re.search(r'<v>(.*?)</v>', inner)
            cells.append(t.group(1) if t else '')
        rows.append(cells)
    return rows
