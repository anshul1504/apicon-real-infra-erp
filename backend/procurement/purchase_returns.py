"""PR-08: reserve supplier stock, authorise exit, post once, reconcile credit independently."""
from core.services import business_date
import re
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core.services import DomainError, Forbidden, audit, check_version, next_document_no
from vendors.models import Vendor
from workflow import engine
from .models import (PurchaseReturn, PurchaseReturnLine, PurchaseReturnPass, PurchaseReturnCredit,
                     StockLot, StockEvent)
from .purchase_orders import money
from .receipts import balance, changed, evidence, require
from .stock import live_location, reserved

RESERVING = ('draft', 'returned', 'in_review', 'approved')
EDITABLE = ('draft', 'returned')


def normalise(value):
    return re.sub(r'[^A-Z0-9]', '', value.upper())


def held_for_return(lot, condition=None, exclude=None):
    qs = PurchaseReturnLine.objects.filter(lot=lot, purchase_return__status__in=RESERVING)
    if condition:
        qs = qs.filter(condition=condition)
    if exclude:
        qs = qs.exclude(purchase_return_id=exclude)
    return qs.aggregate(q=Sum('qty'))['q'] or Decimal('0')


def free_qty(lot, condition, exclude=None):
    # reserved() includes accepted supplier returns, so remove them before applying the optional exclusion.
    issue_reserved = reserved(lot) - held_for_return(lot, 'accepted') if condition == 'accepted' else Decimal('0')
    return max(balance(lot, condition) - issue_reserved - held_for_return(lot, condition, exclude), Decimal('0'))


def expected_credit(obj):
    return money(sum((ln.qty * ln.credit_unit_value for ln in obj.lines.all()), Decimal('0')))


def _lock_lots(ids):
    lots = list(StockLot.objects.filter(pk__in=ids).select_related('bin__warehouse'))
    for lot in sorted(lots, key=lambda l: (str(l.bin.warehouse_id), str(l.bin_id), str(l.pk))):
        live_location(lot.bin)
    return {l.pk: l for l in StockLot.objects.select_for_update().filter(pk__in=ids).order_by('pk')}


def _validate_lines(obj, proposed, lots):
    if not proposed:
        raise DomainError('Add at least one return batch', field_errors={'lines': ['required']})
    seen = set()
    for row in proposed:
        lot, qty, condition = lots[row['lot'].pk], row['qty'], row['condition']
        key = (lot.pk, condition)
        if key in seen:
            raise DomainError('A batch / condition may occur only once', code='DUPLICATE_LINE')
        seen.add(key)
        if qty <= 0 or qty != qty.quantize(Decimal('.001')) or condition not in ('accepted', 'rejected'):
            raise DomainError('Use positive base-UOM quantities from accepted or rejected stock', code='INVALID_QUANTITY')
        if lot.entity_id != obj.entity_id or lot.project_id != obj.project_id or lot.site_id != obj.site_id:
            raise DomainError('All batches must share the project and receipt site', code='INVALID_SOURCE')
        if not lot.origin_receipt_line or lot.origin_receipt_line.receipt.status != 'posted':
            raise DomainError('A supplier return requires a posted GRN batch', code='GRN_REQUIRED')
        if lot.origin_receipt_line.receipt.gate.po.vendor_id != obj.vendor_id:
            raise DomainError('All batches must come from the selected supplier', code='WRONG_VENDOR')
        if qty > free_qty(lot, condition, exclude=obj.pk):
            raise DomainError('Return exceeds the unreserved batch balance', code='INSUFFICIENT_STOCK', status=409)


def _credit_unit(lot):
    receipt_line = lot.origin_receipt_line
    if not receipt_line.schedule_id:
        return Decimal('0')  # unexpected material has no signed PO commercial basis
    pol = receipt_line.schedule.line
    # Use the receipt's posted conversion, even if the UOM master changes later.
    posted_qty = lot.provenance_lot.events.get(source_key=f'grn:{receipt_line.pk}').qty
    if posted_qty <= 0:
        raise DomainError('The GRN has no positive posted batch quantity', code='INVALID_SOURCE')
    return ((pol.amount + pol.tax + pol.freight) * receipt_line.qty /
            pol.released_qty / posted_qty).quantize(Decimal('.000001'))


