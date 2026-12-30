"""PR-06: locked receiving, pre-post exceptions and quarantine handoff."""
from core.services import business_date
import re
from decimal import Decimal
from django.db import transaction
from django.db.models import Sum, F
from django.utils import timezone
from core.services import DomainError, Forbidden, audit, bump, check_version, emit, next_document_no
from files.models import FileObject
from workflow import engine
from .models import (GateEntry, GoodsReceipt, GoodsReceiptLine, PurchaseOrder, PurchaseOrderSchedule,
                     StockLot, StockEvent, QualityInspection, ReceiptPolicy, Commitment)
from .purchase_orders import money, _budget


def require(authz, doc, action):
    if not authz.can(doc.RESOURCE, action, doc).allowed:
        raise Forbidden('Not allowed')


REDO_ROLES = {'SUPER_ADMIN', 'MANAGEMENT_VIEWER', 'ORG_ADMIN'}


def can_redo(authz, r):
    """Returned GRN → 'Create GRN again': the store (submit), the checkers / purchase who returned it (approve), or admin."""
    return r.status == 'returned' and (authz.can(r.RESOURCE, 'submit', r).allowed or authz.can(r.RESOURCE, 'approve', r).allowed
                                       or bool(authz.roles() & REDO_ROLES))


def changed(doc, user, action, note=''):
    doc.save()
    bump(doc, user)
    from .reservation_history import capture
    capture(doc,user)
    audit(f'{doc.RESOURCE}.{action}', doc, actor=user, reason=note)
    emit(f'{doc.RESOURCE}.{action}', f'{doc.RESOURCE}:{doc.pk}:{doc.version}', {'id': str(doc.pk)})


def balance(lot, condition):
    return lot.events.filter(condition=condition).aggregate(q=Sum('qty'))['q'] or Decimal('0')


def evidence(doc):
    return FileObject.objects.filter(owner_type=doc._meta.label_lower, owner_id=doc.pk,
                                     status='complete', is_removed=False)


@transaction.atomic
def gate_create(user, po, vehicle, challan_no, challan_date, driver_name='', driver_phone=''):
    p = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
    if p.status != 'released':
        raise DomainError('Select a released PO', code='PO_NOT_RELEASED', status=409)
    if challan_date > business_date():
        raise DomainError('Challan date cannot be in the future')
    g = GateEntry.objects.create(org_id=p.org_id, entity_id=p.entity_id, project_id=p.project_id, site_id=p.site_id,
                                po=p, vehicle=vehicle.strip().upper(), challan_no=challan_no.strip(),
                                driver_name=(driver_name or '').strip(), driver_phone=(driver_phone or '').strip(),
                                challan_key=re.sub(r'[^A-Z0-9]', '', challan_no.upper()), challan_date=challan_date,
                                created_by=user, updated_by=user)
    if not g.challan_key:
        raise DomainError('Enter a challan number')
    g.document_no = next_document_no(p.entity, g.DOC_TYPE)
    changed(g, user, 'create')
    return g


def flags(r):
    out = []
    if GoodsReceipt.objects.filter(gate__po__vendor_id=r.gate.po.vendor_id, entity_id=r.entity_id,
                                    gate__challan_key=r.gate.challan_key).exclude(pk=r.pk).exclude(status__in=['cancelled','rejected']).exists():
        out.append('DUPLICATE_CHALLAN')
    if re.search(r'INV|INVOICE|BILL', r.gate.challan_no, re.I):
        out.append('DC_INVOICE_CONFUSION')
    policy = ReceiptPolicy.objects.filter(entity_id=r.entity_id).first()
    tolerance = policy.tolerance_pct if policy else Decimal('0')
    r.tolerance_pct = tolerance
    grouped = {}
    for ln in r.lines.select_related('schedule__line'):
        if not ln.schedule_id or ln.item_id != ln.schedule.line.item_id:
            out.append('UNEXPECTED_MATERIAL')
        else:
            grouped[ln.schedule_id] = grouped.get(ln.schedule_id, Decimal('0')) + ln.qty
    for sid, qty in grouped.items():
        schedule = PurchaseOrderSchedule.objects.get(pk=sid)
        received = GoodsReceiptLine.objects.filter(schedule_id=sid, receipt__status='posted').aggregate(q=Sum('qty'))['q'] or Decimal('0')
        if qty + received > schedule.qty * (1 + tolerance / 100):
            out.append('OVER_TOLERANCE')
    by_line = {}
    for ln in r.lines.select_related('schedule__line'):
        if ln.schedule_id and ln.item_id == ln.schedule.line.item_id:
            pol = ln.schedule.line
            by_line[pol.pk] = (pol, by_line.get(pol.pk, (pol, Decimal('0')))[1] + ln.qty)
    for pol, qty in by_line.values():
        if pol.received_qty + qty > pol.released_qty * (1 + tolerance / 100):
            out.append('OVER_TOLERANCE')
    return sorted(set(out))


