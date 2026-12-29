"""PR-12: base-UOM reservations, recipient confirmation and inspected cost-linked returns."""
from decimal import Decimal
from django.db import transaction
from django.db.models import Sum, F
from core.services import DomainError, Forbidden, audit, check_version, next_document_no
from iam.authz import Authz
from iam.models import User
from workflow import engine
from .models import MaterialIssue, MaterialRequestLine, MaterialRequest, MaterialReturn, StockLot, StockEvent, ConsumptionEvent
from .receipts import changed, require, balance
from .stock import available, base_factor, live_location
from .purchase_orders import money


def _positive(qty):
    if qty<=0 or qty!=qty.quantize(Decimal('.001')):raise DomainError('Use a positive quantity with at most three decimals')


def _recipient(user,project):
    if user.org_id!=project.org_id or not user.is_active or not Authz(user).check('material_issue','receive',entity_id=project.entity_id,project_id=project.pk).allowed:
        raise DomainError('Choose an authorised site recipient',code='INVALID_RECIPIENT')


@transaction.atomic
def reserve(user, *, request_line, lot, qty, recipient, expected_version):
    live_location(lot.bin)
    lot=StockLot.objects.select_for_update().get(pk=lot.pk)
    mr=MaterialRequest.objects.select_for_update().get(pk=request_line.request_id)
    ln=MaterialRequestLine.objects.select_for_update().get(pk=request_line.pk)
    check_version(mr,expected_version);_positive(qty);_recipient(recipient,mr.project)
    if mr.status!='approved' or lot.project_id!=mr.project_id or lot.entity_id!=mr.entity_id or lot.item_id!=ln.item_id:
        raise DomainError('Pick an approved request and matching project/material lot',code='INVALID_SOURCE')
    if qty>available(lot):raise DomainError('Not enough accepted, unreserved stock',code='INSUFFICIENT_STOCK',status=409)
    from .models import StockRule
    rule=StockRule.objects.filter(bin=lot.bin,item=lot.item).first()
    if not rule or rule.lot_policy=='fifo':
        oldest=next((l for l in StockLot.objects.filter(bin=lot.bin,item=lot.item,ownership=lot.ownership).order_by('created_at','pk') if available(l)>0),None)
        if oldest and oldest.pk!=lot.pk:raise DomainError('Issue the oldest accepted lot first (FIFO)',code='LOT_POLICY',status=409)

    factor=base_factor(ln.item,ln.uom);request_qty=qty/factor
    if request_qty!=request_qty.quantize(Decimal('.001')):raise DomainError('Quantity cannot be expressed in request UOM',code='UOM_PRECISION')
    if request_qty>ln.approved_qty-ln.reserved_qty-ln.issued_qty:
        raise DomainError('Reservation exceeds remaining approved demand',code='OVER_DEMAND',status=409)
    obj=MaterialIssue.objects.create(org_id=mr.org_id,entity_id=mr.entity_id,project_id=mr.project_id,site_id=mr.site_id,
        request_line=ln,lot=lot,qty=qty,request_qty=request_qty,recipient=recipient,status='reserved',created_by=user,updated_by=user,
        document_no=next_document_no(mr.entity,'ISS'))
    ln.reserved_qty+=request_qty;ln.save(update_fields=['reserved_qty']);changed(mr,user,'reserve')
    changed(obj,user,'reserve');return obj


@transaction.atomic
def confirm(user,issue,expected_version,authz):
    live_location(issue.lot.bin)
    lot=StockLot.objects.select_for_update().get(pk=issue.lot_id)
    mr=MaterialRequest.objects.select_for_update().get(pk=issue.request_line.request_id)
    ln=MaterialRequestLine.objects.select_for_update().get(pk=issue.request_line_id)
    obj=MaterialIssue.objects.select_for_update().get(pk=issue.pk)
    check_version(obj,expected_version);require(authz,obj,'receive')
    if obj.recipient_id!=user.pk:raise Forbidden('Only the named recipient can confirm issue',code='WRONG_RECIPIENT')
    if obj.created_by_id==user.pk:
        from workflow.engine import self_approval_exempt
        if not self_approval_exempt(user,'material_issue'):raise Forbidden('Storekeeper cannot confirm own issue',code='SELF_APPROVAL')
        audit('material_issue.self_confirmed',obj,actor=user,reason='Maker-checker exception for this person (client approved)')
    if obj.status!='reserved':raise DomainError('Issue is not reserved',code='INVALID_TRANSITION',status=409)
    if balance(lot,'accepted')<obj.qty:raise DomainError('Accepted stock balance changed',code='INSUFFICIENT_STOCK',status=409)
    # Moving weighted average for this material in its bin and ownership (client free-issue stock is never averaged with
    # purchased stock). All writers lock the bin.
    events=StockEvent.objects.filter(lot__bin=lot.bin,lot__item=lot.item,lot__ownership=lot.ownership,condition='accepted')
    total=Decimal('0');value=Decimal('0')
    for e in events:total+=e.qty;value+=e.qty*e.unit_cost
    cost=(value/total).quantize(Decimal('.000001')) if total>0 else Decimal('0')
    obj.unit_cost=cost;obj.status='posted'
    StockEvent.objects.create(lot=lot,condition='accepted',qty=-obj.qty,unit_cost=cost,source_key=f'issue:{obj.pk}',actor=user)
    ConsumptionEvent.objects.create(issue=obj,wbs=ln.wbs,qty=obj.qty,amount=money(obj.qty*cost),source_key=f'issue:{obj.pk}')
    ln.reserved_qty-=obj.request_qty;ln.issued_qty+=obj.request_qty;ln.save(update_fields=['reserved_qty','issued_qty'])
    changed(mr,user,'issue');changed(lot,user,'issue');changed(obj,user,'confirm');return obj


