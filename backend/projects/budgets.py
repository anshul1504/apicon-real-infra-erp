"""PL-07 budgeting & forecasting.

Inclusion rules (shown on every report):
  * Budget       = current approved budget (WBS × category × period); the original baseline is kept separately.
  * Actual       = posted material issues net of returns at posted valuation (ConsumptionEvent), by issue date ≤ cut-off
                   + certified sub-contract work on posted contractor bills (pre-tax, by the measured work-order line's WBS)
                   + approved direct-pay site labour wage sheets (gross) and machine fuel / spares / repair cost on the
                   project — these two carry no WBS and appear as "Unallocated · labour / equipment".
  * Committed    = PO commitment ledger (release / amendment / cancel deltas) mapped to WBS by the indent budget code
                   (WBS code or WBS cost code) + released / closed work-order lines by their WBS; unmatched codes appear
                   as "Unallocated".
  * Open commitment = max(committed − actual, 0) per WBS (committed value not yet consumed).
  * Uncommitted forecast (ETC) = manual per WBS × category, or by default the remaining budget
                   max(budget − actual − open commitment, 0).
  * EAC = actual + open commitment + ETC;  variance = budget − EAC;  overrun when EAC > budget.
Named forecast versions freeze the full table with a fingerprint; an approved budget revision never rewrites the baseline.
"""
import hashlib
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import Max, Sum
from django.utils import timezone

from core.models import Project
from core.services import DomainError, audit, business_date, check_version, emit, next_document_no
from workflow import engine

from .models import COST_CATEGORIES, Budget, BudgetLine, EstimateResource, ForecastVersion, ProjectEstimate, WbsNode

EDITABLE = ('draft', 'returned', 'rejected')
OPEN = ('draft', 'returned', 'in_review')
Z = Decimal('0')


def deny(msg='Not permitted'):
    from rest_framework.exceptions import PermissionDenied
    raise PermissionDenied(msg)


def months(start, end):
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month) and len(out) < 240:
        out.append(f'{y}-{m:02d}')
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def current(project):
    return Budget.objects.filter(project=project, is_current=True).first()


def baseline(project):
    return Budget.objects.filter(project=project, is_baseline=True).first()


def _total(b):
    b.total = b.lines.aggregate(t=Sum('amount'))['t'] or Z
    b.save(update_fields=['total'])


@transaction.atomic
def create(user, authz, project, reason, from_estimate=False):
    project = Project.objects.select_for_update().get(pk=project.pk)
    obj = Budget(org_id=project.org_id, entity_id=project.entity_id, project=project, created_by=user, updated_by=user, reason=(reason or '').strip())
    if not authz.can(obj.RESOURCE, 'create_draft', obj).allowed:
        deny('Not permitted to prepare budgets')
    if project.status == 'closed':
        raise DomainError('This project is closed', code='PROJECT_CLOSED', status=409)
    if not obj.reason:
        raise DomainError('Record the reason', field_errors={'reason': ['Required']})
    if Budget.objects.filter(project=project, status__in=OPEN).exists():
        raise DomainError('Continue the open budget revision', code='BUDGET_OPEN', status=409)
    prev = current(project)
    last = Budget.objects.filter(project=project).aggregate(m=Max('revision_no'))['m']
    obj.revision_no = 0 if last is None else last + 1
    obj.previous = prev
    obj.document_no = next_document_no(project.entity, obj.DOC_TYPE)
    est = None
    if from_estimate:
        est = ProjectEstimate.objects.filter(project=project, status='approved').first()
        if not est:
            raise DomainError('No approved estimate to start from', code='NO_ESTIMATE', status=409)
        obj.source_estimate = est
    obj.save()
    if prev:
        BudgetLine.objects.bulk_create([BudgetLine(budget=obj, wbs_id=l.wbs_id, category=l.category, period=l.period, amount=l.amount) for l in prev.lines.all()])
    elif est:
        if not (project.start_date and project.end_date):
            raise DomainError('Set the project start and completion dates to spread the estimate', code='NO_DATES', status=409)
        periods = months(project.start_date, project.end_date)
        cells = defaultdict(Decimal)
        root = WbsNode.objects.filter(project=project, parent__isnull=True, is_active=True).order_by('code').first()
        for r in EstimateResource.objects.filter(line__estimate=est).select_related('line'):
            wbs = r.line.wbs_id or (root.pk if root else None)
            if wbs:
                cells[(wbs, r.resource_type)] += r.cost
        for line in est.lines.all():  # overhead on direct cost is its own category
            if line.amount > line.direct_cost:
                cells[(line.wbs_id or (root.pk if root else None), 'overhead')] += line.amount - line.direct_cost
        rows = []
        for (wbs, cat), amt in cells.items():
            if not wbs or not amt:
                continue
            share = (amt / len(periods)).quantize(Decimal('0.01'))
            for i, p in enumerate(periods):
                a = share if i < len(periods) - 1 else amt - share * (len(periods) - 1)
                rows.append(BudgetLine(budget=obj, wbs_id=wbs, category=cat, period=p, amount=a))
        BudgetLine.objects.bulk_create(rows)
    _total(obj)
    audit('budget.create', obj, actor=user, data={'revision': obj.revision_no, 'fromEstimate': est.document_no if est else None})
    return obj


