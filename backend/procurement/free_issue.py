"""Client free-issue material register (govt-supplied steel / cement issued by the client department).

Contract terms live on a schedule (agreed quantity, department issue rate, permissible wastage, penal recovery rate) that
the planner drafts and the project manager approves; approved revisions are frozen and the next approved revision of the
same agreement (``family``) supersedes the previous one.

Receipts are recorded against the department's issue voucher and post a *client-owned* lot (zero book value) into
quarantine with a raw-material QC task, so the material is inspected before use exactly like purchased stock. Client lots
are valued and averaged separately from purchased stock, never leave their project, are never returned to a supplier and
never reach AP. Issues / site returns use the normal PR-12 flow, so consumption is booked to WBS as usual.

Position per material (to a cutoff):
    received − net consumed − returned to department − on hand − in transit = unaccounted (count / transit losses)
Reconciliation (statement to date, e.g. with each RA bill):
    allowable = theoretical × (1 + wastage %)
    excess    = max(net consumed − allowable, 0)
    recovery  = (excess + unaccounted) × penal rate          (incremental = total − last approved statement)
Figures freeze at submission; approval re-computes them and refuses if stock moved meanwhile.
"""
import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core.services import DomainError, Forbidden, audit, bump, business_date, check_version, emit, next_document_no
from workflow import engine
from . import models as m
from .receipts import balance
from .stock import available, live_location

ZERO = Decimal('0')
EDITABLE = ('draft', 'returned')
OPEN = ('draft', 'returned', 'in_review')


def _q(v):
    v = Decimal(v or 0)
    return f'{v.normalize():f}' if v else '0'


def _money(v):
    return Decimal(v).quantize(Decimal('0.01'))


def require(authz, doc, action):
    if not authz.can(doc.RESOURCE, action, doc).allowed:
        raise Forbidden('Not allowed')


def changed(doc, user, action, note=''):
    doc.save()
    bump(doc, user)
    audit(f'{doc.RESOURCE}.{action}', doc, actor=user, reason=note)
    emit(f'{doc.RESOURCE}.{action}', f'{doc.RESOURCE}:{doc._meta.model_name}:{doc.pk}:{doc.version}', {'id': str(doc.pk)})


def _cutoff(d):
    return datetime.combine(d + timedelta(days=1), time.min, tzinfo=ZoneInfo(settings.DISPLAY_TIME_ZONE)) if d else None


def current(family):
    return m.FreeIssueSchedule.objects.filter(family=family, status='approved').first()


def family_of(family, project=None):
    """Any schedule of the agreement (latest revision) — the stable identity receipts / returns / statements hang on."""
    qs = m.FreeIssueSchedule.objects.filter(family=family).exclude(status='cancelled')
    if project is not None:qs = qs.filter(project=project)
    return qs.order_by('-revision').first()


# ---- schedule ----------------------------------------------------------------------------------------------------
def _write_lines(sch, lines):
    if not lines:
        raise DomainError('Add at least one free-issue material', field_errors={'lines': ['Required']})
    seen = set()
    received = _received_by_item(sch.family)
    sch.lines.all().delete()
    for ln in lines:
        item = ln['item']
        if item.org_id != sch.org_id or not item.is_active:
            raise DomainError('Choose an active material', field_errors={'lines': ['Inactive material']})
        if item.pk in seen:
            raise DomainError(f'{item.name} is listed twice', field_errors={'lines': ['Duplicate material']})
        seen.add(item.pk)
        if ln['agreed_qty'] < received.get(item.pk, ZERO):
            raise DomainError(f'Agreed quantity of {item.name} is below the {_q(received[item.pk])} already received',
                              code='AGREED_BELOW_RECEIVED', field_errors={'lines': ['Below received quantity']})
        m.FreeIssueScheduleLine.objects.create(schedule=sch, item=item, agreed_qty=ln['agreed_qty'], issue_rate=ln['issue_rate'],
                                               wastage_pct=ln.get('wastage_pct') or ZERO, penal_rate=ln['penal_rate'])
    missing = [i for i, q in received.items() if q > 0 and i not in seen]
    if missing:
        raise DomainError('A material already received cannot be dropped from the schedule', code='RECEIVED_MATERIAL_DROPPED',
                          field_errors={'lines': ['Received material missing']})