@transaction.atomic
def create(user, *, vendor, lines, reason, notes='', authz):
    lots = _lock_lots([row['lot'].pk for row in lines])
    if not lines:
        raise DomainError('Add at least one return batch')
    first = lots[lines[0]['lot'].pk]
    if not authz.check(PurchaseReturn.RESOURCE, 'create_draft', entity_id=first.entity_id,
                       project_id=first.project_id, site_id=first.site_id).allowed:
        raise Forbidden('Not allowed')
    if vendor.org_id != user.org_id or not reason.strip():
        raise DomainError('Select a supplier and explain the return')
    obj = PurchaseReturn(org_id=first.org_id, entity_id=first.entity_id, project_id=first.project_id,
                         site_id=first.site_id, vendor=vendor, reason=reason.strip(), notes=notes,
                         created_by=user, updated_by=user)
    _validate_lines(obj, lines, lots)
    obj.document_no = next_document_no(first.entity, obj.DOC_TYPE)
    obj.save()
    for row in lines:
        lot = lots[row['lot'].pk]
        PurchaseReturnLine.objects.create(purchase_return=obj, lot=lot, condition=row['condition'],
                                           qty=row['qty'], credit_unit_value=_credit_unit(lot))
    for lot in lots.values():
        changed(lot, user, 'supplier_return_reserved')
    changed(obj, user, 'create', obj.reason)
    return obj


@transaction.atomic
def update(user, obj, expected_version, *, reason, notes='', lines=None, authz):
    lots = _lock_lots(list(obj.lines.values_list('lot_id', flat=True)))
    obj = PurchaseReturn.objects.select_for_update().get(pk=obj.pk)
    check_version(obj, expected_version)
    require(authz, obj, 'edit_draft')
    if obj.status not in EDITABLE:
        raise DomainError('Only draft or returned supplier returns can be edited', code='NOT_EDITABLE', status=409)
    if not reason.strip():
        raise DomainError('Return reason is required')
    if lines is not None:
        existing = {str(ln.pk): ln for ln in obj.lines.all()}
        if len(lines) != len(existing) or {str(l['line_id']) for l in lines} != set(existing):
            raise DomainError('Retain the same batches; cancel and recreate to change source lots', code='INVALID_SOURCE')
        proposed = [{'lot': lots[existing[str(l['line_id'])].lot_id], 'condition': existing[str(l['line_id'])].condition,
                     'qty': l['qty']} for l in lines]
        _validate_lines(obj, proposed, lots)
        for row in lines:
            ln = existing[str(row['line_id'])]
            ln.qty = row['qty']
            ln.save(update_fields=['qty'])
        for lot in lots.values():
            changed(lot, user, 'supplier_return_reserved')
    obj.reason, obj.notes = reason.strip(), notes
    changed(obj, user, 'update', reason)
    return obj


@transaction.atomic
def transition(user, obj, action, expected_version, note='', authz=None):
    lots = _lock_lots(list(obj.lines.values_list('lot_id', flat=True)))
    obj = PurchaseReturn.objects.select_for_update().get(pk=obj.pk)
    check_version(obj, expected_version)
    if action == 'submit' and obj.status in EDITABLE:
        require(authz, obj, 'submit')
        proposed = [{'lot': lots[ln.lot_id], 'condition': ln.condition, 'qty': ln.qty} for ln in obj.lines.all()]
        _validate_lines(obj, proposed, lots)
        engine.submit(obj, user, amount=expected_credit(obj))
        obj.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and obj.status == 'in_review':
        outcome = engine.decide(obj, user, action, note, authz=authz)
        if outcome in ('approved', 'returned', 'rejected'):
            obj.status = outcome
    elif action == 'cancel' and obj.status in (*EDITABLE, 'in_review', 'approved'):
        require(authz, obj, 'submit')
        if not note.strip():
            raise DomainError('Cancellation reason is required')
        engine.cancel(obj)
        for gate_pass in obj.passes.select_for_update().filter(status='active'):
            gate_pass.status = 'cancelled'
            changed(gate_pass, user, 'cancel', note)
        obj.status = 'cancelled'
    else:
        raise DomainError('Invalid supplier return transition', code='INVALID_TRANSITION', status=409)
    for lot in lots.values():
        changed(lot, user, 'supplier_return_reservation')
    changed(obj, user, action, note)
    return obj


