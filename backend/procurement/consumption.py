"""PR-20 material consumption & costing.

Estimate baseline: project controls prepare a revision (WBS × material × base-UOM qty × rate), the project manager approves
it through the workflow engine, and the approved revision is frozen. The next approved revision supersedes it; nothing
already approved is ever edited.

Actual usage per WBS = posted issues − posted returns (``ConsumptionEvent``) at the valuation posted with them. Stock
transfers between stores never create consumption events, and in-transit stock is not WBS usage.

Variance against the frozen estimate is split:
  consumption variance = (actual qty − estimate qty) × estimate rate
  price variance       = (actual average rate − estimate rate) × actual qty
  total variance       = actual cost − estimate amount        (= consumption + price)
"""
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.services import DomainError, Forbidden, audit, bump, check_version, emit, next_document_no
from projects.models import WbsNode
from workflow import engine
from . import models as m

ZERO = Decimal('0')
EDITABLE = ('draft', 'returned')


def _money(v):
    return Decimal(v).quantize(Decimal('0.01'))


def require(authz, doc, action):
    if not authz.can(doc.RESOURCE, action, doc).allowed:
        raise Forbidden('Not allowed')


def changed(doc, user, action, note=''):
    doc.save()
    bump(doc, user)
    audit(f'{doc.RESOURCE}.{action}', doc, actor=user, reason=note)
    emit(f'{doc.RESOURCE}.{action}', f'{doc.RESOURCE}:{doc.pk}:{doc.version}', {'id': str(doc.pk)})


def current(project):
    return m.MaterialEstimate.objects.filter(project=project, status='approved').first()


def _write_lines(est, lines):
    wbs_ids = {str(w) for w in WbsNode.objects.filter(project_id=est.project_id).values_list('pk', flat=True)}
    seen, total = set(), ZERO
    est.lines.all().delete()
    for ln in lines:
        if str(ln['wbs'].pk) not in wbs_ids:
            raise DomainError('WBS node does not belong to this project', field_errors={'lines': ['Unknown WBS']})
        key = (ln['wbs'].pk, ln['item'].pk)
        if key in seen:
            raise DomainError(f"{ln['item'].name} is listed twice for {ln['wbs'].code}", field_errors={'lines': ['Duplicate WBS + material']})
        seen.add(key)
        amount = _money(ln['qty'] * ln['rate'])
        total += amount
        m.MaterialEstimateLine.objects.create(estimate=est, wbs=ln['wbs'], item=ln['item'], qty=ln['qty'], rate=ln['rate'], amount=amount, norm=ln.get('norm', ''))
    est.total = total


@transaction.atomic
def create(user, project, *, basis, lines, authz):
    probe = m.MaterialEstimate(org_id=project.org_id, entity_id=project.entity_id, project=project)
    if not authz.can(m.MaterialEstimate.RESOURCE, 'create_draft', probe).allowed:raise Forbidden('Not allowed')
    if m.MaterialEstimate.objects.filter(project=project, status__in=['draft', 'returned', 'in_review']).exists():
        raise DomainError('Finish or cancel the open estimate revision first', code='OPEN_REVISION', status=409)
    last = m.MaterialEstimate.objects.filter(project=project).exclude(status__in=['draft', 'cancelled']).order_by('-revision').first()
    rev = (last.revision + 1) if last else 0
    est = m.MaterialEstimate.objects.create(org_id=project.org_id, entity_id=project.entity_id, project=project, revision=rev,
                                            basis=basis, created_by=user, updated_by=user, document_no=next_document_no(project.entity, 'MEST'))
    if lines is None and (cur := current(project)):
        lines = [{'wbs': l.wbs, 'item': l.item, 'qty': l.qty, 'rate': l.rate, 'norm': l.norm} for l in cur.lines.all()]
    _write_lines(est, lines or [])
    est.save()
    audit('material_estimate.create', est, actor=user, data={'revision': rev})
    return est


@transaction.atomic
def update(user, est, expected_version, *, basis, lines, authz):
    est = m.MaterialEstimate.objects.select_for_update().get(pk=est.pk)
    check_version(est, expected_version)
    require(authz, est, 'edit_draft')
    if est.status not in EDITABLE:
        raise DomainError('An approved or submitted estimate is frozen — start a new revision', code='NOT_EDITABLE', status=409)
    est.basis = basis
    if lines is not None:_write_lines(est, lines)
    changed(est, user, 'update')
    return est


