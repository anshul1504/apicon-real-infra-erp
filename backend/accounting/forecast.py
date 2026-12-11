"""AC-11 cash forecasting: scenarios (base / optimistic / stress) with an actual cut-off, time-phased lines by project and
category, assumptions stored on the scenario, drivers imported from project cash expectations, open payables / receivables and
the payroll run-rate. Approved scenarios are frozen — a revision is a new scenario; the ledger is never touched."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from assets.services import need, stamp, flow, transitions as base_transitions, editable
from core.models import Project
from core.services import DomainError, audit, business_date, check_version, next_document_no
from .models import VoucherLine, Z
from .services import r2, s2, bad, month_bounds
from .statements import line_map

CATEGORIES = {'client_receipts': ('in', 'Client receipts (RA bills, retention release)'), 'other_receipts': ('in', 'Other receipts (advances, interest)'),
              'contractor_payments': ('out', 'Sub-contractor payments'), 'supplier_payments': ('out', 'Material supplier payments'),
              'payroll': ('out', 'Salaries, PF / ESI / PT'), 'plant_hire': ('out', 'Plant & crane hire, fuel'), 'statutory': ('out', 'GST / TDS deposits'),
              'overheads': ('out', 'Site & head-office overheads'), 'capex': ('out', 'Capital expenditure'), 'financing': ('in', 'Loans / CC drawdown (−repayment)')}
SCENARIOS = ['base', 'optimistic', 'stress']


def months(start, n):
    out, d = [], start.replace(day=1)
    for _ in range(n):
        out.append(d)
        d = (d + timedelta(days=32)).replace(day=1)
    return out


def _lines_validate(s, rows):
    ms = set(months(s.horizon_start, s.horizon_months))
    pids = {str(p.pk): p for p in Project.objects.filter(entity_id=s.entity_id)}
    out = []
    for i, r in enumerate(rows):
        f = f'lines[{i}]'
        try: m = date.fromisoformat(str(r.get('month'))[:10]).replace(day=1)
        except ValueError: raise bad('Month must be YYYY-MM-01', f)
        if m not in ms: raise bad(f'{m:%b %Y} is outside the forecast horizon', f)
        if m < s.actual_cutoff.replace(day=1): raise bad(f'{m:%b %Y} is before the actual cut-off — actuals come from the ledger', f)
        if r.get('category') not in CATEGORIES: raise bad('Choose a category', f)
        amt = r2(r.get('amount'))
        if amt < 0 and r['category'] != 'financing': raise bad('Enter amounts as positive numbers (direction comes from the category)', f)
        pid = str(r.get('projectId') or '') or None
        if pid and pid not in pids: raise bad('Project belongs to another company', f)
        out.append({'month': m.isoformat(), 'category': r['category'], 'projectId': pid, 'project': pids[pid].code if pid else '', 'amount': s2(amt),
                    'driver': (r.get('driver') or 'manual')[:30], 'note': (r.get('note') or '')[:300]})
    return out


@transaction.atomic
def scenario_create(user, authz, entity, d):
    from .models import ForecastScenario
    cutoff = d.get('actual_cutoff') or business_date()
    s = ForecastScenario(org_id=entity.org_id, entity=entity, name=(d.get('name') or '').strip()[:120], kind=d.get('kind') or 'base', actual_cutoff=cutoff,
                         horizon_start=(d.get('horizon_start') or cutoff).replace(day=1), horizon_months=int(d.get('horizon_months') or 6),
                         assumptions=(d.get('assumptions') or '').strip(), created_by=user, updated_by=user)
    need(authz, s, 'create_draft')
    if not s.name: raise bad('Name the scenario', 'name')
    if s.kind not in SCENARIOS: raise bad('Choose base, optimistic or stress', 'kind')
    if not 1 <= s.horizon_months <= 24: raise bad('Horizon is 1 to 24 months', 'horizonMonths')
    if s.actual_cutoff > business_date(): raise bad('Actual cut-off cannot be in the future', 'actualCutoff')
    s.lines = _lines_validate(s, d.get('lines') or [])
    s.document_no = next_document_no(entity, ForecastScenario.DOC_TYPE, cutoff)
    s.save()
    audit('forecast.create', s, actor=user)
    return s


@transaction.atomic
def scenario_update(user, authz, s, version, d):
    from .models import ForecastScenario
    s = ForecastScenario.objects.select_for_update().get(pk=s.pk)
    editable(user, authz, s, version, maker_only=False)
    for k in ('name', 'assumptions', 'kind'):
        if k in d: setattr(s, k, (d[k] or '').strip() if isinstance(d[k], str) else d[k])
    if 'horizon_months' in d: s.horizon_months = int(d['horizon_months'])
    if 'lines' in d: s.lines = _lines_validate(s, d['lines'])
    if not s.assumptions: raise bad('Record the assumptions', 'assumptions')
    return stamp(s, user, 'update')


@transaction.atomic
def import_drivers(user, authz, s, version, replace=True):
    """Pull time-phased drivers: project cash expectations (contracts), open client certificates (due dates), approved open
    payables (due dates) and the last three payroll runs' average. Manual lines stay; driver lines are replaced."""
    from .models import ForecastScenario
    s = ForecastScenario.objects.select_for_update().get(pk=s.pk)
    editable(user, authz, s, version, maker_only=False)
    ms = months(s.horizon_start, s.horizon_months)
    lo, hi = ms[0], month_bounds(ms[-1])[1]
    first = max(lo, s.actual_cutoff.replace(day=1))
    clamp = lambda d: max(d.replace(day=1), first) if d else first
    rows = [l for l in s.lines if l.get('driver') == 'manual'] if replace else list(s.lines)
    acc = defaultdict(lambda: Z)
    from contracts.models import CashExpectation, ContractorBill
    for e in CashExpectation.objects.filter(project__entity_id=s.entity_id, is_active=True, expected_date__range=(lo, hi)).select_related('project'):
        cat = 'client_receipts' if e.direction == 'in' else ('contractor_payments' if e.category in ('contractor', 'advance') else 'supplier_payments' if e.category == 'supplier' else 'overheads')
        acc[(clamp(e.expected_date), cat, str(e.project_id), 'expectation')] += e.amount
    from sales.services import outstanding
    from sales.models import ClientCertificate
    for c in ClientCertificate.objects.filter(entity_id=s.entity_id, status='approved').select_related('project'):
        o = outstanding(c)
        if o > 0: acc[(clamp(c.due_date or s.actual_cutoff), 'client_receipts', str(c.project_id) if c.project_id else None, 'receivable')] += o
    for b in ContractorBill.objects.filter(entity_id=s.entity_id, status='posted'):
        o = b.net_payable - b.paid_amount
        if o > 0: acc[(clamp(b.due_date or s.actual_cutoff), 'contractor_payments', str(b.project_id) if b.project_id else None, 'payable')] += o
    from .payments import open_items
    from procurement.models import MaterialBill
    for b in MaterialBill.objects.filter(entity_id=s.entity_id, status='posted').select_related('vendor'):
        for it in open_items(b.entity, 'supplier', b.vendor):
            if it['billId'] == str(b.pk) and Decimal(it['available']) > 0:
                acc[(clamp(b.due_date or s.actual_cutoff), 'supplier_payments', str(b.project_id) if b.project_id else None, 'payable')] += Decimal(it['available'])
    from hr.payroll_models import PayrollRun
    runs = list(PayrollRun.objects.filter(entity_id=s.entity_id, kind='regular', status__in=['posted', 'published']).order_by('-period_start')[:3])
    if runs:
        avg = r2(sum((Decimal(str((r.totals or {}).get('employerCost') or (r.totals or {}).get('gross') or 0)) for r in runs), Z) / len(runs))
        if avg:
            for m in ms:
                if m >= first: acc[(m, 'payroll', None, 'payroll_run_rate')] += avg
    for (m, cat, pid, drv), amt in acc.items():
        rows.append({'month': m.isoformat(), 'category': cat, 'projectId': pid, 'amount': s2(amt), 'driver': drv, 'note': ''})
    s.lines = _lines_validate(s, rows)
    s.drivers_imported_at = timezone.now()
    return stamp(s, user, 'import_drivers', '', {'lines': len(s.lines)})