@transaction.atomic
def schedule_create(user, project, *, department, agreement_ref, clause='', depot='', lines=None, base=None, authz):
    probe = m.FreeIssueSchedule(org_id=project.org_id, entity_id=project.entity_id, project=project)
    if not authz.can('free_issue', 'create_draft', probe).allowed:raise Forbidden('Not allowed')
    family, rev = None, 0
    if base is not None:
        if base.project_id != project.pk or base.status != 'approved':
            raise DomainError('Revise the approved schedule of this project', code='INVALID_SOURCE')
        family = base.family
        if m.FreeIssueSchedule.objects.filter(family=family, status__in=OPEN).exists():
            raise DomainError('Finish or cancel the open revision first', code='OPEN_REVISION', status=409)
        rev = m.FreeIssueSchedule.objects.filter(family=family).order_by('-revision').first().revision + 1
        if lines is None:
            lines = [{'item': l.item, 'agreed_qty': l.agreed_qty, 'issue_rate': l.issue_rate, 'wastage_pct': l.wastage_pct, 'penal_rate': l.penal_rate}
                     for l in base.lines.select_related('item')]
    elif m.FreeIssueSchedule.objects.filter(project=project, agreement_ref__iexact=agreement_ref.strip()).exclude(status='cancelled').exists():
        raise DomainError('This agreement already has a free-issue schedule — revise it instead', code='DUPLICATE_AGREEMENT', status=409)
    if not department.strip() or not agreement_ref.strip():
        raise DomainError('Department and agreement reference are required')
    sch = m.FreeIssueSchedule(org_id=project.org_id, entity_id=project.entity_id, project=project, revision=rev,
                              department=department.strip(), agreement_ref=agreement_ref.strip(), clause=clause.strip(), depot=depot.strip(),
                              created_by=user, updated_by=user, document_no=next_document_no(project.entity, 'FIS'))
    if family:sch.family = family
    sch.save()
    if lines:_write_lines(sch, lines)
    audit('free_issue.schedule_create', sch, actor=user, data={'revision': rev})
    return sch


@transaction.atomic
def schedule_update(user, sch, expected_version, *, data, authz):
    sch = m.FreeIssueSchedule.objects.select_for_update().get(pk=sch.pk)
    check_version(sch, expected_version)
    require(authz, sch, 'edit_draft')
    if sch.status not in EDITABLE:
        raise DomainError('An approved or submitted schedule is frozen — start a new revision', code='NOT_EDITABLE', status=409)
    for f in ('department', 'clause', 'depot'):
        if f in data:setattr(sch, f, data[f].strip())
    if sch.revision == 0 and 'agreement_ref' in data:sch.agreement_ref = data['agreement_ref'].strip()
    if not sch.department or not sch.agreement_ref:raise DomainError('Department and agreement reference are required')
    if data.get('lines') is not None:_write_lines(sch, data['lines'])
    changed(sch, user, 'schedule_update')
    return sch


