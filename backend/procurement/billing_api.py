"""PR-10 scoped invoice register, accepted receipt choices, matching and finance decisions."""
from decimal import Decimal
from types import SimpleNamespace
from django.db import transaction
from django.http import Http404
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from core.models import LegalEntity
from core.services import check_version,audit,DomainError
from vendors.models import Vendor
from workflow import engine
from . import material_billing as svc
from .models import MaterialBill,MaterialBillReversal,InvoiceMatchPolicy,GoodsReceiptLine
from .purchase_return_api import page
from .billing_entitlements import accepted_base,posted_base


class LineIn(serializers.Serializer):
    receiptLineId=serializers.UUIDField(source='receipt_line_id')
    qty=serializers.DecimalField(max_digits=18,decimal_places=3,min_value=Decimal('.001'))
    rate=serializers.DecimalField(max_digits=18,decimal_places=4,min_value=Decimal('0'))
    freight=serializers.DecimalField(max_digits=18,decimal_places=2,min_value=Decimal('0'),default=Decimal('0'))
    cgst=serializers.DecimalField(max_digits=18,decimal_places=2,min_value=Decimal('0'),default=Decimal('0'))
    sgst=serializers.DecimalField(max_digits=18,decimal_places=2,min_value=Decimal('0'),default=Decimal('0'))
    igst=serializers.DecimalField(max_digits=18,decimal_places=2,min_value=Decimal('0'),default=Decimal('0'))


class BillIn(serializers.Serializer):
    invoiceFileId=serializers.UUIDField(source='invoice_file',required=False)
    invoiceFileVersion=serializers.IntegerField(source='invoice_file_version',min_value=1,required=False)
    vendorId=serializers.PrimaryKeyRelatedField(source='vendor',queryset=Vendor.objects.all())
    invoiceNo=serializers.CharField(source='invoice_no',max_length=100)
    invoiceDate=serializers.DateField(source='invoice_date')
    dueDate=serializers.DateField(source='due_date',required=False,allow_null=True)
    notes=serializers.CharField(required=False,allow_blank=True,max_length=5000)
    exceptionReason=serializers.CharField(source='exception_reason',required=False,allow_blank=True,max_length=1000)
    additionalCharges=serializers.DecimalField(source='additional_charges',max_digits=18,decimal_places=2,min_value=Decimal('0'),required=False)
    chargeReason=serializers.CharField(source='charge_reason',required=False,allow_blank=True,max_length=500)
    retentionOverride=serializers.DecimalField(source='retention_override',max_digits=18,decimal_places=2,min_value=Decimal('0'),required=False,allow_null=True)
    retentionReason=serializers.CharField(source='retention_reason',required=False,allow_blank=True,max_length=500)
    tdsAmount=serializers.DecimalField(source='tds_amount',max_digits=18,decimal_places=2,min_value=Decimal('0'),required=False)
    tdsReference=serializers.CharField(source='tds_reference',required=False,allow_blank=True,max_length=200)
    invoiceReviewed=serializers.BooleanField(source='invoice_reviewed',required=False)
    lines=LineIn(many=True,allow_empty=False,max_length=100)


class DecisionIn(serializers.Serializer):
    expectedVersion=serializers.IntegerField(min_value=1)
    action=serializers.ChoiceField(choices=['match','submit','approve','return','reject','cancel'])
    note=serializers.CharField(required=False,allow_blank=True,max_length=1000)


def reversal_row(obj,authz):
    return {'id':str(obj.pk),'documentNo':obj.document_no,'version':obj.version,'status':obj.status,'reason':obj.reason,
        'permittedTransitions':['approve','reject','return'] if obj.status=='in_review' and engine.eligible_task(obj,authz.user,authz)[0] else [],'approvals':engine.history(obj)}


