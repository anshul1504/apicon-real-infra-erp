"""⭐ Statutory compliance calendar (India): GST, TDS, PF, ESI, PT, quarterly TDS returns, advance tax and annual filings.

Due dates follow the standard statutory calendar; a filing is marked done with its acknowledgement / challan no. The calendar is a
reminder and audit trail, not a filing — returns are still filed on the GST / TRACES / EPFO / ESIC portals.
"""
import calendar
from datetime import date, timedelta

from core.services import DomainError, audit, business_date
from .report_models import ComplianceFiling

# code: (label, frequency, law / portal)
FORMS = {
    'tds_challan': ('TDS / TCS deposit (challan 281)', 'monthly', 'Income-tax · sec 192 / 194C / 194Q — 7th of next month (30 Apr for March)'),
    'gstr1': ('GSTR-1 outward supplies', 'monthly', 'GST portal — 11th of next month'),
    'gstr3b': ('GSTR-3B summary + GST payment', 'monthly', 'GST portal — 20th of next month'),
    'pf_ecr': ('PF ECR + payment', 'monthly', 'EPFO — 15th of next month'),
    'esi': ('ESI contribution', 'monthly', 'ESIC — 15th of next month'),
    'pt': ('Professional tax', 'monthly', 'State PT — last day of next month (check your state rule)'),
    'q26': ('26Q TDS return (non-salary)', 'quarterly', 'TRACES — 31 Jul / 31 Oct / 31 Jan / 31 May'),
    'q24': ('24Q TDS return (salary)', 'quarterly', 'TRACES — 31 Jul / 31 Oct / 31 Jan / 31 May'),
    'f16a': ('Form 16A to deductees', 'quarterly', 'TRACES — 15 days after the 26Q due date'),
    'adv_tax': ('Advance tax instalment', 'quarterly', 'Income-tax — 15 Jun / 15 Sep / 15 Dec / 15 Mar'),
    'f16': ('Form 16 to employees', 'annual', 'TRACES — 15 Jun'),
    'tax_audit': ('Tax audit report (3CA/3CD)', 'annual', 'Income-tax — 30 Sep'),
    'itr': ('Income-tax return (company)', 'annual', 'Income-tax — 31 Oct'),
    'gstr9': ('GSTR-9 annual return', 'annual', 'GST portal — 31 Dec after the FY'),
}


def _next_month(d): return date(d.year + (d.month == 12), d.month % 12 + 1, 1)
def _eom(d): return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])
def fy_start(d): return date(d.year if d.month >= 4 else d.year - 1, 4, 1)


def _quarter_label(q_start):
    fy = fy_start(q_start)
    return f'Q{(q_start.month - 4) % 12 // 3 + 1} FY {fy.year}-{str(fy.year + 1)[2:]}'


def due_items(start, end):
    """Every statutory due date falling between start and end (inclusive): [(form, period_start, period_label, due)]."""
    out = []
    m = date(start.year, start.month, 1) - timedelta(days=62)
    m = date(m.year, m.month, 1)
    while m <= end:
        n = _next_month(m)
        out += [('tds_challan', m, f'{m:%b %Y}', date(n.year, 4, 30) if m.month == 3 else n.replace(day=7)),
                ('gstr1', m, f'{m:%b %Y}', n.replace(day=11)), ('gstr3b', m, f'{m:%b %Y}', n.replace(day=20)),
                ('pf_ecr', m, f'{m:%b %Y}', n.replace(day=15)), ('esi', m, f'{m:%b %Y}', n.replace(day=15)), ('pt', m, f'{m:%b %Y}', _eom(n))]
        if m.month in (4, 7, 10, 1):  # quarter starts
            q_due = {4: date(m.year, 7, 31), 7: date(m.year, 10, 31), 10: date(m.year + 1, 1, 31), 1: date(m.year, 5, 31)}[m.month]
            lbl = _quarter_label(m)
            out += [('q26', m, lbl, q_due), ('q24', m, lbl, q_due), ('f16a', m, lbl, q_due + timedelta(days=15))]
            adv = {4: date(m.year, 6, 15), 7: date(m.year, 9, 15), 10: date(m.year, 12, 15), 1: date(m.year, 3, 15)}[m.month]
            out.append(('adv_tax', m, lbl, adv))
        if m.month == 4:  # FY start → annual filings for the previous FY
            prev = date(m.year - 1, 4, 1); lbl = f'FY {prev.year}-{str(m.year)[2:]}'
            out += [('f16', prev, lbl, date(m.year, 6, 15)), ('tax_audit', prev, lbl, date(m.year, 9, 30)), ('itr', prev, lbl, date(m.year, 10, 31)),
                    ('gstr9', prev, lbl, date(m.year, 12, 31))]
        m = n
    return sorted({x for x in out if start <= x[3] <= end}, key=lambda x: (x[3], x[0]))


def calendar_for(entity, start, end, today=None):
    today = today or business_date()
    done = {(f.form, f.period): f for f in ComplianceFiling.objects.filter(entity=entity, period__gte=start - timedelta(days=550)).select_related('filed_by')}
    rows = []
    for form, period, lbl, due in due_items(start, end):
        f = done.get((form, period))
        state = 'filed' if f else 'overdue' if due < today else 'due_soon' if (due - today).days <= 7 else 'upcoming'
        rows.append({'form': form, 'label': FORMS[form][0], 'rule': FORMS[form][2], 'frequency': FORMS[form][1], 'period': period, 'periodLabel': lbl,
                     'due': due, 'state': state, 'daysLeft': (due - today).days, 'lateDays': max(0, ((f.filed_on if f else today) - due).days),
                     'filing': {'id': str(f.pk), 'filedOn': f.filed_on, 'ackNo': f.ack_no, 'amount': str(f.amount) if f.amount is not None else None,
                                'note': f.note, 'by': f.filed_by.get_full_name() or f.filed_by.username} if f else None})
    return rows


