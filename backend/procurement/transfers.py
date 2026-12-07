"""PR-09: accepted stock reservations, separate transit ledger, receipts and reconciled discrepancies."""
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core.services import DomainError, Forbidden, check_version, next_document_no
from masters.models import Bin, Warehouse
from workflow import engine
from .models import (MaterialTransfer, MaterialTransferLine, TransferTransitEvent, TransferReceipt,
                     TransferReceiptLine, TransferDiscrepancy, StockLot, StockEvent, QualityInspection)
from .purchase_orders import money
from .receipts import balance, changed, evidence, require
from .stock import available

RESERVING = ('draft', 'returned', 'in_review', 'approved')
PENDING = ('draft', 'returned', 'in_review')
MOVING = ('dispatched', 'part_received', 'received')


def transfer_reserved(lot):
    return MaterialTransferLine.objects.filter(lot=lot, transfer__status__in=RESERVING).aggregate(q=Sum('qty'))['q'] or Decimal('0')


def transit_qty(line):
    return line.transit_events.aggregate(q=Sum('qty'))['q'] or Decimal('0')


def held_transit(line, receipt_id=None, discrepancy_id=None):
    receipts = TransferReceiptLine.objects.filter(transfer_line=line, receipt__status__in=PENDING)
    discrepancies = TransferDiscrepancy.objects.filter(transfer_line=line, status__in=PENDING)
    if receipt_id:
        receipts = receipts.exclude(receipt_id=receipt_id)
    if discrepancy_id:
        discrepancies = discrepancies.exclude(pk=discrepancy_id)
    return ((receipts.aggregate(q=Sum('qty'))['q'] or Decimal('0')) +
            (discrepancies.aggregate(q=Sum('qty'))['q'] or Decimal('0')))


def free_transit(line, receipt_id=None, discrepancy_id=None):
    return max(transit_qty(line) - held_transit(line, receipt_id, discrepancy_id), Decimal('0'))


def _positive(qty):
    if qty <= 0 or qty != qty.quantize(Decimal('.001')):
        raise DomainError('Use a positive quantity with at most three decimals', code='INVALID_QUANTITY')


def _lock_locations(bin_ids):
    bins = list(Bin.objects.filter(pk__in=set(bin_ids)).select_related('warehouse'))
    # All transfer writers acquire both locations in the same order, including opposing shipments.
    list(Warehouse.objects.select_for_update().filter(pk__in={b.warehouse_id for b in bins}).order_by('pk'))
    locked = list(Bin.objects.select_for_update().filter(pk__in={b.pk for b in bins}).order_by('pk'))
    for b in locked:
        wh = b.warehouse
        if not b.is_active or wh.status != 'active' or not wh.project_id or wh.project.status == 'closed':
            raise DomainError('Both transfer locations must be active project stores', code='LOCATION_CLOSED', status=409)
    return {b.pk: b for b in locked}


def _locked_transfer(obj):
    lots = list(obj.lines.select_related('lot').all())
    _lock_locations([l.lot.bin_id for l in lots] + [obj.destination_bin_id])
    list(StockLot.objects.select_for_update().filter(pk__in=[l.lot_id for l in lots]).order_by('pk'))
    return MaterialTransfer.objects.select_for_update().get(pk=obj.pk)