@transaction.atomic
def create_pass(user, obj, expected_version, *, authz, **data):
    obj = PurchaseReturn.objects.select_for_update().get(pk=obj.pk)
    check_version(obj, expected_version)
    require(authz, obj, 'submit')
    if obj.status != 'approved':
        raise DomainError('Purchase approval is required before gate authorisation', code='NOT_APPROVED', status=409)
    if obj.passes.filter(status='active').exists():
        raise DomainError('Cancel the current pass before issuing a replacement', code='ACTIVE_PASS', status=409)
    now = timezone.now()
    if data['valid_until'] <= data['valid_from'] or data['valid_until'] <= now:
        raise DomainError('Choose a valid future gate-pass window', code='INVALID_WINDOW')
    data['vehicle'] = normalise(data['vehicle'])
    if not data['vehicle']:
        raise DomainError('Enter a vehicle registration')
    gate_pass = PurchaseReturnPass.objects.create(org_id=obj.org_id, entity_id=obj.entity_id, project_id=obj.project_id,
        site_id=obj.site_id, purchase_return=obj, status='active', created_by=user, updated_by=user,
        document_no=next_document_no(obj.entity, 'RGP'), **data)
    changed(gate_pass, user, 'create')
    changed(obj, user, 'gate_pass_created')
    return gate_pass


@transaction.atomic
def cancel_pass(user, gate_pass, expected_version, note, authz):
    obj = PurchaseReturn.objects.select_for_update().get(pk=gate_pass.purchase_return_id)
    gate_pass = PurchaseReturnPass.objects.select_for_update().get(pk=gate_pass.pk)
    check_version(gate_pass, expected_version)
    require(authz, obj, 'submit')
    if gate_pass.status != 'active' or not note.strip():
        raise DomainError('Only an unused pass can cancel with a reason', code='INVALID_TRANSITION', status=409)
    gate_pass.status = 'cancelled'
    changed(gate_pass, user, 'cancel', note)
    changed(obj, user, 'gate_pass_cancelled', note)
    return gate_pass


@transaction.atomic
def dispatch(user, gate_pass, expected_version, *, vehicle, driver_name, direction, note, authz, gate_authority=None):
    lots = _lock_lots(list(gate_pass.purchase_return.lines.values_list('lot_id', flat=True)))
    obj = PurchaseReturn.objects.select_for_update().get(pk=gate_pass.purchase_return_id)
    gate_pass = PurchaseReturnPass.objects.select_for_update().get(pk=gate_pass.pk)
    check_version(gate_pass, expected_version)
    require(authz, gate_pass, 'verify')
    if normalise(vehicle) != gate_pass.vehicle or driver_name.strip().casefold() != gate_pass.driver_name.strip().casefold() or direction != 'outward':
        raise DomainError('Vehicle, driver and outward direction must match the authorised pass', code='PASS_IDENTITY_MISMATCH')
    if gate_pass.status == 'consumed':
        return gate_pass  # no second movement/credit case, even with a new request key
    if gate_pass.status != 'active' or obj.status != 'approved':
        raise DomainError('Gate pass is not active for this return', code='PASS_NOT_ACTIVE', status=409)
    if not gate_pass.valid_from <= timezone.now() <= gate_pass.valid_until:
        raise DomainError('Gate pass is outside its validity window', code='PASS_EXPIRED', status=409)
    if user.pk == obj.created_by_id:
        raise Forbidden('The return maker cannot verify their own dispatch', code='SELF_DISPATCH')
    if gate_authority is not None:
        from .gate_passes import require_movement
        require_movement(gate_authority, user, gate_pass, 'supplier_return')
    if not note.strip() or not evidence(gate_authority or gate_pass).exists():
        raise DomainError('Attach dispatch proof and record gate verification findings', code='DISPATCH_PROOF_REQUIRED')
    proposed = [{'lot': lots[ln.lot_id], 'condition': ln.condition, 'qty': ln.qty} for ln in obj.lines.all()]
    _validate_lines(obj, proposed, lots)
    for ln in obj.lines.select_related('lot'):
        lot = lots[ln.lot_id]
        events = StockEvent.objects.filter(condition=ln.condition)
        events = events.filter(lot__bin_id=lot.bin_id, lot__item_id=lot.item_id) if ln.condition == 'accepted' else events.filter(lot=lot)
        qty, value = Decimal('0'), Decimal('0')
        for event in events:
            qty += event.qty
            value += event.qty * event.unit_cost
        ln.dispatch_unit_cost = (value / qty).quantize(Decimal('.000001')) if qty else Decimal('0')
        ln.save(update_fields=['dispatch_unit_cost'])
        StockEvent.objects.create(lot=lot, condition=ln.condition, qty=-ln.qty, unit_cost=ln.dispatch_unit_cost,
                                   source_key=f'purchase_return:{ln.pk}', actor=user)
        from .billing_entitlements import record_return
        record_return(user,ln)
        changed(lot, user, 'supplier_return_dispatched', note)
    obj.status = 'dispatched'
    gate_pass.status, gate_pass.consumed_at, gate_pass.consumed_by, gate_pass.gate_note = 'consumed', timezone.now(), user, note
    case = PurchaseReturnCredit.objects.create(org_id=obj.org_id, entity_id=obj.entity_id, project_id=obj.project_id,
        site_id=obj.site_id, purchase_return=obj, vendor=obj.vendor, expected_amount=expected_credit(obj),
        status='awaiting_credit', created_by=user, updated_by=user, document_no=next_document_no(obj.entity, 'PCR'))
    changed(case, user, 'opened')
    changed(obj, user, 'dispatched', note)
    changed(gate_pass, user, 'consumed', note)
    return gate_pass