@transaction.atomic
def schedule_transition(user, sch, action, expected_version, note='', authz=None):
    sch = m.FreeIssueSchedule.objects.select_for_update().get(pk=sch.pk)
    check_version(sch, expected_version)
    if action == 'submit' and sch.status in EDITABLE:
        require(authz, sch, 'submit')
        if not sch.lines.exists():raise DomainError('Add at least one free-issue material', code='LINES_REQUIRED')
        engine.submit(sch, user)
        sch.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and sch.status == 'in_review':
        outcome = engine.decide(sch, user, action, note, authz=authz)
        if outcome == 'approved':
            prev = m.FreeIssueSchedule.objects.select_for_update().filter(family=sch.family, status='approved').exclude(pk=sch.pk).first()
            if prev:
                prev.status = 'superseded'
                changed(prev, user, 'schedule_superseded', f'Superseded by revision {sch.revision}')
            sch.status, sch.approved_at, sch.effective_date = 'approved', timezone.now(), business_date()
        elif outcome in ('returned', 'rejected'):
            sch.status = outcome
    elif action == 'cancel' and sch.status in EDITABLE:
        require(authz, sch, 'edit_draft')
        sch.status = 'cancelled'
    else:
        raise DomainError('Invalid schedule transition', code='INVALID_TRANSITION', status=409)
    changed(sch, user, f'schedule_{action}', note)
    return sch


# ---- receipts / returns --------------------------------------------------------------------------------------------
def _received_by_item(family, cutoff=None):
    qs = m.FreeIssueReceipt.objects.filter(family=family, status='posted')
    if cutoff:qs = qs.filter(created_at__lt=cutoff)
    return {r['item']: r['q'] for r in qs.values('item').annotate(q=Sum('received_qty'))}


def voucher_key(no):
    return re.sub(r'[^A-Z0-9]', '', no.upper())


@transaction.atomic
def receive(user, family, *, item, voucher_no, voucher_date, voucher_qty, received_qty, bin, batch, heat='', depot='', vehicle='', remarks='', authz):
    sch = current(family)
    if not sch:raise DomainError('The free-issue schedule must be approved before receiving material', code='SCHEDULE_NOT_APPROVED', status=409)
    if not authz.can('free_issue', 'receive', sch).allowed:raise Forbidden('Not allowed')
    line = sch.lines.filter(item=item).first()
    if not line:raise DomainError(f'{item.name} is not on the approved free-issue schedule', code='NOT_ON_SCHEDULE')
    b = live_location(bin)
    if b.warehouse.project_id != sch.project_id:
        raise DomainError('Receive into a store of this project', code='INVALID_LOCATION', field_errors={'binId': ['Other project']})
    if voucher_date > business_date():raise DomainError('Voucher date cannot be in the future', field_errors={'voucherDate': ['Future date']})
    if not voucher_no.strip() or not batch.strip():raise DomainError('Voucher number and batch / lot reference are required')
    for v in (voucher_qty, received_qty):
        if v <= 0 or v != v.quantize(Decimal('.001')):raise DomainError('Use positive base-UOM quantities with at most three decimals')
    if received_qty > voucher_qty:
        raise DomainError('Received quantity cannot exceed the voucher — get the department to amend its voucher', code='OVER_VOUCHER')
    key = voucher_key(voucher_no)
    if m.FreeIssueReceipt.objects.select_for_update().filter(family=family, item=item, voucher_key=key).exists():
        raise DomainError('This department voucher is already recorded for this material', code='DUPLICATE_VOUCHER', status=409)
    flags = []
    if received_qty < voucher_qty:flags.append('SHORT_RECEIVED')
    so_far = _received_by_item(family).get(item.pk, ZERO)
    if so_far + received_qty > line.agreed_qty:flags.append('BEYOND_AGREED')
    if flags and not remarks.strip():
        raise DomainError('Explain the shortfall / quantity beyond the agreed schedule', code='REMARKS_REQUIRED', field_errors={'remarks': ['Required']})
    p = sch.project
    r = m.FreeIssueReceipt.objects.create(org_id=p.org_id, entity_id=p.entity_id, project=p, site_id=b.warehouse.site_id, family=family, item=item,
        voucher_no=voucher_no.strip(), voucher_key=key, voucher_date=voucher_date, depot=(depot or sch.depot).strip(), vehicle=vehicle.strip(),
        voucher_qty=voucher_qty, received_qty=received_qty, bin=b, batch=batch.strip(), heat=heat.strip(), remarks=remarks.strip(), flags=flags,
        status='posted', effective_date=voucher_date, created_by=user, updated_by=user, document_no=next_document_no(p.entity, 'FIR'))
    spec = f'Client free-issue {item.name} — {sch.department}, voucher {r.voucher_no} dt {voucher_date:%d %b %Y}'
    lot = m.StockLot.objects.create(org_id=p.org_id, entity_id=p.entity_id, project=p, site_id=r.site_id, item=item, uom=item.base_uom, bin=b,
        batch=r.batch, heat=r.heat, spec_snapshot=spec, ownership='client', status='quarantine', created_by=user, updated_by=user,
        document_no=next_document_no(p.entity, 'LOT'))
    m.StockEvent.objects.create(lot=lot, condition='quarantine', qty=received_qty, unit_cost=ZERO, source_key=f'free_issue:{r.pk}', actor=user)
    qa = m.QualityInspection.objects.create(org_id=p.org_id, entity_id=p.entity_id, project=p, site_id=r.site_id, lot=lot, sampled_qty=received_qty,
        held_qty=received_qty, spec_snapshot=spec, source_kind='free_issue', source_pool_qty=received_qty, created_by=user, updated_by=user)
    emit('raw_material_qc.pending', f'qc:{qa.pk}', {'id': str(qa.pk), 'lotId': str(lot.pk)})
    r.lot = lot
    changed(r, user, 'receive', remarks)
    return r