def _validate(obj, rows, lots):
    if not rows:
        raise DomainError('Choose at least one source batch')
    seen = set()
    for row in rows:
        lot = lots[row['lot'].pk]
        _positive(row['qty'])
        if lot.pk in seen:
            raise DomainError('Each batch may occur only once', code='DUPLICATE_LINE')
        seen.add(lot.pk)
        if lot.entity_id != obj.entity_id or lot.project_id != obj.project_id or lot.site_id != obj.site_id:
            raise DomainError('Source lots must share legal entity, project and receipt site', code='INVALID_SOURCE')
        if lot.ownership == 'client' and obj.destination_project_id != lot.project_id:
            raise DomainError('Client free-issue material is bound to its project and cannot move to another project', code='CLIENT_MATERIAL_PROJECT_BOUND')
        if lot.bin_id == obj.destination_bin_id:
            raise DomainError('Source and destination bin must differ', code='SAME_LOCATION')
        own = obj.lines.filter(lot=lot).aggregate(q=Sum('qty'))['q'] if obj.pk and not obj._state.adding else Decimal('0')
        own = own or Decimal('0')
        if row['qty'] > available(lot) + own:
            raise DomainError('Transfer exceeds accepted, unreserved source stock', code='INSUFFICIENT_STOCK', status=409)


def _unit_cost(lot):
    qty = value = Decimal('0')
    for e in StockEvent.objects.filter(lot__bin_id=lot.bin_id, lot__item_id=lot.item_id, lot__ownership=lot.ownership, condition='accepted'):
        qty += e.qty
        value += e.qty * e.unit_cost
    return (value / qty).quantize(Decimal('.000001')) if qty else Decimal('0')


def _estimated(obj):
    return money(sum((l.qty * _unit_cost(l.lot) for l in obj.lines.all()), Decimal('0')))


def _refresh(obj):
    remaining = sum((transit_qty(l) for l in obj.lines.all()), Decimal('0'))
    received = TransferReceiptLine.objects.filter(transfer_line__transfer=obj, receipt__status='posted').exists()
    obj.status = 'received' if remaining == 0 else 'part_received' if received else 'dispatched'


@transaction.atomic
def create(user, *, destination_bin, lines, reason, notes='', authz):
    if not lines or not reason.strip():
        raise DomainError('Add batches and a transfer reason')
    sources = list(StockLot.objects.filter(pk__in=[l['lot'].pk for l in lines]))
    locations = _lock_locations([l.bin_id for l in sources] + [destination_bin.pk])
    lots = {l.pk: l for l in StockLot.objects.select_for_update().filter(pk__in=[l.pk for l in sources]).order_by('pk')}
    first = lots[lines[0]['lot'].pk]
    if not authz.check('material_transfer', 'create_draft', entity_id=first.entity_id,
                       project_id=first.project_id, site_id=first.site_id).allowed:
        raise Forbidden('Not authorised at the origin')
    wh = locations[destination_bin.pk].warehouse
    if wh.entity_id != first.entity_id:
        raise DomainError('Internal transfers must remain within the legal entity', code='CROSS_ENTITY_TRANSFER')
    obj = MaterialTransfer(org_id=first.org_id, entity_id=first.entity_id, project_id=first.project_id, site_id=first.site_id,
        destination_bin=destination_bin, destination_project_id=wh.project_id, destination_site_id=wh.site_id,
        reason=reason.strip(), notes=notes, created_by=user, updated_by=user)
    _validate(obj, lines, lots)
    obj.document_no = next_document_no(obj.entity, obj.DOC_TYPE)
    obj.save()
    for row in lines:
        MaterialTransferLine.objects.create(transfer=obj, lot=lots[row['lot'].pk], qty=row['qty'])
    for lot in lots.values():
        changed(lot, user, 'transfer_reserved')
    changed(obj, user, 'create', reason)
    return obj


@transaction.atomic
def update(user, obj, expected_version, *, reason, notes='', quantities=None, authz):
    obj = _locked_transfer(obj)
    check_version(obj, expected_version)
    require(authz, obj, 'edit_draft')
    if obj.status not in ('draft', 'returned') or not reason.strip():
        raise DomainError('Only draft / returned transfers can be corrected', code='NOT_EDITABLE', status=409)
    if quantities is not None:
        existing = {str(l.pk): l for l in obj.lines.select_related('lot')}
        if len(quantities) != len(existing) or {str(q['line_id']) for q in quantities} != set(existing):
            raise DomainError('Retain the original batches; cancel/recreate to change locations or lots', code='INVALID_SOURCE')
        rows = [{'lot': existing[str(q['line_id'])].lot, 'qty': q['qty']} for q in quantities]
        _validate(obj, rows, {l.lot_id: l.lot for l in existing.values()})
        for q in quantities:
            l = existing[str(q['line_id'])]
            l.qty = q['qty']
            l.save(update_fields=['qty'])
            changed(l.lot, user, 'transfer_reserved')
    obj.reason, obj.notes = reason.strip(), notes
    changed(obj, user, 'update', reason)
    return obj