@transaction.atomic
def cancel(user,issue,expected_version,note,authz):
    live_location(issue.lot.bin)
    StockLot.objects.select_for_update().get(pk=issue.lot_id)
    mr=MaterialRequest.objects.select_for_update().get(pk=issue.request_line.request_id)
    ln=MaterialRequestLine.objects.select_for_update().get(pk=issue.request_line_id)
    obj=MaterialIssue.objects.select_for_update().get(pk=issue.pk)
    check_version(obj,expected_version);require(authz,obj,'submit')
    if obj.status!='reserved' or not note.strip():raise DomainError('Only a reserved issue can cancel with a reason')
    ln.reserved_qty-=obj.request_qty;ln.save(update_fields=['reserved_qty']);obj.status='cancelled'
    changed(mr,user,'release_reservation');changed(obj,user,'cancel',note);return obj


@transaction.atomic
def return_create(user, *, issue, qty, condition, reason, expected_version, authz):
    live_location(issue.lot.bin)
    StockLot.objects.select_for_update().get(pk=issue.lot_id)
    obj=MaterialIssue.objects.select_for_update().get(pk=issue.pk)
    check_version(obj,expected_version);require(authz,obj,'return')
    if obj.status!='posted':raise DomainError('Return must reference a posted issue',code='INVALID_SOURCE')
    if user.pk != obj.recipient_id and not authz.can(obj.RESOURCE,'submit',obj).allowed:
        raise Forbidden('Only the recipient or storekeeper can request this return')
    _positive(qty)
    held=obj.returns.exclude(status__in=['rejected','cancelled']).aggregate(q=Sum('qty'))['q'] or Decimal('0')
    if qty>obj.qty-held:raise DomainError('Return exceeds net issued quantity',code='OVER_RETURN',status=409)
    if not reason.strip():raise DomainError('Return reason required')
    r=MaterialReturn.objects.create(org_id=obj.org_id,entity_id=obj.entity_id,project_id=obj.project_id,site_id=obj.site_id,
        issue=obj,qty=qty,condition=condition,reason=reason,created_by=user,updated_by=user,
        document_no=next_document_no(obj.entity,'SRET'))
    engine.submit(r,user);r.status='in_review';changed(r,user,'create',reason);changed(obj,user,'return_requested')
    return r


@transaction.atomic
def return_decide(user,ret,action,expected_version,note,authz):
    live_location(ret.issue.lot.bin)
    lot=StockLot.objects.select_for_update().get(pk=ret.issue.lot_id)
    mr=MaterialRequest.objects.select_for_update().get(pk=ret.issue.request_line.request_id)
    ln=MaterialRequestLine.objects.select_for_update().get(pk=ret.issue.request_line_id)
    issue=MaterialIssue.objects.select_for_update().get(pk=ret.issue_id)
    obj=MaterialReturn.objects.select_for_update().get(pk=ret.pk)
    check_version(obj,expected_version)
    if obj.status!='in_review' or action not in ('approve','reject'):raise DomainError('Invalid return transition',code='INVALID_TRANSITION',status=409)
    if not note.strip():raise DomainError('Record inspection condition and decision note')
    outcome=engine.decide(obj,user,action,note,authz=authz)
    if outcome=='approved':
        already=issue.returns.filter(status='posted').aggregate(q=Sum('qty'))['q'] or Decimal('0')
        if obj.qty+already>issue.qty:raise DomainError('Return exceeds net issue',code='OVER_RETURN',status=409)
        # Return at the original issue cost; this is a linked consumption reversal.
        StockEvent.objects.create(lot=lot,condition=obj.condition,qty=obj.qty,unit_cost=issue.unit_cost,source_key=f'return:{obj.pk}',actor=user)
        original=issue.consumption.get(source_key=f'issue:{issue.pk}')
        remaining=original.amount+sum((e.amount for e in issue.consumption.exclude(pk=original.pk)),Decimal('0'))
        amount=remaining if already+obj.qty==issue.qty else money(obj.qty*issue.unit_cost)
        ConsumptionEvent.objects.create(issue=issue,wbs=ln.wbs,qty=-obj.qty,amount=-amount,source_key=f'return:{obj.pk}')
        request_qty=obj.qty*issue.request_qty/issue.qty
        if request_qty!=request_qty.quantize(Decimal('.001')):raise DomainError('Return does not fit request UOM precision',code='UOM_PRECISION')
        ln.issued_qty-=request_qty;ln.save(update_fields=['issued_qty'])
        obj.status='posted';obj.inspection_note=note
        if obj.condition=='quarantine':
            from .models import QualityInspection
            qa=QualityInspection.objects.create(org_id=obj.org_id,entity_id=obj.entity_id,project_id=obj.project_id,site_id=obj.site_id,
                lot=lot,sampled_qty=obj.qty,held_qty=obj.qty,spec_snapshot=lot.spec_snapshot,created_by=user,updated_by=user,source_kind='return',source_pool_qty=obj.qty)
            changed(qa,user,'return_inspection')
        changed(mr,user,'return');changed(lot,user,'return')
    elif outcome=='rejected':obj.status='rejected'
    changed(obj,user,action,note);changed(issue,user,'return_decided',note);return obj
