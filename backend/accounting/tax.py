"""AC-06 GST working schedules (GSTR-1 outward, GSTR-2 inward reference, GSTR-3B summary) and ⭐ TDS / GST-TDS schedules.

These are reviewable working papers, not a filing: every row comes from an approved source document, is reconciled to the
posted ledger for the same month, and anything that does not tie stays visible as unresolved. Filing schema / portal upload
format is confirmed with the tax owner (SRS D-04); the approved snapshot exports the schedules as CSV.
"""
import re
from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum

from core.services import DomainError
from .models import GlAccount, VoucherLine, Voucher, Z
from .services import r2, s2, month_bounds

GSTIN_RE = re.compile(r'^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$')
PAN_RE = re.compile(r'^[A-Z]{5}\d{4}[A-Z]$')
STATES = {'27': 'Maharashtra', '29': 'Karnataka', '24': 'Gujarat', '07': 'Delhi', '09': 'Uttar Pradesh', '33': 'Tamil Nadu', '36': 'Telangana', '19': 'West Bengal',
          '08': 'Rajasthan', '23': 'Madhya Pradesh', '10': 'Bihar', '21': 'Odisha', '32': 'Kerala', '06': 'Haryana', '03': 'Punjab', '20': 'Jharkhand', '22': 'Chhattisgarh',
          '18': 'Assam', '30': 'Goa', '05': 'Uttarakhand', '02': 'Himachal Pradesh', '01': 'Jammu & Kashmir', '37': 'Andhra Pradesh'}
TOL = Decimal('1.00')  # rupee rounding tolerance per schedule total


def _gstin_ok(g): return bool(g and GSTIN_RE.match(g.strip().upper()))
def _state(g): return (g or '')[:2] if _gstin_ok(g) else ''


def _ledger(entity, start, end, codes, side):
    accts = list(GlAccount.objects.filter(entity=entity, code__in=codes).values_list('pk', flat=True))
    agg = VoucherLine.objects.filter(entity=entity, posted=True, on__range=(start, end), account_id__in=accts).aggregate(d=Sum('debit'), c=Sum('credit'))
    d, c = agg['d'] or Z, agg['c'] or Z
    return (c - d) if side == 'cr' else (d - c)


def _ledger_rows(entity, start, end, codes, known_refs):
    """Ledger lines on tax accounts that do not come from a document in the schedule — shown as unresolved."""
    out = []
    for L in VoucherLine.objects.filter(entity=entity, posted=True, on__range=(start, end), account__code__in=codes).select_related('voucher', 'account'):
        if L.voucher.source_ref and L.voucher.source_ref in known_refs: continue
        out.append({'voucherId': str(L.voucher_id), 'voucherNo': L.voucher.document_no, 'date': L.on, 'account': L.account.code, 'narrative': L.voucher.narrative,
                    'debit': s2(L.debit), 'credit': s2(L.credit), 'issue': 'Ledger entry without a schedule document (manual JV / other source)'})
    return out