@transaction.atomic
def transition(user, obj, action, expected_version, note='', authz=None):
    obj = _locked_transfer(obj)
    check_version(obj, expected_version)
    if action == 'submit' and obj.status in ('draft', 'returned'):
        require(authz, obj, 'submit')
        engine.submit(obj, user, amount=_estimated(obj))
        obj.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and obj.status == 'in_review':
        outcome = engine.decide(obj, user, action, note, authz=authz)
        if outcome in ('approved', 'returned', 'rejected'):
            obj.status = outcome
    elif action == 'cancel' and obj.status in RESERVING:
        require(authz, obj, 'submit')
        if not note.strip():
            raise DomainError('Cancellation reason is required')
        engine.cancel(obj)
        obj.status = 'cancelled'
    elif action == 'close' and obj.status in MOVING:
        require(authz, obj, 'close')
        if any(transit_qty(l) != 0 for l in obj.lines.all()) or obj.receipts.filter(status__in=PENDING).exists() or TransferDiscrepancy.objects.filter(transfer_line__transfer=obj, status__in=PENDING).exists():
            raise DomainError('Resolve every in-transit quantity and pending investigation before closing', code='UNRECONCILED_TRANSIT', status=409)
        if TransferTransitEvent.objects.filter(line__transfer=obj, kind='loss').exists() and not note.strip():
            raise DomainError('Reasoned closure is required after a loss')
        obj.status = 'closed'
    else:
        raise DomainError('Invalid transfer transition', code='INVALID_TRANSITION', status=409)
    for ln in obj.lines.select_related('lot'):
        changed(ln.lot, user, 'transfer_reservation')
    changed(obj, user, action, note)
    return obj


@transaction.atomic
def dispatch(user, obj, expected_version, *, vehicle, shipment_ref, note, authz, gate_authority=None):
    obj = _locked_transfer(obj)
    check_version(obj, expected_version)
    if gate_authority is None:
        require(authz, obj, 'dispatch')
    else:
        from .gate_passes import require_movement
        require_movement(gate_authority, user, obj, 'transfer_out')
    if obj.status in (*MOVING, 'closed') and obj.dispatched_at:
        return obj
    if obj.status != 'approved':
        raise DomainError('Transfer must be approved before dispatch', code='NOT_APPROVED', status=409)
    if not vehicle.strip() or not shipment_ref.strip():
        raise DomainError('Vehicle and shipment reference are required')
    if not note.strip() or not evidence(gate_authority or obj).exists():
        raise DomainError('Attach shipment evidence and record dispatch findings', code='SHIPMENT_PROOF_REQUIRED')
    for ln in obj.lines.select_related('lot__bin', 'lot__item'):
        if balance(ln.lot, 'accepted') < ln.qty:
            raise DomainError('Source accepted balance changed', code='INSUFFICIENT_STOCK', status=409)
        ln.dispatch_unit_cost = _unit_cost(ln.lot)
        ln.save(update_fields=['dispatch_unit_cost'])
        StockEvent.objects.create(lot=ln.lot, condition='accepted', qty=-ln.qty, unit_cost=ln.dispatch_unit_cost,
                                   source_key=f'transfer_out:{ln.pk}', actor=user)
        TransferTransitEvent.objects.create(line=ln, qty=ln.qty, kind='dispatched', unit_cost=ln.dispatch_unit_cost,
                                            source_key=f'transfer_dispatch:{ln.pk}', actor=user)
        changed(ln.lot, user, 'transfer_dispatched', note)
    obj.status, obj.vehicle, obj.shipment_ref = 'dispatched', vehicle.strip().upper(), shipment_ref.strip()
    obj.dispatched_at, obj.dispatched_by = timezone.now(), user
    changed(obj, user, 'dispatch', note)
    return obj