@transaction.atomic
def update_credit(user, case, expected_version, *, authz, credit_note_no, credit_date, credited_amount, variance_reason='', correction_reason=''):
    Vendor.objects.select_for_update().get(pk=case.vendor_id)
    case = PurchaseReturnCredit.objects.select_for_update().get(pk=case.pk)
    check_version(case, expected_version)
    require(authz, case, 'edit_draft')
    if case.status not in ('awaiting_credit', 'returned', 'rejected'):
        raise DomainError('Credit case cannot be edited in this state', code='NOT_EDITABLE', status=409)
    if case.status == 'rejected' and not correction_reason.strip():
        raise DomainError('Explain the corrected note after finance rejection', code='CORRECTION_REASON_REQUIRED')
    key = normalise(credit_note_no)
    if not key or credit_date > business_date() or credited_amount < 0:
        raise DomainError('Enter a valid credit note, date and non-negative amount', code='INVALID_CREDIT')
    if credited_amount != case.expected_amount and not variance_reason.strip():
        raise DomainError('Explain the difference from the expected supplier credit', code='CREDIT_VARIANCE', field_errors={'varianceReason': ['required']})
    if PurchaseReturnCredit.objects.filter(entity_id=case.entity_id, vendor_id=case.vendor_id, credit_key=key).exclude(pk=case.pk).exists():
        raise DomainError('This supplier credit note is already linked', code='DUPLICATE_CREDIT_NOTE', status=409)
    audit('purchase_return_credit.snapshot', case, actor=user, data={
        'creditNoteNo': case.credit_note_no, 'creditedAmount': str(case.credited_amount), 'creditDate': str(case.credit_date), 'status': case.status})
    case.credit_note_no, case.credit_key, case.credit_date = credit_note_no.strip(), key, credit_date
    case.credited_amount, case.variance_reason = credited_amount, variance_reason.strip()
    if case.status == 'awaiting_credit':
        case.created_by = user
    if case.status == 'rejected':
        case.status = 'returned'
    changed(case, user, 'update', correction_reason or variance_reason)
    return case


@transaction.atomic
def credit_transition(user, case, action, expected_version, note='', authz=None):
    case = PurchaseReturnCredit.objects.select_for_update().get(pk=case.pk)
    check_version(case, expected_version)
    if action == 'submit' and case.status in ('awaiting_credit', 'returned'):
        require(authz, case, 'submit')
        if not case.credit_key or case.credited_amount is None:
            raise DomainError('Record the vendor credit note before submission', code='CREDIT_NOTE_REQUIRED')
        engine.submit(case, user, amount=case.credited_amount)
        case.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and case.status == 'in_review':
        if action == 'approve' and case.credited_amount != case.expected_amount and not note.strip():
            raise DomainError('Finance checker must explain reconciliation of a credit variance', code='CREDIT_VARIANCE')
        outcome = engine.decide(case, user, action, note, authz=authz)
        if outcome in ('approved', 'returned', 'rejected'):
            case.status = 'reconciled' if outcome == 'approved' else outcome
    else:
        raise DomainError('Invalid credit transition', code='INVALID_TRANSITION', status=409)
    changed(case, user, action, note)
    return case