@transaction.atomic
def set_lines(user, authz, budget, version, cells, reason=None):
    """Upsert budget cells; amount 0 removes a cell."""
    obj = Budget.objects.select_for_update().get(pk=budget.pk)
    check_version(obj, version)
    if obj.status not in EDITABLE or not authz.can(obj.RESOURCE, 'edit_draft', obj).allowed:
        raise DomainError('Only a draft budget can be edited', code='NOT_EDITABLE', status=409)
    wbs = {w.pk: w for w in WbsNode.objects.filter(project=obj.project)}
    for c in cells:
        if c['wbs'] not in wbs:
            raise DomainError('Budget WBS nodes of this project', code='WBS_SCOPE')
        if c['category'] not in COST_CATEGORIES:
            raise DomainError('Unknown cost category', field_errors={'category': ['Invalid']})
        try:
            y, m = c['period'].split('-')
            date(int(y), int(m), 1)
        except Exception:
            raise DomainError('Period must be YYYY-MM', field_errors={'period': ['Invalid']})
        if c['amount'] < 0:
            raise DomainError('Budget amounts cannot be negative', field_errors={'amount': ['Negative']})
        if c['amount'] == 0:
            BudgetLine.objects.filter(budget=obj, wbs_id=c['wbs'], category=c['category'], period=c['period']).delete()
        else:
            BudgetLine.objects.update_or_create(budget=obj, wbs_id=c['wbs'], category=c['category'], period=c['period'], defaults={'amount': c['amount']})
    if reason is not None:
        obj.reason = reason
    _total(obj)
    obj.version += 1
    obj.updated_by = user
    obj.save()
    return obj


@transaction.atomic
def transition(user, authz, budget, action, version, note=''):
    obj = Budget.objects.select_for_update().get(pk=budget.pk)
    check_version(obj, version)
    if action == 'submit' and obj.status in EDITABLE:
        if not authz.can(obj.RESOURCE, 'submit', obj).allowed:
            deny()
        if not obj.lines.exists():
            raise DomainError('Enter budget lines first', code='EMPTY_BUDGET', status=409)
        engine.submit(obj, user, amount=obj.total)
        obj.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and obj.status == 'in_review':
        if action != 'approve' and not note.strip():
            raise DomainError('Record the reason', field_errors={'note': ['Required']})
        outcome = engine.decide(obj, user, action, note, authz=authz)
        if outcome == 'approved':
            prev = Budget.objects.select_for_update().filter(project=obj.project, is_current=True).first()
            if prev:
                prev.is_current, prev.status = False, 'superseded'
                prev.save(update_fields=['is_current', 'status'])
            obj.is_current = True
            obj.is_baseline = not Budget.objects.filter(project=obj.project, is_baseline=True).exists()
            obj.approved_at = timezone.now()
        if outcome in ('approved', 'returned', 'rejected'):
            obj.status = outcome
    elif action == 'cancel' and obj.status in EDITABLE:
        if not authz.can(obj.RESOURCE, 'edit_draft', obj).allowed:
            deny()
        obj.status = 'cancelled'
    else:
        raise DomainError('Invalid budget transition', code='INVALID_TRANSITION', status=409)
    obj.version += 1
    obj.updated_by = user
    obj.save()
    audit(f'budget.{action}', obj, actor=user, reason=note)
    emit(f'budget.{action}', f'budget:{obj.pk}:{obj.version}', {'id': str(obj.pk)})
    return obj