def _receipt_rows(obj, rows, receipt_id=None):
    existing = {l.pk: l for l in obj.lines.all()}
    seen = set()
    for row in rows:
        line = existing.get(row['transfer_line'].pk)
        if not line or line.pk in seen:
            raise DomainError('Choose distinct lines from this shipment', code='INVALID_SOURCE')
        seen.add(line.pk)
        _positive(row['qty'])
        if row['condition'] not in ('accepted', 'quarantine', 'rejected'):
            raise DomainError('Select the observed receipt condition')
        if row['qty'] > free_transit(line, receipt_id=receipt_id):
            raise DomainError('Cannot receive more than the free dispatched transit balance', code='OVER_RECEIPT', status=409)


@transaction.atomic
def receive(user, obj, expected_version, *, receipt_ref, note, lines, authz):
    obj = _locked_transfer(obj)
    check_version(obj, expected_version)
    require(authz, obj, 'receive')
    if obj.status not in MOVING or not obj.dispatched_at:
        raise DomainError('Destination cannot receive an undispatched shipment', code='NOT_DISPATCHED', status=409)
    if user.pk == obj.dispatched_by_id:
        raise Forbidden('The dispatcher cannot confirm the destination receipt', code='SELF_RECEIPT')
    if not lines or not note.strip():
        raise DomainError('Count the actual delivery and record receiving findings')
    _receipt_rows(obj, lines)
    from .purchase_returns import normalise
    key = normalise(receipt_ref)
    if not key or obj.receipts.filter(receipt_key=key).exists():
        raise DomainError('This shipment receipt reference is already recorded or invalid', code='DUPLICATE_RECEIPT', status=409)
    receipt = TransferReceipt.objects.create(org_id=obj.org_id, entity_id=obj.entity_id, project_id=obj.destination_project_id,
        site_id=obj.destination_site_id, origin_project_id=obj.project_id, origin_site_id=obj.site_id, transfer=obj,
        receipt_ref=receipt_ref, receipt_key=key, note=note, created_by=user, updated_by=user,
        document_no=next_document_no(obj.entity, 'TRC'))
    for row in lines:
        TransferReceiptLine.objects.create(receipt=receipt, **row)
    changed(receipt, user, 'create', note)
    changed(obj, user, 'receipt_counted', note)
    return receipt