def row(obj,authz,detail=True):
    acts=[];edit=obj.status in svc.EDITABLE and authz.can(obj.RESOURCE,'edit_draft',obj).allowed
    if edit:acts=['match','cancel']
    if obj.status in svc.EDITABLE and authz.can(obj.RESOURCE,'submit',obj).allowed:acts.append('submit')
    if obj.status=='in_review' and engine.eligible_task(obj,authz.user,authz)[0]:acts+=['approve','return','reject']
    d={'id':str(obj.pk),'documentNo':obj.document_no,'status':obj.status,'version':obj.version,'entityId':str(obj.entity_id),
        'projectId':str(obj.project_id),'siteId':str(obj.site_id) if obj.site_id else None,'vendorId':str(obj.vendor_id),'vendor':obj.vendor.legal_name,
        'project':obj.project.code if obj.project else '', 'invoiceNo':obj.invoice_no,'invoiceDate':obj.invoice_date,'dueDate':obj.due_date,
        'invoiceReviewed':obj.invoice_reviewed,'notes':obj.notes,'exceptionReason':obj.exception_reason,'chargeReason':obj.charge_reason,
        'retentionOverride':svc.q(obj.retention_override) if obj.retention_override is not None else None,'retentionReason':obj.retention_reason,
        'tdsReference':obj.tds_reference,'flags':obj.match_flags,'policy':obj.policy_snapshot,'permittedTransitions':acts,
        'permissions':{'edit':edit,'reverse':obj.status=='posted' and authz.can(obj.RESOURCE,'create_draft',obj).allowed and not obj.reversals.exclude(status__in=['rejected','cancelled']).exists()}}
    for field,name in [('subtotal','subtotal'),('freight','freight'),('cgst','cgst'),('sgst','sgst'),('igst','igst'),('additional_charges','additionalCharges'),('gross','gross'),('retention_amount','retentionAmount'),('tds_amount','tdsAmount'),('net_payable','netPayable')]:d[name]=svc.q(getattr(obj,field))
    if detail:
        d.update({'lines':[{'id':str(l.pk),'receiptLineId':str(l.receipt_line_id),'item':l.receipt_line.item.name,'uom':l.receipt_line.uom.code,
            **{k:svc.q(getattr(l,k)) for k in ['qty','rate','freight','cgst','sgst','igst','amount']},'match':l.match_snapshot} for l in obj.lines.select_related('receipt_line__item','receipt_line__uom')],
            'approvals':engine.history(obj),'ocr':obj.ocr_data,'postedAt':obj.posted_at,'reversals':[reversal_row(r,authz) for r in obj.reversals.order_by('created_at')],
            'matches':[{'id':str(m.pk),'at':m.at,'version':m.version,'data':m.data} for m in obj.matches.order_by('-at')[:20]],
            'apEvents':[{'id':str(e.pk),'kind':e.kind,'at':e.at,'entries':e.entries,'debitTotal':svc.q(e.debit_total),'creditTotal':svc.q(e.credit_total)} for e in obj.ap_events.order_by('at')]})
    return d


class BillViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    resource='material_bill'
    def qs(self):return MaterialBill.objects.select_related('vendor','project')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):return page(self.scope_filter(self.qs()),request,lambda o:row(o,self.authz,False))
    def retrieve(self,request,pk=None):return Response(row(self._get(pk),self.authz))
    @idempotent
    def create(self,request):
        s=BillIn(data=request.data);s.is_valid(raise_exception=True)
        obj=svc.create(request.user,authz=self.authz,**s.validated_data);return Response(row(obj,self.authz),status=201)
    def partial_update(self,request,pk=None):
        class Patch(BillIn):
            expectedVersion=serializers.IntegerField(min_value=1)
        s=Patch(data=request.data,partial=True);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        if 'expectedVersion' not in d:raise DomainError('expectedVersion is required')
        obj=self._get(pk)
        if 'invoice_file' in d or 'invoice_file_version' in d:raise DomainError('Use invoice attachments to add files to an existing draft')
        if 'vendor' in d and d.pop('vendor').pk!=obj.vendor_id:raise DomainError('Invoice vendor cannot be changed')
        obj=svc.update(request.user,obj,d.pop('expectedVersion'),authz=self.authz,**d);return Response(row(obj,self.authz))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=DecisionIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        obj=svc.transition(request.user,self._get(pk),d['action'],d['expectedVersion'],d.get('note',''),self.authz)
        return Response(row(obj,self.authz))
    @action(detail=True,methods=['post'])
    def extract(self,request,pk=None):
        from .invoice_ocr import propose
        class In(serializers.Serializer):expectedVersion=serializers.IntegerField(min_value=1)
        s=In(data=request.data);s.is_valid(raise_exception=True)
        with transaction.atomic():
            # Extraction follows the invoice/vendor lock order; no stock is changed.
            obj=self._get(pk);svc._lock(obj.vendor_id,[],obj)
            obj=MaterialBill.objects.select_for_update().get(pk=obj.pk)
            check_version(obj,s.validated_data['expectedVersion']);svc.require(self.authz,obj,'edit_draft')
            if obj.status not in svc.EDITABLE:raise DomainError('Invoice cannot be extracted during review or after posting',status=409)
            obj.ocr_data=propose(obj);obj.invoice_reviewed=False;svc.changed(obj,request.user,'invoice_extracted')
            return Response(row(obj,self.authz))
    @action(detail=True,methods=['post'])
    @idempotent
    def reverse(self,request,pk=None):
        class In(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            reason=serializers.CharField(max_length=1000)
        s=In(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        svc.reverse_create(request.user,self._get(pk),d['expectedVersion'],reason=d['reason'],authz=self.authz)
        return Response(row(self._get(pk),self.authz),status=201)
    @action(detail=True,methods=['post'],url_path='reversal-decision')
    def reversal_decision(self,request,pk=None):
        class In(DecisionIn):reversalId=serializers.UUIDField()
        s=In(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data;obj=self._get(pk)
        rev=obj.reversals.filter(pk=d['reversalId']).first()
        if not rev:raise Http404
        svc.reverse_decide(request.user,rev,d['action'],d['expectedVersion'],d.get('note',''),self.authz)
        return Response(row(self._get(pk),self.authz))
    @action(detail=False,methods=['post'],url_path='extract-upload')
    def extract_upload(self,request):
        from files.models import FileObject
        from .invoice_ocr import propose_files
        class In(serializers.Serializer):
            fileId=serializers.UUIDField()
            expectedVersion=serializers.IntegerField(min_value=1)
        s=In(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        f=FileObject.objects.filter(pk=d['fileId'],uploaded_by=request.user,org=request.user.org,status='complete',is_removed=False,owner_type='',owner_id=None).first()
        if not f:raise Http404
        anchor=SimpleNamespace(org_id=f.org_id,entity_id=f.entity_id,project_id=None,site_id=None,RESOURCE='material_bill')
        svc.require(self.authz,anchor,'create_draft');check_version(f,d['expectedVersion'])
        result=propose_files([f]);audit('material_bill.invoice_upload_extracted',f,actor=request.user,data={'checksum':f.checksum_sha256})
        return Response(result)
    @action(detail=False,methods=['get'])
    def sources(self,request):
        qs=GoodsReceiptLine.objects.filter(receipt__status='posted',schedule__isnull=False).select_related('receipt__gate__po__vendor','schedule__line','item','uom')
        qs=qs.filter(self.authz.scope_q('material_bill','view',entity_field='receipt__entity_id',project_field='receipt__project_id',site_field='receipt__site_id',owner_field='receipt__created_by_id'))
        for p,f in [('entity','receipt__entity_id'),('project','receipt__project_id'),('vendor','receipt__gate__po__vendor_id')]:
            if request.query_params.get(p):qs=qs.filter(**{f:request.query_params[p]})
        out=[]
        for r in qs.order_by('-receipt__created_at','pk')[:500]:
            po=r.receipt.gate.po;pol=r.schedule.line;factor=posted_base(r)/r.qty
            accepted=accepted_base(r)/factor
            claimed=sum(r.bill_lines.exclude(bill__status__in=svc.EXCLUDED).values_list('qty',flat=True),Decimal('0'))
            out.append({'id':str(r.pk),'entityId':str(r.receipt.entity_id),'projectId':str(r.receipt.project_id),'vendorId':str(po.vendor_id),'vendor':po.vendor.legal_name,
                'poId':str(po.pk),'poNo':po.document_no,'grnNo':r.receipt.document_no,'receiptId':str(r.receipt_id),'item':r.item.name,'uom':r.uom.code,'batch':r.batch,'heat':r.heat,
                'acceptedQty':svc.q(accepted),'claimedQty':svc.q(claimed),'availableQty':svc.q(max(accepted-claimed,Decimal('0'))),'rate':svc.q(pol.rate),
                'taxPct':svc.q(pol.tax_pct),'interstate':bool(po.igst),'freightPerQty':svc.q(pol.freight/pol.released_qty if pol.released_qty else 0)})
        return Response({'items':out,'truncated':qs.count()>500})
    @action(detail=False,methods=['get','post'])
    def policy(self,request):
        class In(serializers.Serializer):
            entityId=serializers.UUIDField()
            expectedVersion=serializers.IntegerField(min_value=0)
            rateTolerancePct=serializers.DecimalField(source='rate_tolerance_pct',max_digits=5,decimal_places=2,min_value=Decimal('0'),max_value=Decimal('100'))
            taxToleranceAmount=serializers.DecimalField(source='tax_tolerance_amount',max_digits=18,decimal_places=2,min_value=Decimal('0'))
            freightToleranceAmount=serializers.DecimalField(source='freight_tolerance_amount',max_digits=18,decimal_places=2,min_value=Decimal('0'))
            additionalChargeLimit=serializers.DecimalField(source='additional_charge_limit',max_digits=18,decimal_places=2,min_value=Decimal('0'))
            reason=serializers.CharField(max_length=1000)
        raw=request.data.get('entityId') if request.method=='POST' else request.query_params.get('entity')
        entity=LegalEntity.objects.filter(pk=raw,org=request.user.org).first()
        if not entity:raise Http404
        anchor=SimpleNamespace(org_id=entity.org_id,entity_id=entity.pk,project_id=None,site_id=None,RESOURCE='material_bill')
        svc.require(self.authz,anchor,'configure' if request.method=='POST' else 'view')
        if request.method=='POST':
            s=In(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
            with transaction.atomic():
                LegalEntity.objects.select_for_update().get(pk=entity.pk)
                obj=InvoiceMatchPolicy.objects.select_for_update().filter(entity=entity).first()
                if d.pop('expectedVersion')!=(obj.version if obj else 0):raise DomainError('Policy changed; reload before saving',code='STALE_VERSION',status=409)
                reason=d.pop('reason');d.pop('entityId');obj=obj or InvoiceMatchPolicy(entity=entity,version=0)
                for k,v in d.items():setattr(obj,k,v)
                obj.version+=1;obj.save();audit('material_bill.match_policy_changed',actor=request.user,object_type='procurement.invoicematchpolicy',object_id=entity.pk,org_id=entity.org_id,reason=reason,data=svc.policy(entity))
        return Response({**svc.policy(entity),'canConfigure':self.authz.can('material_bill','configure',anchor).allowed})
