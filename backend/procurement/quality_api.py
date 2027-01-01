from decimal import Decimal
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from workflow import engine
from .models import QualityInspection
from .receipts import balance
from .receipt_api import TransitionIn,q
from . import raw_quality as svc


class InspectionIn(serializers.Serializer):
    expectedVersion=serializers.IntegerField(min_value=1)
    sampledQty=serializers.DecimalField(source='sampled_qty',max_digits=18,decimal_places=3,min_value=Decimal('.001'),required=False)
    acceptedQty=serializers.DecimalField(source='accepted_qty',max_digits=18,decimal_places=3,min_value=Decimal('0'),required=False)
    rejectedQty=serializers.DecimalField(source='rejected_qty',max_digits=18,decimal_places=3,min_value=Decimal('0'),required=False)
    heldQty=serializers.DecimalField(source='held_qty',max_digits=18,decimal_places=3,min_value=Decimal('0'),required=False)
    decision=serializers.ChoiceField(choices=['accept','reject','hold'],required=False)  # one tap: whole lot accepted / rejected / held
    results=serializers.CharField(max_length=10000,required=False,allow_blank=True)
    certificateNo=serializers.CharField(source='certificate_no',max_length=100,required=False,allow_blank=True)
    labReference=serializers.CharField(source='lab_reference',max_length=100,required=False,allow_blank=True)
    heat=serializers.CharField(max_length=100,required=False,allow_blank=True)
    receivedSpec=serializers.CharField(source='received_spec',max_length=300,required=False,allow_blank=True)
    receivedGrade=serializers.CharField(source='received_grade',max_length=100,required=False,allow_blank=True)
    castNo=serializers.CharField(source='cast_no',max_length=100,required=False,allow_blank=True)
    plateNo=serializers.CharField(source='plate_no',max_length=100,required=False,allow_blank=True)
    mtcStatus=serializers.ChoiceField(source='mtc_status',choices=['','received','not_received'],required=False)
    specMatches=serializers.BooleanField(source='spec_matches',required=False,allow_null=True)
    batch=serializers.CharField(max_length=100,required=False,allow_blank=True)


def _ordered(root):
    """PO side of the QC comparison: what was ordered vs what the GRN counted."""
    if not root or not root.schedule_id:return None
    pl=root.schedule.line;po=pl.po
    return {'poId':str(po.pk),'poNo':po.document_no,'vendor':po.vendor.legal_name,'item':pl.item.name,'itemCode':pl.item.code,'spec':pl.spec,
            'orderedQty':q(pl.released_qty or pl.qty),'uom':pl.uom.code,'receivedQty':q(root.qty),'receivedUom':root.uom.code,
            'grnNo':root.receipt.document_no,'testCertificate':po.test_certificate,'labTestRequired':po.lab_test_required}


def row(obj,authz):
    lot=obj.lot;acts=[];root=lot.origin_receipt_line
    if obj.status in ('draft','returned') and authz.can(obj.RESOURCE,'submit',obj).allowed:acts=['submit']
    if obj.status=='in_review' and engine.eligible_task(obj,authz.user,authz)[0]:acts=['approve','return','reject']
    if obj.status=='posted' and svc.hold_available(obj)>0 and authz.can(obj.RESOURCE,'create_draft',obj).allowed:acts=['review_hold']
    return {'id':str(obj.pk),'documentNo':obj.document_no,'status':obj.status,'version':obj.version,'entityId':str(obj.entity_id),
        'projectId':str(obj.project_id),'lotId':str(lot.pk),'lotNo':lot.document_no,'item':lot.item.name,'uom':lot.uom.code,
        'batch':lot.batch,'heat':lot.heat,'category':lot.item.category.code if getattr(lot.item,'category_id',None) else '','sourceKind':obj.source_kind,'sourcePoolQty':q(obj.source_pool_qty),'specVersion': f'PO revision {root.schedule.line.po.revision}' if root and root.schedule_id else ('Client free-issue voucher' if obj.source_kind=='free_issue' else 'Opening / return specification'),'specSnapshot':obj.spec_snapshot,'sampledQty':q(obj.sampled_qty),'decision':(None if not obj.sampled_qty or (obj.status in ('draft','returned') and not obj.mtc_status and obj.held_qty==obj.sampled_qty) else 'accept' if obj.accepted_qty==obj.sampled_qty else 'reject' if obj.rejected_qty==obj.sampled_qty else 'hold' if obj.held_qty==obj.sampled_qty else 'split'),
        'acceptedQty':q(obj.accepted_qty),'rejectedQty':q(obj.rejected_qty),'heldQty':q(obj.held_qty),'results':obj.results,
        'certificateNo':obj.certificate_no,'labReference':obj.lab_reference,'labTestRequired':bool(root and root.receipt.gate.po.lab_test_required),'sourceReceiptId':str(root.receipt_id) if root and authz.can('goods_receipt','view',root.receipt).allowed else None,
        'receivedSpec':obj.received_spec,'receivedGrade':obj.received_grade,'castNo':obj.cast_no,'plateNo':obj.plate_no,'mtcStatus':obj.mtc_status,'specMatches':obj.spec_matches,
        'ordered':_ordered(root),
        'tpi':[{'id':str(t.pk),'documentNo':t.document_no,'status':t.status,'result':t.result,'agency':t.agency_name,'reportNo':t.report_no} for t in obj.tpi_requests.all()],
        'balances':{c:q(balance(lot,c)) for c in ['quarantine','accepted','rejected','hold']},
        'permissions':{'reviewOrigin':obj.source_kind=='unknown' and obj.status!='in_review' and obj.created_by_id!=authz.user.pk and authz.can(obj.RESOURCE,'review_origin',obj).allowed,'edit':obj.status in ('draft','returned') and authz.can(obj.RESOURCE,'edit_draft',obj).allowed},
        'permittedTransitions':acts,'approvals':engine.history(obj)}


class QualityViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    resource='raw_material_qc'
    def qs(self):return QualityInspection.objects.select_related('lot__item__category','lot__uom','lot__receipt_line')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):return Response({'items':[row(o,self.authz) for o in self.scope_filter(self.qs()).order_by('-created_at')[:200]],'nextCursor':None})
    def retrieve(self,request,pk=None):return Response(row(self._get(pk),self.authz))
    def partial_update(self,request,pk=None):
        s=InspectionIn(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        obj=svc.update(request.user,self._get(pk),d.pop('expectedVersion'),authz=self.authz,**d)
        return Response(row(obj,self.authz))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=TransitionIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        obj=svc.transition(request.user,self._get(pk),d['action'],d['expectedVersion'],d.get('note',''),self.authz)
        return Response(row(obj,self.authz))
    @action(detail=True,methods=['post'],url_path='review-hold')
    @idempotent
    def review_hold(self,request,pk=None):
        obj=svc.review_hold(request.user,self._get(pk),request.data.get('expectedVersion'),self.authz)
        return Response(row(obj,self.authz),status=201)

    @action(detail=True,methods=['post'],url_path='review-origin')
    def review_origin(self,request,pk=None):
        class In(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            sourceKind=serializers.ChoiceField(source='source_kind',choices=['grn','return','transfer'])
            reason=serializers.CharField(max_length=1000)
            proofFileId=serializers.UUIDField(source='proof_file',required=False,allow_null=True)
        from .billing_entitlements import reconcile_origin
        s=In(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        obj=reconcile_origin(request.user,self._get(pk),d.pop('expectedVersion'),authz=self.authz,**d)
        return Response(row(obj,self.authz))