@transaction.atomic
def receipt_transition(user, receipt, action, expected_version, note='', authz=None):
    obj = _locked_transfer(receipt.transfer)
    receipt = TransferReceipt.objects.select_for_update().get(pk=receipt.pk)
    check_version(receipt, expected_version)
    if action == 'submit' and receipt.status in ('draft', 'returned'):
        require(authz, receipt, 'submit')
        if not evidence(receipt).exists():
            raise DomainError('Attach receiving / condition evidence', code='RECEIPT_PROOF_REQUIRED')
        engine.submit(receipt, user, amount=money(sum((l.qty * l.transfer_line.dispatch_unit_cost for l in receipt.lines.all()), Decimal('0'))))
        receipt.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and receipt.status == 'in_review':
        outcome = engine.decide(receipt, user, action, note, authz=authz)
        if outcome == 'approved':
            if obj.status not in MOVING:
                raise DomainError('Shipment is not open for receiving', code='INVALID_TRANSITION', status=409)
            rows = [{'transfer_line': l.transfer_line, 'qty': l.qty, 'condition': l.condition} for l in receipt.lines.all()]
            _receipt_rows(obj, rows, receipt.pk)
            for row in receipt.lines.select_related('transfer_line__lot'):
                origin = row.transfer_line.lot
                lot = StockLot.objects.create(org_id=obj.org_id, entity_id=obj.entity_id, project_id=obj.destination_project_id,
                    site_id=obj.destination_site_id, bin=obj.destination_bin, parent_lot=origin, item=origin.item, uom=origin.uom,
                    batch=origin.batch, heat=origin.heat, spec_snapshot=origin.spec_snapshot, status=row.condition, ownership=origin.ownership,
                    document_no=next_document_no(obj.entity, 'LOT'), created_by=user, updated_by=user)
                StockEvent.objects.create(lot=lot, condition=row.condition, qty=row.qty, unit_cost=row.transfer_line.dispatch_unit_cost,
                                          source_key=f'transfer_in:{row.pk}', actor=user)
                TransferTransitEvent.objects.create(line=row.transfer_line, qty=-row.qty, kind='received',
                    unit_cost=row.transfer_line.dispatch_unit_cost, source_key=f'transfer_receipt:{row.pk}', actor=user)
                row.destination_lot = lot
                row.save(update_fields=['destination_lot'])
                if row.condition == 'quarantine':
                    task = QualityInspection.objects.create(org_id=obj.org_id, entity_id=obj.entity_id,
                        project_id=obj.destination_project_id, site_id=obj.destination_site_id, lot=lot,
                        sampled_qty=row.qty, held_qty=row.qty, spec_snapshot=lot.spec_snapshot, created_by=user, updated_by=user, source_kind='transfer', source_pool_qty=row.qty)
                    changed(task, user, 'transfer_inspection')
                changed(lot, user, 'transfer_received', receipt.note)
            receipt.status = 'posted'
        elif outcome in ('returned', 'rejected'):
            receipt.status = outcome
    elif action == 'cancel' and receipt.status in ('draft', 'returned'):
        require(authz, receipt, 'submit')
        if not note.strip():
            raise DomainError('Cancellation reason required')
        receipt.status = 'cancelled'
    else:
        raise DomainError('Invalid receiving transition', code='INVALID_TRANSITION', status=409)
    changed(receipt, user, action, note)
    _refresh(obj)
    changed(obj, user, 'receipt_updated', note)
    return receipt


@transaction.atomic
def discrepancy_create(user, obj, expected_version, *, transfer_line, qty, resolution, reason, authz):
    obj = _locked_transfer(obj)
    check_version(obj, expected_version)
    if not authz.can('transfer_discrepancy', 'create_draft', obj).allowed:
        raise Forbidden('Only the authorised destination can open this discrepancy')
    if obj.status not in MOVING or transfer_line.transfer_id != obj.pk:
        raise DomainError('Select a dispatched line of this shipment', code='INVALID_SOURCE')
    _positive(qty)
    if qty > free_transit(transfer_line):
        raise DomainError('Investigation exceeds free in-transit balance', code='OVER_DISCREPANCY', status=409)
    if resolution not in ('loss', 'returned_to_origin') or not reason.strip():
        raise DomainError('Document the discrepancy and proposed loss / return resolution')
    d = TransferDiscrepancy.objects.create(org_id=obj.org_id, entity_id=obj.entity_id, project_id=obj.project_id,
        site_id=obj.site_id, destination_project_id=obj.destination_project_id, destination_site_id=obj.destination_site_id,
        transfer_line=transfer_line, qty=qty, resolution=resolution, reason=reason, created_by=user, updated_by=user,
        document_no=next_document_no(obj.entity, 'TDC'))
    changed(d, user, 'create', reason)
    changed(obj, user, 'investigation_opened', reason)
    return d


