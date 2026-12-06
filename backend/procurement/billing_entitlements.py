"""Original GRN quality entitlement is independent of current stock and reinspection of returns."""
from decimal import Decimal
from django.db import transaction
from django.db.models import Sum
from core.services import DomainError,Forbidden,check_version
from vendors.models import Vendor
from .models import ReceiptAcceptanceEvent,StockEvent,QualityInspection,StockLot
from .receipts import changed,require,evidence


def posted_base(line):
    return StockEvent.objects.get(source_key=f'grn:{line.pk}').qty


def accepted_base(line):
    return max(ReceiptAcceptanceEvent.objects.filter(receipt_line=line).aggregate(q=Sum('qty'))['q'] or Decimal('0'),Decimal('0'))


def record_qa(user,obj):
    if obj.source_kind!='grn' or obj.accepted_qty<=0 or not obj.lot.receipt_line_id:return
    line=obj.lot.receipt_line
    Vendor.objects.select_for_update().get(pk=line.receipt.gate.po.vendor_id)
    if ReceiptAcceptanceEvent.objects.filter(inspection=obj).exists():return
    already=ReceiptAcceptanceEvent.objects.filter(receipt_line=line,kind='qa_accept').aggregate(q=Sum('qty'))['q'] or Decimal('0')
    if already+obj.accepted_qty>posted_base(line):raise DomainError('Original receipt acceptance exceeds posted GRN quantity',code='ENTITLEMENT_OVER_RECEIPT',status=409)
    ReceiptAcceptanceEvent.objects.create(receipt_line=line,inspection=obj,qty=obj.accepted_qty,kind='qa_accept',source_key=f'qa_accept:{obj.pk}',actor=user)


def record_return(user,line):
    if line.condition!='accepted':return
    origin=line.lot.origin_receipt_line
    if not origin:return
    Vendor.objects.select_for_update().get(pk=origin.receipt.gate.po.vendor_id)
    ReceiptAcceptanceEvent.objects.get_or_create(return_line=line,defaults={'receipt_line':origin,'qty':-line.qty,'kind':'supplier_return','source_key':f'supplier_return:{line.pk}','actor':user})


def remaining_hold(obj):
    used=QualityInspection.objects.filter(supersedes=obj,status='posted').aggregate(q=Sum('sampled_qty'))['q'] or Decimal('0')
    return max(obj.held_qty-used,Decimal('0'))


@transaction.atomic
def reconcile_origin(user,inspection,expected_version,*,source_kind,reason,authz,proof_file=None):
    from .stock import live_location
    live_location(inspection.lot.bin)
    lot=StockLot.objects.select_for_update().get(pk=inspection.lot_id)
    obj=QualityInspection.objects.select_for_update().get(pk=inspection.pk)
    check_version(obj,expected_version);require(authz,obj,'review_origin')
    if obj.source_kind!='unknown' or obj.status=='in_review' or not reason.strip():raise DomainError('Only unresolved legacy provenance may be reviewed, with findings',code='ORIGIN_NOT_EDITABLE',status=409)
    if obj.created_by_id==user.pk:raise Forbidden('Independent QA origin review required',code='SELF_APPROVAL')
    if proof_file is not None:
        from files.models import FileObject
        from core.services import audit
        f=FileObject.objects.select_for_update().filter(pk=proof_file,uploaded_by=user,entity_id=obj.entity_id,org_id=obj.org_id,status='complete',is_removed=False,owner_type='',owner_id=None).first()
        if not f:raise Forbidden('Use your own completed, unlinked evidence in this entity')
        f.owner_type=obj._meta.label_lower;f.owner_id=obj.pk;f.version+=1;f.save(update_fields=['owner_type','owner_id','version'])
        audit('raw_material_qc.origin_evidence_attached',obj,actor=user,reason=reason,data={'fileId':str(f.pk),'checksum':f.checksum_sha256})
    if not evidence(obj).exists():raise DomainError('Retain quality / original-receipt evidence before provenance review',code='ORIGIN_PROOF_REQUIRED')
    if source_kind not in ('grn','return','transfer'):raise DomainError('Select a valid material origin')
    pool=obj.sampled_qty
    if obj.supersedes_id:
        if obj.supersedes.source_kind=='unknown' or source_kind!=obj.supersedes.source_kind:raise DomainError('Review the parent disposition first and retain its material origin',code='PARENT_ORIGIN_UNRESOLVED')
        pool=remaining_hold(obj.supersedes)+(obj.sampled_qty if obj.status=='posted' else 0)
    elif source_kind=='grn':
        if not lot.receipt_line_id:raise DomainError('Only a direct posted GRN lot has original invoice entitlement')
        source=lot.inspections.filter(source_kind='grn',supersedes__isnull=True).exclude(pk=obj.pk)
        processed=source.filter(status='posted').aggregate(q=Sum('sampled_qty'))['q'] or Decimal('0')
        pending=source.filter(status__in=['draft','returned','in_review']).aggregate(q=Sum('source_pool_qty'))['q'] or Decimal('0')
        pool=posted_base(lot.receipt_line)-processed-pending
        if obj.sampled_qty>pool:raise DomainError('Inspection exceeds the unassigned original GRN quality pool',code='ORIGIN_POOL_EXCEEDED')
    if obj.sampled_qty>pool:raise DomainError('Inspection exceeds its verified source pool',code='ORIGIN_POOL_EXCEEDED')
    obj.source_kind=source_kind;obj.source_pool_qty=pool
    if obj.status=='posted':record_qa(user,obj)
    changed(obj,user,'origin_reviewed',reason);return obj