@transaction.atomic
def create(user, gate, lines, partial_reason='', exception_reason='', require_photo=True):
    p = PurchaseOrder.objects.select_for_update().get(pk=gate.po_id)
    g = GateEntry.objects.select_for_update().get(pk=gate.pk)
    if p.status != 'released' or g.status != 'draft' or hasattr(g, 'receipt'):
        raise DomainError('Arrival already received or PO not released', code='INVALID_TRANSITION', status=409)
    if require_photo and not evidence(g).filter(content_type__startswith='image/').exists():
        raise DomainError('Attach a challan / vehicle photo to the gate entry first', code='PHOTO_REQUIRED')
    if not lines:
        raise DomainError('Add receipt lines')
    if not any(awaiting(l) > 0 for l in p.lines.all()):  # one GRN per PO; another only for a short-delivered balance
        raise DomainError('A GRN already covers this PO. A new GRN is allowed only for a balance that is still pending.', code='GRN_EXISTS', status=409)
    r = GoodsReceipt.objects.create(org_id=g.org_id, entity_id=g.entity_id, project_id=g.project_id, site_id=g.site_id,
                                    gate=g, partial_reason=partial_reason.strip(), exception_reason=exception_reason.strip(),
                                    created_by=user, updated_by=user)
    for ln in lines:
        schedule, item, bin = ln.get('schedule'), ln['item'], ln['bin']
        wh = bin.warehouse
        if not r.site_id and wh.site_id and wh.project_id == r.project_id:
            # PO without a site: the first site store counted into fixes the receipt's site.
            r.site_id = wh.site_id
            r.save(update_fields=['site_id'])
        if (schedule and schedule.line.po_id != p.pk or item.org_id != r.org_id or not item.is_active or
            wh.entity_id != r.entity_id or wh.project_id != r.project_id or wh.status != 'active' or not bin.is_active or
            wh.site_id and wh.site_id != r.site_id):
            raise DomainError('Receipt item, schedule and active bin must belong to this project', code='INVALID_SOURCE')
        if ln['qty'] <= 0:
            raise DomainError('Receipt quantity must be positive')
        GoodsReceiptLine.objects.create(receipt=r, uom=schedule.line.uom if schedule else item.base_uom,
                                        spec_snapshot=schedule.line.spec if schedule else '', **ln)
    _partial(r)
    r.flags = flags(r)
    r.document_no = next_document_no(r.entity, r.DOC_TYPE)
    changed(r, user, 'create')
    g.status = 'counted'
    changed(g, user, 'counted')
    return r


def _partial(r):
    grouped = {}
    for ln in r.lines.exclude(schedule=None):
        grouped[ln.schedule_id] = grouped.get(ln.schedule_id, Decimal('0')) + ln.qty
    for sid, qty in grouped.items():
        s = PurchaseOrderSchedule.objects.get(pk=sid)
        received = GoodsReceiptLine.objects.filter(schedule=s, receipt__status='posted').aggregate(q=Sum('qty'))['q'] or Decimal('0')
        if qty < max(s.qty - received, Decimal('0')) and not r.partial_reason:
            raise DomainError('Give a reason for partial delivery', field_errors={'partialReason': ['required']})