@transaction.atomic
def transition(user, est, action, expected_version, note='', authz=None):
    est = m.MaterialEstimate.objects.select_for_update().get(pk=est.pk)
    check_version(est, expected_version)
    if action == 'submit' and est.status in EDITABLE:
        require(authz, est, 'submit')
        if not est.lines.exists():
            raise DomainError('Add at least one WBS material line', code='LINES_REQUIRED')
        engine.submit(est, user, amount=est.total)
        est.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and est.status == 'in_review':
        outcome = engine.decide(est, user, action, note, authz=authz)
        if outcome == 'approved':
            prev = m.MaterialEstimate.objects.select_for_update().filter(project_id=est.project_id, status='approved').exclude(pk=est.pk).first()
            if prev:
                prev.status = 'superseded'
                changed(prev, user, 'superseded', f'Superseded by revision {est.revision}')
            est.status, est.approved_at, est.effective_date = 'approved', timezone.now(), timezone.localdate()
        elif outcome in ('returned', 'rejected'):
            est.status = outcome
    elif action == 'cancel' and est.status in EDITABLE:
        require(authz, est, 'edit_draft')
        est.status = 'cancelled'
    else:
        raise DomainError('Invalid estimate transition', code='INVALID_TRANSITION', status=409)
    changed(est, user, action, note)
    return est


# ---- consumption ---------------------------------------------------------------------------------------------
def _start(d):
    return datetime.combine(d, time.min, tzinfo=ZoneInfo(settings.DISPLAY_TIME_ZONE)) if d else None


def report(authz, project, *, estimate=None, start=None, end=None, wbs=None, item=None, with_events=False):
    est = estimate or current(project)
    t0, t1 = _start(start), _start(end + timedelta(days=1)) if end else None
    events = m.ConsumptionEvent.objects.filter(issue__project=project).filter(
        authz.scope_q('material_issue', 'view', entity_field='issue__entity_id', project_field='issue__project_id',
                      site_field='issue__site_id', owner_field='issue__created_by_id'))
    if t0:events = events.filter(at__gte=t0)
    if t1:events = events.filter(at__lt=t1)
    if wbs:events = events.filter(wbs__in=_subtree(wbs))
    if item:events = events.filter(issue__lot__item=item)
    events = events.select_related('wbs', 'issue__lot__item__base_uom', 'issue__lot__item__category')
    rows = {}

    def row(w, it):
        key = (w.pk, it.pk)
        if key not in rows:
            rows[key] = {'wbsId': str(w.pk), 'wbsCode': w.code, 'wbs': w.name, 'itemId': str(it.pk), 'itemCode': it.code, 'item': it.name,
                         'uom': it.base_uom.code, 'estQty': ZERO, 'estRate': None, 'estAmount': ZERO, 'norm': '', 'issuedQty': ZERO, 'issuedValue': ZERO,
                         'returnedQty': ZERO, 'returnedValue': ZERO, 'events': []}
        return rows[key]

    detail = []
    for ev in events.order_by('at'):
        it = ev.issue.lot.item;r = row(ev.wbs, it)
        if ev.qty >= 0:
            r['issuedQty'] += ev.qty;r['issuedValue'] += ev.amount
        else:
            r['returnedQty'] -= ev.qty;r['returnedValue'] -= ev.amount
        if with_events:
            kind = 'return' if ev.source_key.startswith('return:') else 'issue'
            doc_id = ev.source_key.split(':', 1)[1]
            detail.append({'at': ev.at, 'kind': kind, 'wbsCode': ev.wbs.code, 'item': it.name, 'qty': f'{ev.qty.normalize():f}', 'uom': it.base_uom.code,
                           'amount': f'{_money(ev.amount):f}', 'issueNo': ev.issue.document_no,
                           'link': f'/procurement/issues/returns/{doc_id}' if kind == 'return' else f'/procurement/issues/{ev.issue_id}'})
    if est:
        lines = est.lines.select_related('wbs', 'item__base_uom')
        if wbs:lines = lines.filter(wbs__in=_subtree(wbs))
        if item:lines = lines.filter(item=item)
        for ln in lines:
            r = row(ln.wbs, ln.item)
            r['estQty'], r['estRate'], r['estAmount'], r['norm'] = ln.qty, ln.rate, ln.amount, ln.norm
    out = [_variance(r) for r in rows.values()]
    out.sort(key=lambda r: (r['wbsCode'], r['item']))
    result = {'estimate': _est_head(est), 'rows': out, 'totals': _totals(out), 'items': stock_position(authz, project, item=item, end=end)}
    if with_events:result['events'] = sorted(detail, key=lambda e: e['at'], reverse=True)[:500]
    return result


def _subtree(node):
    ids, frontier = {node.pk}, [node.pk]
    while frontier:
        frontier = list(WbsNode.objects.filter(parent_id__in=frontier).values_list('pk', flat=True))
        ids.update(frontier)
    return ids