def gst(entity, month):
    start, end = month_bounds(month)
    own = (entity.gstin or '').strip().upper()
    own_state = _state(own)
    issues = []
    if not _gstin_ok(own): issues.append({'issue': 'Company GSTIN missing or invalid — set it in Settings › Company', 'ref': entity.code})
    # ---- GSTR-1 outward: client certificates (works contract services, SAC 9954) ----
    from sales.models import ClientCertificate
    out_rows = []
    for c in ClientCertificate.objects.filter(entity=entity, status='approved', cert_date__range=(start, end)).select_related('bill__order', 'agreement', 'corrects'):
        o = c.bill.order
        gstin = (o.client_gstin or '').strip().upper()
        taxable = r2(c.certified_gross - c.withheld_gross + c.pv_amount)
        if c.corrects_id: taxable -= r2(c.corrects.certified_gross - c.corrects.withheld_gross + c.corrects.pv_amount)
        tax = r2(c.gst_amount - (c.corrects.gst_amount if c.corrects_id else Z))
        inter = bool(own_state and _state(gstin) and _state(gstin) != own_state)
        row = {'docType': 'note' if c.corrects_id else 'invoice', 'documentNo': c.document_no, 'certNo': c.cert_no, 'date': c.cert_date, 'client': o.client_name,
               'gstin': gstin, 'section': ('CDNR' if c.corrects_id else 'B2B') if _gstin_ok(gstin) else ('CDNUR' if c.corrects_id else 'B2CL'),
               'placeOfSupply': STATES.get(_state(gstin) or own_state, _state(gstin) or own_state), 'sac': '995421', 'rate': s2(o.gst_pct), 'taxable': s2(taxable),
               'igst': s2(tax if inter else Z), 'cgst': s2(Z if inter else r2(tax / 2)), 'sgst': s2(Z if inter else tax - r2(tax / 2)), 'tax': s2(tax),
               'link': f'/sales/certified/{c.pk}'}
        if gstin and not _gstin_ok(gstin): row['issue'] = 'Client GSTIN format invalid'
        if taxable and o.gst_pct and abs(r2(taxable * o.gst_pct / 100) - tax) > TOL: row['issue'] = f'Tax ≠ {o.gst_pct}% of taxable value'
        out_rows.append(row)
    out_tax = sum((Decimal(r['tax']) for r in out_rows), Z)
    # ---- GSTR-2 reference inward: supplier + contractor bills (ITC claimed only for posted bills) ----
    from procurement.models import MaterialBill
    from contracts.models import ContractorBill
    in_rows = []
    for b in MaterialBill.objects.filter(entity=entity, status__in=['posted', 'reversed'], invoice_date__range=(start, end)).select_related('vendor'):
        sign = -1 if b.status == 'reversed' else 1
        in_rows.append({'source': 'material', 'documentNo': b.document_no, 'invoiceNo': b.invoice_no, 'date': b.invoice_date, 'supplier': b.vendor.legal_name,
                        'gstin': (b.vendor.gstin or '').upper(), 'taxable': s2(sign * (b.subtotal + b.freight)), 'igst': s2(sign * b.igst), 'cgst': s2(sign * b.cgst),
                        'sgst': s2(sign * b.sgst), 'tax': s2(sign * (b.igst + b.cgst + b.sgst)), 'status': b.status, 'link': f'/procurement/bills/{b.pk}',
                        **({'issue': 'Supplier GSTIN missing / invalid — ITC at risk'} if not _gstin_ok(b.vendor.gstin) and (b.igst + b.cgst + b.sgst) else {})})
    for b in ContractorBill.objects.filter(entity=entity, status__in=['posted', 'paid'], bill_date__range=(start, end)).select_related('vendor'):
        if not b.gst_amount: continue
        g = (b.vendor.gstin or '').upper()
        inter = bool(own_state and _state(g) and _state(g) != own_state)
        in_rows.append({'source': 'contractor', 'documentNo': b.document_no, 'invoiceNo': b.invoice_no, 'date': b.bill_date, 'supplier': b.vendor.legal_name, 'gstin': g,
                        'taxable': s2(b.gross), 'igst': s2(b.gst_amount if inter else Z), 'cgst': s2(Z if inter else r2(b.gst_amount / 2)),
                        'sgst': s2(Z if inter else b.gst_amount - r2(b.gst_amount / 2)), 'tax': s2(b.gst_amount), 'status': b.status, 'link': f'/contracts/bills/{b.pk}',
                        **({'issue': 'Contractor GSTIN missing / invalid — ITC at risk'} if not _gstin_ok(g) else {})})
    itc = sum((Decimal(r['tax']) for r in in_rows), Z)
    # ---- GST-TDS credited by government clients (sec 51) ----
    tds_rows = []
    for c in ClientCertificate.objects.filter(entity=entity, status='approved', cert_date__range=(start, end)).select_related('bill__order'):
        for d in c.deductions or []:
            if d.get('code') == 'gst_tds' and Decimal(d.get('amount') or 0):
                tds_rows.append({'documentNo': c.document_no, 'date': c.cert_date, 'deductor': c.bill.order.client_name, 'gstin': c.bill.order.client_gstin, 'amount': s2(d['amount'])})
    gst_tds = sum((Decimal(r['amount']) for r in tds_rows), Z)
    # ---- reconciliation to ledger ----
    led_out = _ledger(entity, start, end, ['2100'], 'cr')
    led_itc = _ledger(entity, start, end, ['3600', '3601', '3602', '3603'], 'dr')
    led_tds = _ledger(entity, start, end, ['3611'], 'dr')
    recon = [{'item': 'Output tax (GSTR-1 / 3B 3.1a) vs ledger 2100', 'schedule': s2(out_tax), 'ledger': s2(led_out), 'difference': s2(out_tax - led_out), 'ok': abs(out_tax - led_out) <= TOL},
             {'item': 'Input tax credit (GSTR-2 reference / 3B 4A5) vs ledger 3600–3603', 'schedule': s2(itc), 'ledger': s2(led_itc), 'difference': s2(itc - led_itc), 'ok': abs(itc - led_itc) <= TOL},
             {'item': 'GST-TDS credit (sec 51) vs ledger 3611', 'schedule': s2(gst_tds), 'ledger': s2(led_tds), 'difference': s2(gst_tds - led_tds), 'ok': abs(gst_tds - led_tds) <= TOL}]
    refs = {r['documentNo'] for r in out_rows + in_rows + tds_rows}
    unposted = [{'ref': r['documentNo'], 'issue': 'Document in schedule but not yet in the ledger (module posting waiting)'}
                for r in out_rows + in_rows if not Voucher.objects.filter(entity=entity, source_ref=r['documentNo'], status__in=['posted', 'reversed']).exists()]
    unresolved = issues + [{'ref': r['documentNo'], 'issue': r['issue']} for r in out_rows + in_rows if r.get('issue')] + unposted
    ledger_only = _ledger_rows(entity, start, end, ['2100', '3600', '3601', '3602', '3603', '3611'], refs)
    out_igst = sum((Decimal(r['igst']) for r in out_rows), Z); in_igst = sum((Decimal(r['igst']) for r in in_rows), Z)
    out_cg = sum((Decimal(r['cgst']) for r in out_rows), Z); in_cg = sum((Decimal(r['cgst']) for r in in_rows), Z)
    out_sg = sum((Decimal(r['sgst']) for r in out_rows), Z); in_sg = sum((Decimal(r['sgst']) for r in in_rows), Z)
    summary = {'outward': {'taxable': s2(sum((Decimal(r['taxable']) for r in out_rows), Z)), 'igst': s2(out_igst), 'cgst': s2(out_cg), 'sgst': s2(out_sg), 'tax': s2(out_tax)},
               'itc': {'igst': s2(in_igst), 'cgst': s2(in_cg), 'sgst': s2(in_sg), 'tax': s2(itc)},
               'netPayable': s2(max(out_tax - itc, Z)), 'itcCarriedForward': s2(max(itc - out_tax, Z)), 'gstTdsCredit': s2(gst_tds),
               'cashAfterTdsCredit': s2(max(out_tax - itc - gst_tds, Z))}
    # ---- ⭐ reverse charge (3.1(d) paid in cash; ITC back in 4A(3)) ----
    from . import rcm
    rc = rcm.month(entity, start, end)
    summary['rcm'] = {'liability': rc['summary']['liability'], 'itc': rc['summary']['itc'], 'igst': rc['summary']['igst'], 'cgst': rc['summary']['cgst'], 'sgst': rc['summary']['sgst'],
                      'taxable': rc['summary']['taxable'], 'note': 'Pay RCM in cash (ITC cannot be used); claim back as ITC in the same return'}
    unresolved += [{'ref': r['selfInvoiceNo'], 'issue': 'RCM tax not yet paid (challan missing)'} for r in rc['rows'] if not r['paidChallan']]
    return {'period': {'from': start, 'to': end, 'label': f'{start:%b %Y}'}, 'gstin': own, 'state': STATES.get(own_state, own_state), 'gstr1': out_rows, 'gstr2': in_rows,
            'gstTds': tds_rows, 'gstr3b': summary, 'rcm': rc['rows'], 'reconciliation': recon, 'unresolved': unresolved, 'ledgerOnly': ledger_only,
            'reconciled': all(r['ok'] for r in recon) and not ledger_only and not unposted,
            'basis': 'Working schedules from approved client certificates (outward, SAC 9954 works contract), posted supplier / contractor bills (inward reference — match with the portal GSTR-2B before claiming) and GST-TDS deducted by government clients. One GSTIN per company; intra / inter-state by GSTIN state code.'}