def _actual_by_month(s, ms):
    """Actual net cash per month from posted bank / cash lines (only up to the cut-off) — read-only."""
    lm = line_map(s.entity)
    cash = [aid for aid, (line, nature, _, a) in lm.items() if a.kind in ('bank', 'cash') or line == 'cash_and_equivalents']
    out = {}
    for m in ms:
        a, b = month_bounds(m)
        b = min(b, s.actual_cutoff)
        if a > s.actual_cutoff: break
        agg = VoucherLine.objects.filter(entity_id=s.entity_id, posted=True, account_id__in=cash, on__range=(a, b)).aggregate(d=Sum('debit'), c=Sum('credit'))
        out[m] = (agg['d'] or Z, agg['c'] or Z)
    return out


def view(s):
    ms = months(s.horizon_start, s.horizon_months)
    lm = line_map(s.entity)
    cash = [aid for aid, (line, nature, _, a) in lm.items() if a.kind in ('bank', 'cash') or line == 'cash_and_equivalents']
    agg = VoucherLine.objects.filter(entity_id=s.entity_id, posted=True, account_id__in=cash, on__lt=ms[0]).aggregate(d=Sum('debit'), c=Sum('credit'))
    opening = (agg['d'] or Z) - (agg['c'] or Z)
    actual = _actual_by_month(s, ms)
    grid = {m.isoformat(): {'month': m.isoformat(), 'label': f'{m:%b %Y}', 'in': Z, 'out': Z, 'byCategory': defaultdict(lambda: Z)} for m in ms}
    for l in s.lines:
        g = grid.get(l['month'])
        if not g: continue
        dirn = CATEGORIES[l['category']][0]
        amt = Decimal(l['amount'])
        g['in' if dirn == 'in' else 'out'] += amt
        g['byCategory'][l['category']] += amt
    bal, rows = opening, []
    for m in ms:
        g = grid[m.isoformat()]
        net = g['in'] - g['out']
        a = actual.get(m)
        bal += net
        rows.append({'month': g['month'], 'label': g['label'], 'forecastIn': s2(g['in']), 'forecastOut': s2(g['out']), 'forecastNet': s2(net),
                     'actualIn': s2(a[0]) if a else None, 'actualOut': s2(a[1]) if a else None, 'actualNet': s2(a[0] - a[1]) if a else None,
                     'variance': s2((a[0] - a[1]) - net) if a else None, 'closing': s2(bal), 'byCategory': {k: s2(v) for k, v in g['byCategory'].items()}})
    low = min(rows, key=lambda r: Decimal(r['closing'])) if rows else None
    return {'opening': s2(opening), 'months': rows, 'lowest': low, 'categories': [{'key': k, 'direction': d, 'label': l} for k, (d, l) in CATEGORIES.items()]}