def _variance(r):
    net_qty = r['issuedQty'] - r['returnedQty']
    cost = r['issuedValue'] - r['returnedValue']
    avg = (cost / net_qty) if net_qty else None
    est_rate = r['estRate']
    started = bool(net_qty or r['issuedQty'])
    # Lines with no posting yet carry no variance: an untouched estimate is balance to consume, not a saving.
    consumption_var = (net_qty - r['estQty']) * est_rate if (est_rate is not None and started) else None
    price_var = (avg - est_rate) * net_qty if (avg is not None and est_rate is not None) else None
    status = 'unplanned' if not r['estQty'] else ('not_started' if not started else ('over' if net_qty > r['estQty'] else 'within'))
    r.update({'netQty': net_qty, 'actualCost': cost, 'actualRate': avg, 'balanceQty': max(r['estQty'] - net_qty, ZERO),
              'consumptionVariance': consumption_var, 'priceVariance': price_var,
              'totalVariance': (cost - r['estAmount']) if started else None,
              'usagePct': (net_qty * 100 / r['estQty']) if r['estQty'] else None, 'status': status})
    r.pop('events', None)
    return _fmt(r)


def _fmt(r):
    q3 = lambda v: None if v is None else f'{Decimal(v).quantize(Decimal("0.001")).normalize():f}'
    q2 = lambda v: None if v is None else f'{_money(v):f}'
    out = {}
    for k, v in r.items():
        if k in ('estQty', 'issuedQty', 'returnedQty', 'netQty', 'balanceQty'):out[k] = q3(v)
        elif k in ('estRate', 'actualRate', 'estAmount', 'issuedValue', 'returnedValue', 'actualCost', 'consumptionVariance', 'priceVariance', 'totalVariance', 'usagePct'):out[k] = q2(v)
        else:out[k] = v
    return out


def _totals(rows):
    keys = ['estAmount', 'issuedValue', 'returnedValue', 'actualCost', 'consumptionVariance', 'priceVariance', 'totalVariance']
    t = {k: sum((Decimal(r[k]) for r in rows if r[k] is not None), ZERO) for k in keys}
    return {k: f'{_money(v):f}' for k, v in t.items()} | {'over': sum(1 for r in rows if r['status'] == 'over'), 'unplanned': sum(1 for r in rows if r['status'] == 'unplanned'),
                                                         'notStarted': sum(1 for r in rows if r['status'] == 'not_started'),
                                                         'startedEstimate': f"{_money(sum((Decimal(r['estAmount']) for r in rows if r['status'] in ('within', 'over')), ZERO)):f}"}


def _est_head(est):
    if not est:return None
    return {'id': str(est.pk), 'documentNo': est.document_no, 'revision': est.revision, 'status': est.status, 'approvedAt': est.approved_at,
            'basis': est.basis, 'total': f'{est.total:f}'}


def stock_position(authz, project, *, item=None, end=None):
    """Committed (released PO, base UOM) vs received vs consumed per material, from the same ledgers the other reports use.
    Inter-store transfers stay in their own columns and in-transit stock is excluded from consumption."""
    from . import material_report
    from .models import MaterialRate
    mat = material_report.build(authz, project.entity, project=project, item=item, end=end)['rows']
    by = defaultdict(lambda: defaultdict(lambda: ZERO))
    meta = {}
    for r in mat:
        b = by[r['itemId']];meta[r['itemId']] = (r['itemCode'], r['item'], r['uom'])
        for k in ('purchase', 'supplier_return', 'transfer_in', 'transfer_out', 'issue', 'issue_return', 'closing', 'inTransitOut'):
            b[k] += Decimal(r[k])
    # Committed: latest released revision per PO line, from the frozen rate ledger (base UOM).
    latest = {}
    po_rates = MaterialRate.objects.filter(kind='ordered', project=project).filter(
        authz.scope_q('purchase_order', 'view', project_field='project_id', site_field=None, owner_field='source_id')).select_related('item__base_uom')
    if item:po_rates = po_rates.filter(item=item)
    for r in po_rates.order_by('revision'):latest[r.source_line_id] = r
    for r in latest.values():
        b = by[str(r.item_id)];meta.setdefault(str(r.item_id), (r.item.code, r.item.name, r.item.base_uom.code))
        b['committed'] += r.qty_base or ZERO
        b['committedValue'] += (r.qty_base or ZERO) * (r.rate_base_inr or ZERO)
    out = []
    for iid, b in by.items():
        code, name, uom = meta[iid]
        consumed = -(b['issue'] + b['issue_return'])
        out.append({'itemId': iid, 'itemCode': code, 'item': name, 'uom': uom, 'committed': b['committed'], 'committedValue': _money(b['committedValue']),
                    'received': b['purchase'] + b['supplier_return'], 'transferredIn': b['transfer_in'], 'transferredOut': -b['transfer_out'],
                    'consumed': consumed, 'onHand': b['closing'], 'inTransitOut': b['inTransitOut'],
                    'pendingDelivery': max(b['committed'] - b['purchase'], ZERO)})
    q = lambda v: f'{Decimal(v).quantize(Decimal("0.001")).normalize():f}'
    return sorted([{k: (q(v) if isinstance(v, Decimal) and k != 'committedValue' else (f'{v:f}' if k == 'committedValue' else v)) for k, v in r.items()} for r in out], key=lambda r: r['item'])