def tds(entity, month):
    """⭐ TDS deducted by us (194C contractors, 194Q goods, 192 salary) and TDS deducted from us by clients (income tax 194C + GST-TDS)."""
    start, end = month_bounds(month)
    from contracts.models import ContractorBill
    from procurement.models import MaterialBill
    from hr.payroll_models import PayrollRun
    rows = []
    for b in ContractorBill.objects.filter(entity=entity, status__in=['posted', 'paid'], bill_date__range=(start, end), tds_amount__gt=0).select_related('vendor'):
        pan = (b.vendor.pan or '').upper()
        rows.append({'section': '194C', 'deductee': b.vendor.legal_name, 'pan': pan, 'documentNo': b.document_no, 'date': b.bill_date, 'base': s2(b.gross),
                     'tds': s2(b.tds_amount), 'rate': s2(b.tds_amount * 100 / b.gross) if b.gross else None, 'link': f'/contracts/bills/{b.pk}',
                     **({'issue': 'PAN missing / invalid — 20 % under s.206AA'} if not PAN_RE.match(pan) else {})})
    for b in MaterialBill.objects.filter(entity=entity, status='posted', invoice_date__range=(start, end), tds_amount__gt=0).select_related('vendor'):
        pan = (b.vendor.pan or '').upper()
        rows.append({'section': '194Q', 'deductee': b.vendor.legal_name, 'pan': pan, 'documentNo': b.document_no, 'date': b.invoice_date, 'base': s2(b.subtotal),
                     'tds': s2(b.tds_amount), 'rate': s2(b.tds_amount * 100 / b.subtotal) if b.subtotal else None, 'link': f'/procurement/bills/{b.pk}',
                     **({'issue': 'PAN missing / invalid'} if not PAN_RE.match(pan) else {})})
    for run in PayrollRun.objects.filter(entity=entity, status__in=['posted', 'published'], period_start__range=(start, end)):
        for L in run.lines.select_related('employee'):
            t = sum((Decimal(str(x.get('amount') or 0)) for x in L.deductions if x.get('code') == 'tds'), Z)
            if t:
                pan = (L.employee.pan or '').upper()
                rows.append({'section': '192', 'deductee': f'{L.employee.code} · {L.employee.first_name} {L.employee.last_name}'.strip(), 'pan': pan, 'documentNo': run.document_no,
                             'date': run.period_end, 'base': s2(L.gross), 'tds': s2(t), 'rate': None, 'link': f'/hr/payroll/{run.pk}',
                             **({'issue': 'PAN missing / invalid'} if not PAN_RE.match(pan) else {})})
    by = defaultdict(lambda: Z)
    for r in rows: by[r['section']] += Decimal(r['tds'])
    led_vendor = _ledger(entity, start, end, ['2110'], 'cr'); led_sal = _ledger(entity, start, end, ['2111'], 'cr')
    sched_vendor = by['194C'] + by['194Q']
    recon = [{'item': 'TDS 194C / 194Q vs ledger 2110', 'schedule': s2(sched_vendor), 'ledger': s2(led_vendor), 'difference': s2(sched_vendor - led_vendor), 'ok': abs(sched_vendor - led_vendor) <= TOL},
             {'item': 'TDS 192 (salary) vs ledger 2111', 'schedule': s2(by['192']), 'ledger': s2(led_sal), 'difference': s2(by['192'] - led_sal), 'ok': abs(by['192'] - led_sal) <= TOL}]
    # deducted from us by clients (claim against Form 26AS / GSTR-7 credit)
    from sales.models import ClientCertificate
    received = []
    for c in ClientCertificate.objects.filter(entity=entity, status='approved', cert_date__range=(start, end)).select_related('bill__order'):
        for d in c.deductions or []:
            if d.get('code') in ('income_tax_tds', 'gst_tds') and Decimal(d.get('amount') or 0):
                received.append({'kind': 'Income-tax TDS (194C, Form 26AS)' if d['code'] == 'income_tax_tds' else 'GST-TDS (sec 51, GSTR-7)', 'documentNo': c.document_no,
                                 'date': c.cert_date, 'deductor': c.bill.order.client_name, 'amount': s2(d['amount'])})
    due = (end.replace(day=28) + __import__('datetime').timedelta(days=10)).replace(day=7)
    q = (start.month - 4) % 12 // 3 + 1
    return {'period': {'from': start, 'to': end, 'label': f'{start:%b %Y}'}, 'rows': rows, 'bySection': [{'section': k, 'tds': s2(v)} for k, v in sorted(by.items())],
            'total': s2(sum(by.values(), Z)), 'reconciliation': recon, 'deductedFromUs': received, 'challanDue': due,
            'returnForms': f'Q{q}: 26Q (194C / 194Q) and 24Q (192)', 'unresolved': [{'ref': r['documentNo'], 'issue': r['issue']} for r in rows if r.get('issue')],
            'reconciled': all(r['ok'] for r in recon),
            'basis': 'TDS on posted contractor bills (194C), supplier bills (194Q) and posted payroll (192) by deduction date; deposit by the 7th of next month (challan ITNS 281); quarterly 26Q / 24Q.'}