# ---- controls -------------------------------------------------------------------------------------------------------
def _wbs_for_code(project):
    m = {}
    for w in WbsNode.objects.filter(project=project):
        m[w.code.upper()] = w
        if w.cost_code:
            m.setdefault(w.cost_code.upper(), w)
    return m


def _actuals(project, as_of):
    """(wbs_id | None, category, label, date, amount) for every actual cost source of the project up to the cut-off."""
    from procurement.models import ConsumptionEvent
    from contracts.models import BillAllocation
    from labour.models import WageRun
    from plant.models import FuelIssue, RepairJob
    from zoneinfo import ZoneInfo
    from django.conf import settings
    tz = ZoneInfo(settings.DISPLAY_TIME_ZONE)
    out = [(e.wbs_id, 'material', '', e.at.astimezone(tz).date(), e.amount) for e in ConsumptionEvent.objects.filter(wbs__project=project, at__date__lte=as_of)]
    for a in BillAllocation.objects.filter(bill__project=project, bill__status__in=['posted', 'paid'], bill__bill_date__lte=as_of, active=True).select_related('measurement__line', 'bill'):
        out.append((a.measurement.line.wbs_id, 'subcontract', '', a.bill.bill_date, a.amount))
    for w in WageRun.objects.filter(project=project, status='approved', responsibility='direct', period_to__lte=as_of):
        if w.gross: out.append((None, 'labour', 'Direct-pay site labour wages (no WBS)', w.period_to, w.gross))
    for f in FuelIssue.objects.filter(project=project, status='posted', issue_date__lte=as_of):
        if f.amount: out.append((None, 'equipment', 'Machine fuel, spares & repairs (no WBS)', f.issue_date, f.amount))
    for r in RepairJob.objects.filter(project=project, status='closed', verified_at__isnull=False).prefetch_related('parts'):
        on = r.verified_at.astimezone(tz).date()
        amt = sum((p.amount for p in r.parts.all()), Z) + (r.labour_cost or Z) + (r.outside_parts_cost or Z)
        if amt and on <= as_of: out.append((None, 'equipment', 'Machine fuel, spares & repairs (no WBS)', on, amt))
    return out