def _family_lots(family, project_id, item_id=None):
    """Client lots of this agreement, including lots created by in-project store transfers."""
    lots = m.StockLot.objects.filter(project_id=project_id, ownership='client')
    if item_id:lots = lots.filter(item_id=item_id)
    roots = set(m.FreeIssueReceipt.objects.filter(family=family, lot__isnull=False).values_list('lot_id', flat=True))
    parents = dict(m.StockLot.objects.filter(project_id=project_id, ownership='client').values_list('pk', 'parent_lot_id'))
    out = []
    for pk in lots.values_list('pk', flat=True):
        cur, seen = pk, set()
        while cur and cur not in roots and cur not in seen:
            seen.add(cur);cur = parents.get(cur)
        if cur in roots:out.append(pk)
    return out


@transaction.atomic
def return_to_client(user, family, *, lot, qty, condition, acknowledgement_no, return_date, reason, authz):
    sch = family_of(family)
    if not sch:raise DomainError('Unknown free-issue agreement')
    if not authz.can('free_issue', 'return_client', sch).allowed:raise Forbidden('Not allowed')
    live_location(lot.bin)
    lot = m.StockLot.objects.select_for_update().get(pk=lot.pk)
    if lot.ownership != 'client' or lot.pk not in _family_lots(family, sch.project_id, lot.item_id):
        raise DomainError('Pick a client free-issue batch of this agreement', code='INVALID_SOURCE')
    if condition not in ('accepted', 'rejected'):raise DomainError('Return accepted or rejected stock')
    if qty <= 0 or qty != qty.quantize(Decimal('.001')):raise DomainError('Use a positive quantity with at most three decimals')
    free = available(lot) if condition == 'accepted' else balance(lot, 'rejected')
    if qty > free:raise DomainError('Return exceeds the unreserved batch balance', code='INSUFFICIENT_STOCK', status=409)
    if not acknowledgement_no.strip() or not reason.strip():raise DomainError('Department acknowledgement number and reason are required')
    if return_date > business_date():raise DomainError('Return date cannot be in the future')
    r = m.FreeIssueReturn.objects.create(org_id=lot.org_id, entity_id=lot.entity_id, project_id=lot.project_id, site_id=lot.site_id, family=family,
        item=lot.item, lot=lot, qty=qty, condition=condition, acknowledgement_no=acknowledgement_no.strip(), return_date=return_date,
        reason=reason.strip(), status='posted', effective_date=return_date, created_by=user, updated_by=user,
        document_no=next_document_no(sch.entity, 'FIRT'))
    m.StockEvent.objects.create(lot=lot, condition=condition, qty=-qty, unit_cost=ZERO, source_key=f'client_return:{r.pk}', actor=user)
    changed(r, user, 'return_client', reason)
    from .reservation_history import capture
    capture(lot, user)
    return r