@transaction.atomic
def discrepancy_transition(user, discrepancy, action, expected_version, note='', authz=None):
    obj = _locked_transfer(discrepancy.transfer_line.transfer)
    d = TransferDiscrepancy.objects.select_for_update().get(pk=discrepancy.pk)
    check_version(d, expected_version)
    if action == 'submit' and d.status in ('draft', 'returned'):
        require(authz, d, 'submit')
        if not evidence(d).exists():
            raise DomainError('Attach discrepancy / returned-goods evidence', code='DISCREPANCY_PROOF_REQUIRED')
        engine.submit(d, user, amount=money(d.qty * d.transfer_line.dispatch_unit_cost))
        d.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and d.status == 'in_review':
        if action == 'approve' and not note.strip():
            raise DomainError('Both reviewers must record their investigation findings')
        outcome = engine.decide(d, user, action, note, authz=authz)
        if outcome == 'approved':
            line = d.transfer_line
            if d.qty > free_transit(line, discrepancy_id=d.pk):
                raise DomainError('Transit balance has changed', code='OVER_DISCREPANCY', status=409)
            kind = 'loss' if d.resolution == 'loss' else 'returned'
            TransferTransitEvent.objects.create(line=line, qty=-d.qty, kind=kind, unit_cost=line.dispatch_unit_cost,
                                               source_key=f'transfer_discrepancy:{d.pk}', actor=user)
            if kind == 'returned':
                StockEvent.objects.create(lot=line.lot, condition='accepted', qty=d.qty, unit_cost=line.dispatch_unit_cost,
                                          source_key=f'transfer_back:{d.pk}', actor=user)
                changed(line.lot, user, 'transfer_returned', note)
            d.status = 'posted'
        elif outcome in ('returned', 'rejected'):
            d.status = outcome
    elif action == 'cancel' and d.status in ('draft', 'returned', 'in_review'):
        require(authz, d, 'submit')
        if not note.strip():
            raise DomainError('Investigation withdrawal reason required')
        engine.cancel(d)
        d.status = 'cancelled'
    else:
        raise DomainError('Invalid discrepancy transition', code='INVALID_TRANSITION', status=409)
    changed(d, user, action, note)
    _refresh(obj)
    changed(obj, user, 'investigation_updated', note)
    return d


@transaction.atomic
def receipt_update(user, receipt, expected_version, *, note, lines, authz):
    obj = _locked_transfer(receipt.transfer)
    r = TransferReceipt.objects.select_for_update().get(pk=receipt.pk)
    check_version(r, expected_version)
    require(authz, r, 'edit_draft')
    if r.status not in ('draft', 'returned') or not note.strip() or not lines:
        raise DomainError('Correct draft / returned receipts with actual quantities and findings', code='NOT_EDITABLE', status=409)
    _receipt_rows(obj, lines, r.pk)
    r.lines.all().delete()
    for row in lines:
        TransferReceiptLine.objects.create(receipt=r, **row)
    r.note = note
    changed(r, user, 'update', note)
    changed(obj, user, 'receipt_corrected', note)
    return r


@transaction.atomic
def discrepancy_update(user, discrepancy, expected_version, *, qty, reason, resolution, authz):
    obj = _locked_transfer(discrepancy.transfer_line.transfer)
    d = TransferDiscrepancy.objects.select_for_update().get(pk=discrepancy.pk)
    check_version(d, expected_version)
    require(authz, d, 'edit_draft')
    if d.status not in ('draft','returned'):
        raise DomainError('Investigation cannot be edited', code='NOT_EDITABLE', status=409)
    _positive(qty)
    if qty > free_transit(d.transfer_line, discrepancy_id=d.pk):
        raise DomainError('Investigation exceeds free transit balance', code='OVER_DISCREPANCY', status=409)
    if not reason.strip() or resolution not in ('loss','returned_to_origin'):
        raise DomainError('Record findings and a valid resolution')
    d.qty, d.reason, d.resolution = qty, reason, resolution
    changed(d, user, 'update', reason)
    changed(obj, user, 'investigation_corrected', reason)
    return d