@transaction.atomic
def scenario_transition(user, authz, s, version, action, note=''):
    from .models import ForecastScenario
    s = ForecastScenario.objects.select_for_update().get(pk=s.pk)
    check_version(s, version)
    s.updated_by = user

    def pre(o):
        if not o.assumptions.strip(): raise bad('Record the assumptions before review', 'assumptions')
        if not o.lines: raise bad('Add forecast lines or import drivers', 'lines')

    def approve(o):
        pre(o)
        ForecastScenario.objects.filter(entity_id=o.entity_id, kind=o.kind, status='approved', is_baseline=True).exclude(pk=o.pk).update(is_baseline=False)
        o.is_baseline = True
    return flow(user, authz, s, action, note, on_submit=pre, on_approve=approve, maker_only=False)


@transaction.atomic
def scenario_revise(user, authz, s, cutoff=None):
    """A revision copies an approved scenario into a new draft with a later cut-off; the approved one is never changed."""
    from .models import ForecastScenario
    need(authz, s, 'create_draft')
    if s.status != 'approved': raise DomainError('Revise an approved scenario', code='INVALID_TRANSITION', status=409)
    cutoff = cutoff or business_date()
    n = ForecastScenario(org_id=s.org_id, entity_id=s.entity_id, name=s.name, kind=s.kind, actual_cutoff=cutoff, horizon_start=s.horizon_start, horizon_months=s.horizon_months,
                         assumptions=s.assumptions, lines=[l for l in s.lines if l['month'] >= cutoff.replace(day=1).isoformat()], revision_no=s.revision_no + 1, revises=s,
                         created_by=user, updated_by=user)
    n.document_no = next_document_no(s.entity, ForecastScenario.DOC_TYPE, cutoff)
    n.save()
    audit('forecast.revise', n, actor=user, data={'from': s.document_no})
    return n


def scenario_transitions(s, authz, user):
    out = base_transitions(s, authz, user, maker_only=False)
    if s.status == 'approved' and authz.can(s.RESOURCE, 'create_draft', s).allowed: out.append('revise')
    return out
