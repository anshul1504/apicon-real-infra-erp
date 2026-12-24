"""⭐ GSTR-2B reconciliation: the portal's auto-drafted ITC statement vs posted supplier / contractor bills for the month.

Reads the GSTR-2B JSON (portal → Returns → GSTR-2B → Download JSON) or the Excel / CSV download (B2B sheet). Matches by supplier GSTIN +
invoice number (punctuation and leading zeros ignored). Results: matched · amount mismatch · in books only (supplier has not filed —
ITC at risk, hold payment / follow up) · in 2B only (bill not booked yet). Nothing is stored; the working can be re-run any time.
"""
import csv
import io
import json
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from core.services import DomainError

Z = Decimal('0')
TOL = Decimal('1.00')


def key(gstin, inv):
    s = re.sub(r'[^A-Z0-9]', '', (inv or '').upper())
    return (gstin or '').strip().upper(), re.sub(r'(?<!\d)0+(?=\d)', '', s)  # ST/0042 = ST-042 = ST42


def dec(v):
    try: return Decimal(str(v).replace(',', '').strip() or 0)
    except InvalidOperation: return Z


def _date(v):
    if hasattr(v, 'year'): return v.date() if hasattr(v, 'hour') else v
    for f in ('%d-%m-%Y', '%d/%m/%Y', '%Y-%m-%d', '%d-%b-%Y', '%d-%b-%y'):
        try: return datetime.strptime(str(v).strip(), f).date()
        except ValueError: pass
    return None


def parse_json(data):
    d = json.loads(data)
    docs = (d.get('data') or d).get('docdata') or d.get('docdata') or {}
    rows = []
    for sup in docs.get('b2b', []) + docs.get('b2ba', []):
        for inv in sup.get('inv', []):
            items = inv.get('items') or []
            rows.append({'gstin': sup.get('ctin', ''), 'supplier': sup.get('trdnm', ''), 'invoiceNo': inv.get('inum', ''), 'date': _date(inv.get('dt', '')),
                         'taxable': sum((dec(i.get('txval')) for i in items), Z) or dec(inv.get('txval')),
                         'igst': sum((dec(i.get('igst')) for i in items), Z) or dec(inv.get('igst')),
                         'cgst': sum((dec(i.get('cgst')) for i in items), Z) or dec(inv.get('cgst')),
                         'sgst': sum((dec(i.get('sgst')) for i in items), Z) or dec(inv.get('sgst')),
                         'itcAvailable': (inv.get('itcavl') or 'Y') != 'N', 'reverseCharge': inv.get('rev') == 'Y'})
    return rows


def _table_rows(table):
    """Find the header row (has 'GSTIN' and 'Invoice number'), then read the invoice rows under it."""
    table = [[str(c).strip() if c is not None else '' for c in r] for r in table]
    for hi, r in enumerate(table[:15]):
        low = [c.lower() for c in r]
        if any('gstin' in c for c in low) and any('invoice number' in c or c == 'invoice no' or 'invoice no.' in c for c in low):
            break
    else:
        raise DomainError('Could not find the GSTR-2B B2B header (GSTIN of supplier, Invoice number …). Upload the portal JSON or the B2B sheet.', code='BAD_FILE')
    head = [c.lower() for c in table[hi]]
    nxt = [c.lower() for c in table[hi + 1]] if hi + 1 < len(table) else []
    def col(*names, sub=None):
        for i, c in enumerate(head):
            if any(n in c for n in names): return i
        for i, c in enumerate(nxt):  # two-row headers (Tax amount → Integrated Tax / Central Tax …)
            if any(n in c for n in names): return i
        return None
    ci = {'gstin': col('gstin'), 'supplier': col('trade', 'legal name'), 'inv': col('invoice number', 'invoice no'), 'date': col('invoice date'),
          'taxable': col('taxable value'), 'igst': col('integrated tax', 'igst'), 'cgst': col('central tax', 'cgst'), 'sgst': col('state/ut tax', 'state tax', 'sgst'),
          'itc': col('itc availability'), 'rev': col('reverse charge')}
    if ci['gstin'] is None or ci['inv'] is None: raise DomainError('GSTIN / invoice number columns not found', code='BAD_FILE')
    get = lambda r, k: r[ci[k]] if ci[k] is not None and ci[k] < len(r) else ''
    rows = []
    for r in table[hi + 1:]:
        g = get(r, 'gstin').upper()
        if not re.match(r'^\d{2}[A-Z0-9]{13}$', g): continue
        rows.append({'gstin': g, 'supplier': get(r, 'supplier'), 'invoiceNo': get(r, 'inv'), 'date': _date(get(r, 'date')), 'taxable': dec(get(r, 'taxable')),
                     'igst': dec(get(r, 'igst')), 'cgst': dec(get(r, 'cgst')), 'sgst': dec(get(r, 'sgst')),
                     'itcAvailable': get(r, 'itc').strip().lower() not in ('no', 'n'), 'reverseCharge': get(r, 'rev').strip().lower() in ('yes', 'y')})
    return rows