@transaction.atomic
def transition(user, receipt, action, expected_version, note='', authz=None):
    # Same lock order as close and all receiving writers: PO -> receipt -> gate.
    p = PurchaseOrder.objects.select_for_update().get(pk=receipt.gate.po_id)
    r = GoodsReceipt.objects.select_for_update().get(pk=receipt.pk)
    check_version(r, expected_version)
    if action == 'submit' and r.status in ('draft','returned'):
        if not (authz.can(r.RESOURCE, 'submit', r).allowed or r.created_by_id == user.pk):  # maker of a re-made GRN may submit it
            raise Forbidden('Not allowed')
        _partial(r)
        r.flags = flags(r)
        if 'DUPLICATE_CHALLAN' in r.flags:
            raise DomainError('Duplicate vendor + challan detected before posting', code='DUPLICATE_CHALLAN', status=409)
        if r.flags and not r.exception_reason.strip():
            raise DomainError('Explain receipt exceptions before checker review', code='RECEIPT_FLAGS', field_errors={'exceptionReason': r.flags})
        engine.submit(r, user)
        r.status = 'in_review'
    elif action in ('approve','return','reject') and r.status == 'in_review':
        outcome = engine.decide(r, user, action, note, authz=authz)
        if outcome == 'approved':
            r.flags = flags(r)
            if p.status != 'released':
                raise DomainError('PO is no longer released', code='PO_NOT_RELEASED', status=409)
            if 'DUPLICATE_CHALLAN' in r.flags:
                raise DomainError('Duplicate challan cannot be posted', code='DUPLICATE_CHALLAN', status=409)
            if r.flags and not note.strip():
                raise DomainError('Checker must explain approval of flagged receipt', code='RECEIPT_FLAGS')
            for ln in r.lines.select_related('schedule__line'):
                from .stock import base_factor, live_location
                live_location(ln.bin)
                factor = base_factor(ln.item, ln.uom)
                base_qty = ln.qty * factor
                if base_qty != base_qty.quantize(Decimal('.001')):
                    raise DomainError('Base-UOM conversion exceeds stock precision', code='UOM_PRECISION')
                ln.base_factor, ln.base_qty = factor, base_qty
                ln.save(update_fields=['base_factor', 'base_qty'])
                lot = StockLot.objects.create(org_id=r.org_id, entity_id=r.entity_id, project_id=r.project_id, site_id=r.site_id,
                    receipt_line=ln, item=ln.item, uom=ln.item.base_uom, bin=ln.bin, batch=ln.batch, heat=ln.heat,
                    spec_snapshot=ln.spec_snapshot, status='quarantine', created_by=user, updated_by=user,
                    document_no=next_document_no(r.entity, 'LOT'))
                cost = ln.schedule.line.rate / factor if ln.schedule_id else Decimal('0')
                StockEvent.objects.create(lot=lot, condition='quarantine', qty=base_qty, unit_cost=cost,
                                           source_key=f'grn:{ln.pk}', actor=user)
                qa = QualityInspection.objects.create(org_id=r.org_id, entity_id=r.entity_id, project_id=r.project_id,
                    site_id=r.site_id, lot=lot, created_by=user, updated_by=user, sampled_qty=base_qty, held_qty=base_qty, spec_snapshot=ln.spec_snapshot, source_kind='grn', source_pool_qty=base_qty)
                if p.qc_required:
                    emit('raw_material_qc.pending', f'qc:{qa.pk}', {'id':str(qa.pk), 'lotId':str(lot.pk)})
                else:  # PO says QC not required: accept the full batch now, keep the QC record for billing / audit
                    StockEvent.objects.create(lot=lot, condition='quarantine', qty=-base_qty, unit_cost=cost, source_key=f'qc:{qa.pk}:from', actor=user)
                    StockEvent.objects.create(lot=lot, condition='accepted', qty=base_qty, unit_cost=cost, source_key=f'qc:{qa.pk}:accepted', actor=user)
                    qa.accepted_qty, qa.held_qty, qa.status = base_qty, Decimal('0'), 'posted'
                    qa.results = 'QC not required on PO; accepted on GRN posting'
                    qa.save(update_fields=['accepted_qty', 'held_qty', 'status', 'results'])
                    audit('raw_material_qc.auto_accepted', qa, actor=user, reason='QC not required on PO')
                    from .billing_entitlements import record_qa
                    record_qa(user, qa)
                    lot.status = 'inspected'
                    lot.save(update_fields=['status'])
                if ln.schedule_id and ln.item_id == ln.schedule.line.item_id:
                    pol = ln.schedule.line
                    type(pol).objects.filter(pk=pol.pk).update(received_qty=F('received_qty') + ln.qty)
            r.status = 'posted'
            from .handoff import grn_posted
            grn_posted(r, user)
            g = GateEntry.objects.select_for_update().get(pk=r.gate_id)
            g.status = 'received'
            changed(g, user, 'receive')
            changed(p, user, 'receipt')
        elif outcome in ('returned','rejected'):
            r.status = outcome
    elif action == 'delete' and r.status in ('draft','returned','in_review','rejected'):
        # Client: Hitesh (super admin), management and super admin may delete a GRN not yet posted to stock.
        from iam.authz import Authz
        if not Authz(user).roles() & {'SUPER_ADMIN', 'MANAGEMENT_VIEWER'}:
            raise Forbidden('Only management / super admin can delete a GRN')
        if not note.strip():
            raise DomainError('Reason required to delete the GRN', field_errors={'note': ['required']})
        if r.status == 'in_review':
            engine.cancel(r)
        r.status = 'cancelled'
        g = GateEntry.objects.select_for_update().get(pk=r.gate_id)
        g.status = 'cancelled'
        changed(g, user, 'cancel', note)
        audit('goods_receipt.deleted', r, actor=user, reason=note)
    elif action == 'redo' and r.status == 'returned':
        # Returned GRN, vendor brings the material again: close this one and a fresh GRN is made on the same PO.
        if not can_redo(authz, r):
            raise Forbidden('Not allowed')
        r.status = 'cancelled'
        g = GateEntry.objects.select_for_update().get(pk=r.gate_id)
        g.status = 'cancelled'
        changed(g, user, 'cancel', 'GRN re-created after return')
        note = note.strip() or 'Returned GRN closed — GRN created again'
        audit('goods_receipt.redo', r, actor=user, reason=note)
    elif action == 'cancel' and r.status in ('draft','returned'):
        require(authz, r, 'submit')
        if not note.strip():
            raise DomainError('Cancellation reason required')
        r.status = 'cancelled'
    else:
        raise DomainError('Invalid receipt transition', code='INVALID_TRANSITION', status=409)
    changed(r, user, action, note)
    return r