def controls(project, as_of=None, etc=None):
    """Budget vs actual / committed / forecast per WBS (+ category) and by period."""
    from procurement.models import Commitment, ConsumptionEvent
    as_of = as_of or business_date()
    cur, base = current(project), baseline(project)
    rows = {}

    def row(wbs_id, code, name):
        return rows.setdefault(wbs_id, {'wbsId': str(wbs_id) if wbs_id and not str(wbs_id).startswith('unallocated-') else None, 'wbs': code, 'name': name, 'baseline': Z, 'budget': Z,
                                        'actual': Z, 'committed': Z, 'byCategory': defaultdict(lambda: Z)})
    nodes = {w.pk: w for w in WbsNode.objects.filter(project=project)}
    for b, key in ((base, 'baseline'), (cur, 'budget')):
        if not b:
            continue
        for l in b.lines.all():
            w = nodes[l.wbs_id]
            r = row(w.pk, w.code, w.name)
            r[key] += l.amount
            if key == 'budget':
                r['byCategory'][l.category] += l.amount
    act = _actuals(project, as_of)
    for wbs_id, cat, label, on, amt in act:
        r = row(wbs_id, nodes[wbs_id].code, nodes[wbs_id].name) if wbs_id else row(f'unallocated-{cat}', 'Unallocated', label)
        r['actual'] += amt
        r.setdefault('actualByCategory', defaultdict(lambda: Z))[cat] += amt
    from contracts.models import WorkOrderLine
    for l in WorkOrderLine.objects.filter(wo__project=project, wo__status__in=['released', 'closed'], wo__created_at__date__lte=as_of).values('wbs').annotate(a=Sum('amount')):
        if l['wbs'] in nodes:
            w = nodes[l['wbs']]
            row(w.pk, w.code, w.name)['committed'] += l['a']
    codes = _wbs_for_code(project)
    for c in Commitment.objects.filter(project=project, at__date__lte=as_of).values('budget_code').annotate(a=Sum('amount')):
        w = codes.get((c['budget_code'] or '').upper())
        r = row(w.pk, w.code, w.name) if w else row(None, 'Unallocated', 'Commitments without a matching WBS / cost code')
        r['committed'] += c['a']
    etc = etc or {}
    out, tot = [], defaultdict(lambda: Z)
    for k, r in sorted(rows.items(), key=lambda kv: (kv[1]['wbs'] == 'Unallocated', kv[1]['wbs'], kv[1]['name'])):
        open_c = max(r['committed'] - r['actual'], Z)
        manual = etc.get(str(k)) if k and not str(k).startswith('unallocated-') else None
        f = Decimal(manual) if manual is not None else max(r['budget'] - r['actual'] - open_c, Z)
        eac = r['actual'] + open_c + f
        item = {'wbsId': r['wbsId'], 'wbs': r['wbs'], 'name': r['name'], 'baseline': r['baseline'], 'budget': r['budget'], 'actual': r['actual'],
                'committed': r['committed'], 'openCommitment': open_c, 'forecastToComplete': f, 'etcBasis': 'manual' if manual is not None else 'remaining budget',
                'eac': eac, 'variance': r['budget'] - eac, 'overrun': eac > r['budget'], 'byCategory': {c: r['byCategory'][c] for c in COST_CATEGORIES if r['byCategory'][c]},
                'actualByCategory': {c: v for c, v in r.get('actualByCategory', {}).items() if v}}
        out.append(item)
        for x in ('baseline', 'budget', 'actual', 'committed', 'openCommitment', 'forecastToComplete', 'eac', 'variance'):
            tot[x] += item[x]
    # period curve: planned (current budget) vs actual by month, cumulative
    planned, actual = defaultdict(lambda: Z), defaultdict(lambda: Z)
    if cur:
        for l in cur.lines.all():
            planned[l.period] += l.amount
    for _, _, _, on, amt in act:
        actual[on.strftime('%Y-%m')] += amt
    curve, cp, ca = [], Z, Z
    for p in sorted(set(planned) | set(actual)):
        cp += planned[p]
        ca += actual[p]
        curve.append({'period': p, 'planned': planned[p], 'actual': actual[p], 'cumulativePlanned': cp, 'cumulativeActual': ca})
    return {'asOf': str(as_of), 'budget': cur.document_no if cur else None, 'baseline': base.document_no if base else None, 'rows': out,
            'totals': dict(tot), 'overruns': sum(1 for r in out if r['overrun']), 'curve': curve,
            'rules': {'actual': 'Posted material issues net of returns (by issue date) + certified sub-contract work on posted contractor bills (by WBS) + approved direct-pay labour wages and machine fuel / spares / repair cost (unallocated, no WBS)',
                      'committed': 'PO commitment ledger mapped by indent budget code to WBS code / cost code + released work-order lines by WBS',
                      'openCommitment': 'max(committed − actual, 0)', 'forecastToComplete': 'manual entry, else max(budget − actual − open commitment, 0)',
                      'eac': 'actual + open commitment + forecast to complete'}}


def _plain(v):
    if isinstance(v, Decimal):
        return f'{v.normalize():f}' if v else '0'
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return v


@transaction.atomic
def publish_forecast(user, authz, project, name, assumptions, as_of=None, etc=None):
    project = Project.objects.select_for_update().get(pk=project.pk)
    if not authz.check('budget', 'forecast', entity_id=project.entity_id, project_id=project.pk).allowed:
        deny('Not permitted to publish forecasts')
    cur = current(project)
    if not cur:
        raise DomainError('Approve a budget before forecasting', code='NO_BUDGET', status=409)
    name, assumptions = (name or '').strip(), (assumptions or '').strip()
    if not name or not assumptions:
        raise DomainError('Name the forecast and state its assumptions', field_errors={'assumptions': ['Required']})
    if ForecastVersion.objects.filter(project=project, name__iexact=name).exists():
        raise DomainError('A forecast with this name already exists', code='DUPLICATE_FORECAST', status=409)
    as_of = as_of or business_date()
    if as_of > business_date():
        raise DomainError('Forecast cut-off cannot be in the future', code='INVALID_DATES')
    data = _plain(controls(project, as_of, etc))
    fp = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    fv = ForecastVersion.objects.create(project=project, name=name, as_of=as_of, budget=cur, assumptions=assumptions, method='manual' if etc else 'remaining_budget',
                                        rows=data['rows'], totals={**data['totals'], 'curve': data['curve'], 'rules': data['rules']}, fingerprint=fp, created_by=user)
    audit('forecast.publish', None, actor=user, org_id=project.org_id, object_type='projects.forecastversion', object_id=str(fv.pk), data={'name': name, 'fingerprint': fp})
    emit('forecast.published', f'forecast:{fv.pk}', {'project': str(project.pk)})
    return fv