def parse(up):
    name = (getattr(up, 'name', '') or '').lower()
    data = up.read()
    if name.endswith('.json') or data[:1] in (b'{', b'['): return parse_json(data)
    if name.endswith('.xlsx') or data[:4] == b'PK\x03\x04':
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = next((wb[n] for n in wb.sheetnames if n.strip().upper() == 'B2B'), wb.worksheets[0])
        return _table_rows(list(ws.iter_rows(values_only=True)))
    return _table_rows(list(csv.reader(io.StringIO(data.decode('utf-8-sig', errors='replace')))))


def reconcile(entity, month, up):
    from .tax import gst
    portal = parse(up)
    books = [r for r in gst(entity, month)['gstr2'] if Decimal(r['tax']) > 0]
    by_key = {}
    for b in books: by_key.setdefault(key(b['gstin'], b['invoiceNo']), []).append(b)
    out, seen = [], set()
    s2 = lambda v: f'{Decimal(v).quantize(Decimal("0.01"))}'
    for p in portal:
        k = key(p['gstin'], p['invoiceNo'])
        tax2b = p['igst'] + p['cgst'] + p['sgst']
        mine = by_key.get(k)
        if mine:
            seen.add(k)
            taxb = sum((Decimal(b['tax']) for b in mine), Z)
            diff = tax2b - taxb
            state = 'matched' if abs(diff) <= TOL else 'mismatch'
            b = mine[0]
            out.append({'state': state, 'gstin': p['gstin'], 'supplier': b['supplier'] or p['supplier'], 'invoiceNo': p['invoiceNo'], 'date': p['date'] or b['date'],
                        'tax2b': s2(tax2b), 'taxBooks': s2(taxb), 'difference': s2(diff), 'documentNo': b['documentNo'], 'link': b.get('link'),
                        'note': ('ITC not available per 2B' if not p['itcAvailable'] else 'Reverse charge' if p['reverseCharge'] else '')})
        else:
            out.append({'state': 'only_2b', 'gstin': p['gstin'], 'supplier': p['supplier'], 'invoiceNo': p['invoiceNo'], 'date': p['date'], 'tax2b': s2(tax2b),
                        'taxBooks': '0.00', 'difference': s2(tax2b), 'documentNo': None, 'link': None, 'note': 'Bill not booked — book it or check the period'})
    for b in books:
        if key(b['gstin'], b['invoiceNo']) in seen: continue
        out.append({'state': 'only_books', 'gstin': b['gstin'], 'supplier': b['supplier'], 'invoiceNo': b['invoiceNo'], 'date': b['date'], 'tax2b': '0.00',
                    'taxBooks': s2(b['tax']), 'difference': s2(-Decimal(b['tax'])), 'documentNo': b['documentNo'], 'link': b.get('link'),
                    'note': 'Not in 2B — supplier has not filed GSTR-1; ITC at risk, follow up / hold payment'})
    tot = lambda st, f: s2(sum((Decimal(r[f]) for r in out if r['state'] == st), Z))
    summary = {'portalInvoices': len(portal), 'bookInvoices': len(books), 'matched': sum(r['state'] == 'matched' for r in out),
               'mismatch': sum(r['state'] == 'mismatch' for r in out), 'onlyBooks': sum(r['state'] == 'only_books' for r in out),
               'only2b': sum(r['state'] == 'only_2b' for r in out), 'itcAtRisk': tot('only_books', 'taxBooks'), 'itcNotBooked': tot('only_2b', 'tax2b'),
               'itcSafe': tot('matched', 'taxBooks')}
    order = {'only_books': 0, 'mismatch': 1, 'only_2b': 2, 'matched': 3}
    return {'summary': summary, 'rows': sorted(out, key=lambda r: (order[r['state']], r['supplier'] or ''))}