# ---- position & reconciliation -------------------------------------------------------------------------------------
def position(family, *, as_of=None):
    """Per material of the agreement, everything to the cutoff (end of ``as_of``; default now)."""
    sch = current(family) or family_of(family)
    cut = _cutoff(as_of)
    lines = {l.item_id: l for l in sch.lines.select_related('item__base_uom')}
    rec = m.FreeIssueReceipt.objects.filter(family=family, status='posted')
    if cut:rec = rec.filter(created_at__lt=cut)
    got = defaultdict(lambda: {'received': ZERO, 'voucher': ZERO, 'vouchers': 0})
    for r in rec:
        g = got[r.item_id];g['received'] += r.received_qty;g['voucher'] += r.voucher_qty;g['vouchers'] += 1
    rows = []
    items = list(lines) + [i for i in got if i not in lines]
    for item_id in items:
        lots = _family_lots(family, sch.project_id, item_id)
        ev = m.StockEvent.objects.filter(lot_id__in=lots)
        cons = m.ConsumptionEvent.objects.filter(issue__lot_id__in=lots)
        ret = m.FreeIssueReturn.objects.filter(family=family, item_id=item_id, status='posted')
        transit = m.TransferTransitEvent.objects.filter(line__lot_id__in=lots)
        if cut:ev, cons, ret, transit = ev.filter(at__lt=cut), cons.filter(at__lt=cut), ret.filter(created_at__lt=cut), transit.filter(at__lt=cut)
        cond = {c['condition']: c['q'] for c in ev.values('condition').annotate(q=Sum('qty'))}
        on_hand = sum(cond.values(), ZERO)
        issued = cons.filter(qty__gt=0).aggregate(q=Sum('qty'))['q'] or ZERO
        site_ret = -(cons.filter(qty__lt=0).aggregate(q=Sum('qty'))['q'] or ZERO)
        consumed = issued - site_ret
        returned = ret.aggregate(q=Sum('qty'))['q'] or ZERO
        in_transit = transit.aggregate(q=Sum('qty'))['q'] or ZERO
        g = got[item_id]
        unaccounted = g['received'] - consumed - returned - on_hand - in_transit
        ln = lines.get(item_id)
        item = ln.item if ln else m.Item.objects.select_related('base_uom').get(pk=item_id)
        agreed = ln.agreed_qty if ln else ZERO
        rows.append({'itemId': str(item_id), 'itemCode': item.code, 'item': item.name, 'uom': item.base_uom.code,
                     'agreedQty': _q(agreed), 'issueRate': f'{ln.issue_rate:f}' if ln else None, 'wastagePct': f'{ln.wastage_pct:f}' if ln else None,
                     'penalRate': f'{ln.penal_rate:f}' if ln else None, 'vouchers': g['vouchers'], 'voucherQty': _q(g['voucher']),
                     'receivedQty': _q(g['received']), 'shortReceivedQty': _q(g['voucher'] - g['received']),
                     'balanceToReceive': _q(max(agreed - g['received'], ZERO)), 'issuedQty': _q(issued), 'siteReturnedQty': _q(site_ret),
                     'consumedQty': _q(consumed), 'returnedToClientQty': _q(returned), 'onHandQty': _q(on_hand),
                     'acceptedQty': _q(cond.get('accepted')), 'quarantineQty': _q(cond.get('quarantine')), 'holdQty': _q(cond.get('hold')),
                     'rejectedQty': _q(cond.get('rejected')), 'inTransitQty': _q(in_transit), 'unaccountedQty': _q(unaccounted),
                     'valueAtIssueRate': f'{_money(consumed * ln.issue_rate) if ln else ZERO:f}', 'onSchedule': bool(ln),
                     '_d': {'agreed': agreed, 'received': g['received'], 'consumed': consumed, 'returned': returned, 'onHand': on_hand,
                            'inTransit': in_transit, 'unaccounted': unaccounted, 'line': ln}})
    return sch, rows