def mark(user, entity, form, period, filed_on, ack_no='', amount=None, note=''):
    if form not in FORMS: raise DomainError('Unknown filing', field_errors={'form': ['Unknown']})
    if filed_on > business_date(): raise DomainError('Filed date cannot be in the future', field_errors={'filedOn': ['Future date']})
    f, created = ComplianceFiling.objects.update_or_create(entity=entity, form=form, period=period,
                                                         defaults={'filed_on': filed_on, 'ack_no': ack_no, 'amount': amount, 'note': note, 'filed_by': user})
    audit('compliance_filed', actor=user, org_id=entity.org_id, object_type='compliance_filing', object_id=str(f.pk), data={'form': form, 'period': str(period), 'ackNo': ack_no})
    return f


def unmark(user, entity, form, period):
    f = ComplianceFiling.objects.filter(entity=entity, form=form, period=period).first()
    if not f: raise DomainError('Not marked as filed', code='NOT_FOUND', status=404)
    audit('compliance_unfiled', actor=user, org_id=entity.org_id, object_type='compliance_filing', object_id=str(f.pk), data={'form': form, 'period': str(period)})
    f.delete()


# ---- vendor payments due (payment calendar) ---------------------------------------------------------------------------
def payments_due(entity, start, end, today=None):
    """Approved supplier / contractor bills still payable whose due date falls in the window (or is already past).
    No due date on the bill: invoice + 45 days for MSME vendors (sec 43B(h) / MSMED Act), else invoice + 30 days."""
    from datetime import timedelta as td
    from decimal import Decimal
    from django.db.models import Sum
    from procurement.models import MaterialBill
    from contracts.models import ContractorBill, ContractorSettlement
    from .models import VendorPaymentLine
    today = today or business_date()
    lo = min(start, today) - td(days=365)
    rows = []

    def add(b, kind, bill_date, paid, reserved, link):
        due = b.due_date or bill_date + td(days=45 if b.vendor.msme_no else 30)
        if due > end or due < lo: return
        left = b.net_payable - paid - reserved
        if left <= Decimal('0.5'): return
        msme_limit = bill_date + td(days=45) if b.vendor.msme_no else None
        state = 'overdue' if due < today else 'due_soon' if (due - today).days <= 7 else 'upcoming'
        if due < start and state != 'overdue': return
        rows.append({'form': 'vendor_payment', 'label': f'Pay {b.vendor.legal_name}', 'rule': f'{kind} {b.document_no} · invoice {b.invoice_no}' + (' · MSME: pay within 45 days' if msme_limit else ''),
                     'frequency': 'payment', 'period': bill_date, 'periodLabel': f'{bill_date:%d %b %Y}', 'due': due, 'state': state, 'daysLeft': (due - today).days,
                     'lateDays': max(0, (today - due).days), 'amount': str(round(left, 2)), 'msme': bool(msme_limit), 'link': link, 'filing': None})

    for b in MaterialBill.objects.filter(entity=entity, status='posted', invoice_date__gte=lo - td(days=60)).select_related('vendor'):
        paid = VendorPaymentLine.objects.filter(material_bill=b, effective=True).aggregate(n=Sum('amount'))['n'] or 0
        add(b, 'Supplier bill', b.invoice_date, paid, 0, f'/procurement/billing/{b.pk}')
    for b in ContractorBill.objects.filter(entity=entity, status='posted', bill_date__gte=lo - td(days=60)).select_related('vendor'):
        res = ContractorSettlement.objects.filter(bill=b, kind='payment', status='in_review').aggregate(n=Sum('amount'))['n'] or 0
        add(b, 'Contractor bill', b.bill_date, b.paid_amount, res, f'/contracts/invoices/{b.pk}')
    return sorted(rows, key=lambda r: r['due'])


def send_reminders(today=None):
    """Daily: Accounts users get an in-app notification (and mail per their preference) for statutory filings and vendor payments
    due in 3 days, due today, or overdue. One notification per item per day."""
    from datetime import timedelta as td
    from core.models import LegalEntity
    from notify.services import _add
    from django.contrib.auth import get_user_model
    from iam.models import RoleAssignment
    today = today or business_date()
    sent = 0
    for e in LegalEntity.objects.filter(is_active=True):
        items = [r for r in calendar_for(e, today - td(days=183), today + td(days=3), today) if r['state'] != 'filed']
        items += payments_due(e, today, today + td(days=3), today)
        if not items: continue
        ids = (RoleAssignment.objects.filter(RoleAssignment.active_q(today), entity=e, role_id__in=['FINANCE_CHECKER', 'AP_AR_MAKER'])
               .values_list('user_id', flat=True))
        for u in get_user_model().objects.filter(pk__in=set(ids), is_active=True):
            for r in items:
                when = 'overdue by %d day(s)' % r['lateDays'] if r['state'] == 'overdue' else 'due today' if r['daysLeft'] == 0 else f"due in {r['daysLeft']} day(s)"
                title = f"{r['label']} — {when}"
                body = f"{e.code} · {r['periodLabel']} · due {r['due']:%d %b %Y}" + (f" · ₹{r['amount']}" if r.get('amount') else '')
                key = f"compliance:{e.pk}:{r['form']}:{r.get('link') or r['period']}:{today}"
                if _add(u, key, 'reminder', title, body, r.get('link') or '/accounts/compliance', 'warning' if r['state'] == 'overdue' else 'info'): sent += 1
    return sent