@transaction.atomic
def close_po(user, po, expected_version, short=False, note='', authz=None):
    p = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
    check_version(p, expected_version)
    require(authz, p, 'close')
    if p.status != 'released':
        raise DomainError('Only released POs can close', code='INVALID_TRANSITION', status=409)
    if GoodsReceipt.objects.filter(gate__po=p, status__in=['draft','returned','in_review']).exists():
        raise DomainError('Resolve pending receipts before closing', code='PENDING_RECEIPTS', status=409)
    outstanding = sum((ln.outstanding for ln in p.lines.all()), Decimal('0'))
    if outstanding and not short:
        raise DomainError('Delivery is incomplete; short-close with a reason', code='INCOMPLETE_DELIVERY')
    if short:
        if not note.strip():
            raise DomainError('Short-close reason required')
        value = sum(((ln.amount + ln.tax + ln.freight) * ln.outstanding / ln.released_qty for ln in p.lines.all()), Decimal('0'))
        Commitment.objects.create(org_id=p.org_id, project_id=p.project_id, budget_code=_budget(p), source_type=p._meta.label_lower,
                                  source_id=p.pk, document_no=p.document_no, revision=p.revision, amount=-money(value), reason='short_close')
    p.status = 'closed'
    changed(p, user, 'short_close' if short else 'close', note)
    return p


def create_from_po(user, po, vehicle, challan_no, challan_date, lines, partial_reason='', exception_reason='', driver_name='', driver_phone=''):
    """Store keeper starts the GRN straight from a pending PO: the arrival (gate entry) is recorded in the same step.
    Challan / material photos and dispatch documents can be attached to the GRN afterwards (optional)."""
    with transaction.atomic():
        g = gate_create(user, po, vehicle, challan_no, challan_date, driver_name, driver_phone)
        return create(user, g, lines, partial_reason, exception_reason, require_photo=False)


OPEN_GRN = ('draft', 'returned', 'in_review')


def awaiting(line):
    """PO line qty still to be received, net of GRNs already made but not yet posted."""
    from django.db.models import Sum
    open_q = GoodsReceiptLine.objects.filter(schedule__line=line, receipt__status__in=OPEN_GRN).aggregate(q=Sum('qty'))['q'] or Decimal('0')
    return max(line.outstanding - open_q, Decimal('0'))