def _figures(recon):
    sch = current(recon.family)
    if not sch:raise DomainError('The free-issue schedule is not approved', code='SCHEDULE_NOT_APPROVED', status=409)
    _, rows = position(recon.family, as_of=recon.as_of)
    by_item = {r['itemId']: r for r in rows}
    out, total = {}, ZERO
    for rl in recon.lines.select_related('item'):
        r = by_item.get(str(rl.item_id))
        if not r or not r['onSchedule']:raise DomainError(f'{rl.item.name} is not on the approved schedule', code='NOT_ON_SCHEDULE')
        d, ln = r['_d'], r['_d']['line']
        allowable = (rl.theoretical_qty * (1 + ln.wastage_pct / 100)).quantize(Decimal('.001'))
        excess = max(d['consumed'] - allowable, ZERO)
        unaccounted = max(d['unaccounted'], ZERO)
        recovery = _money((excess + unaccounted) * ln.penal_rate)
        total += recovery
        flags = []
        if excess:flags.append('EXCESS_CONSUMPTION')
        if unaccounted:flags.append('UNACCOUNTED')
        if d['consumed'] < rl.theoretical_qty:flags.append('BELOW_THEORETICAL')
        out[str(rl.item_id)] = {'agreedQty': r['agreedQty'], 'receivedQty': r['receivedQty'], 'consumedQty': r['consumedQty'],
            'returnedToClientQty': r['returnedToClientQty'], 'onHandQty': r['onHandQty'], 'inTransitQty': r['inTransitQty'],
            'theoreticalQty': _q(rl.theoretical_qty), 'wastagePct': f'{ln.wastage_pct:f}', 'allowableQty': _q(allowable), 'excessQty': _q(excess),
            'unaccountedQty': _q(unaccounted), 'issueRate': f'{ln.issue_rate:f}', 'penalRate': f'{ln.penal_rate:f}',
            'valueAtIssueRate': f'{_money(d["consumed"] * ln.issue_rate):f}', 'recovery': f'{recovery:f}', 'flags': flags,
            'scheduleRevision': sch.revision}
    return sch, out, _money(total)


def _fp(figures):
    return hashlib.sha256(json.dumps(figures, sort_keys=True).encode()).hexdigest()


def previous_recovery(recon):
    prev = m.FreeIssueReconciliation.objects.filter(family=recon.family, status='approved').exclude(pk=recon.pk).order_by('-as_of', '-approved_at').first()
    return prev


def _write_recon_lines(recon, lines):
    if not lines:raise DomainError('Add the theoretical requirement for at least one material', field_errors={'lines': ['Required']})
    seen = set()
    recon.lines.all().delete()
    for ln in lines:
        if ln['item'].pk in seen:raise DomainError(f"{ln['item'].name} is listed twice", field_errors={'lines': ['Duplicate material']})
        seen.add(ln['item'].pk)
        m.FreeIssueReconLine.objects.create(reconciliation=recon, item=ln['item'], theoretical_qty=ln['theoretical_qty'], norm=ln.get('norm', ''))


def _check_as_of(recon):
    if recon.as_of > business_date():raise DomainError('Statement date cannot be in the future', field_errors={'asOf': ['Future date']})
    last = previous_recovery(recon)
    if last and recon.as_of < last.as_of:
        raise DomainError(f'Statement must be on or after the last approved statement ({last.as_of:%d %b %Y})', code='BACKDATED_STATEMENT',
                          field_errors={'asOf': ['Before last approved statement']})


@transaction.atomic
def recon_create(user, family, *, as_of, basis, lines, authz):
    sch = current(family)
    if not sch:raise DomainError('The free-issue schedule must be approved first', code='SCHEDULE_NOT_APPROVED', status=409)
    if not authz.can('free_issue', 'create_draft', sch).allowed:raise Forbidden('Not allowed')
    if m.FreeIssueReconciliation.objects.filter(family=family, status__in=OPEN).exists():
        raise DomainError('Finish or cancel the open statement first', code='OPEN_STATEMENT', status=409)
    if not basis.strip():raise DomainError('State the basis (e.g. RA bill / measured work)', field_errors={'basis': ['Required']})
    p = sch.project
    recon = m.FreeIssueReconciliation(org_id=p.org_id, entity_id=p.entity_id, project=p, family=family, schedule=sch, as_of=as_of,
                                      basis=basis.strip(), created_by=user, updated_by=user, document_no=next_document_no(p.entity, 'FIRC'))
    _check_as_of(recon)
    recon.save()
    _write_recon_lines(recon, lines)
    audit('free_issue.statement_create', recon, actor=user)
    return recon


@transaction.atomic
def recon_update(user, recon, expected_version, *, data, authz):
    recon = m.FreeIssueReconciliation.objects.select_for_update().get(pk=recon.pk)
    check_version(recon, expected_version)
    require(authz, recon, 'edit_draft')
    if recon.status not in EDITABLE:raise DomainError('A submitted or approved statement is frozen', code='NOT_EDITABLE', status=409)
    if 'as_of' in data:recon.as_of = data['as_of']
    if 'basis' in data:recon.basis = data['basis'].strip()
    _check_as_of(recon)
    if data.get('lines') is not None:_write_recon_lines(recon, data['lines'])
    changed(recon, user, 'statement_update')
    return recon


def _freeze(recon):
    sch, figures, total = _figures(recon)
    for rl in recon.lines.all():
        rl.figures = figures[str(rl.item_id)];rl.save(update_fields=['figures'])
    recon.schedule, recon.total_recovery, recon.fingerprint = sch, total, _fp(figures)


@transaction.atomic
def recon_transition(user, recon, action, expected_version, note='', authz=None):
    recon = m.FreeIssueReconciliation.objects.select_for_update().get(pk=recon.pk)
    check_version(recon, expected_version)
    if action == 'submit' and recon.status in EDITABLE:
        require(authz, recon, 'submit')
        _check_as_of(recon)
        _freeze(recon)
        engine.submit(recon, user)
        recon.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and recon.status == 'in_review':
        if action == 'approve':
            _, figures, total = _figures(recon)
            if _fp(figures) != recon.fingerprint:
                raise DomainError('Stock or the schedule changed after submission — return the statement so it is re-submitted with current figures',
                                  code='STALE_STATEMENT', status=409)
        outcome = engine.decide(recon, user, action, note, authz=authz)
        if outcome == 'approved':
            recon.status, recon.approved_at, recon.effective_date = 'approved', timezone.now(), recon.as_of
        elif outcome in ('returned', 'rejected'):
            recon.status = outcome
    elif action == 'cancel' and recon.status in EDITABLE:
        require(authz, recon, 'edit_draft')
        recon.status = 'cancelled'
    else:
        raise DomainError('Invalid statement transition', code='INVALID_TRANSITION', status=409)
    changed(recon, user, f'statement_{action}', note)
    return recon


def live_figures(recon):
    """Draft statements show live figures; submitted / approved ones show what was frozen."""
    if recon.status in EDITABLE:
        try:
            _, figures, total = _figures(recon)
            return figures, total
        except DomainError:
            return {}, ZERO
    return {str(l.item_id): l.figures for l in recon.lines.all()}, recon.total_recovery
