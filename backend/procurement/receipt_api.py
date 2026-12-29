from decimal import Decimal
from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from core.models import Project
from core.services import check_version
from masters.models import Bin, Item
from workflow import engine
from .models import GateEntry, GoodsReceipt, PurchaseOrder, PurchaseOrderSchedule, ReceiptPolicy
from . import receipts as svc


def q(v): return f'{Decimal(v).normalize():f}'


class GateIn(serializers.Serializer):
    poId = serializers.PrimaryKeyRelatedField(queryset=PurchaseOrder.objects.all(), source='po')
    vehicle = serializers.CharField(max_length=40)
    challanNo = serializers.CharField(max_length=80, source='challan_no')
    challanDate = serializers.DateField(source='challan_date')


class ReceiptLineIn(serializers.Serializer):
    scheduleId = serializers.PrimaryKeyRelatedField(queryset=PurchaseOrderSchedule.objects.select_related('line__uom'), source='schedule', allow_null=True)
    itemId = serializers.PrimaryKeyRelatedField(queryset=Item.objects.all(), source='item')
    binId = serializers.PrimaryKeyRelatedField(queryset=Bin.objects.select_related('warehouse'), source='bin')
    qty = serializers.DecimalField(max_digits=18, decimal_places=3, min_value=Decimal('.001'))
    batch = serializers.CharField(max_length=100)
    heat = serializers.CharField(max_length=100, required=False, allow_blank=True)


class ReceiptIn(serializers.Serializer):
    gateId = serializers.PrimaryKeyRelatedField(queryset=GateEntry.objects.all(), source='gate')
    lines = ReceiptLineIn(many=True, allow_empty=False)
    partialReason = serializers.CharField(source='partial_reason', required=False, allow_blank=True, max_length=500)
    exceptionReason = serializers.CharField(source='exception_reason', required=False, allow_blank=True, max_length=500)


class TransitionIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=['submit','approve','return','reject','cancel'])
    expectedVersion = serializers.IntegerField(min_value=1)
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000)


def gate_row(g, authz):
    photos = svc.evidence(g)
    return {'id':str(g.pk), 'documentNo':g.document_no, 'status':g.status, 'version':g.version,
            'entityId':str(g.entity_id), 'projectId':str(g.project_id), 'poId':str(g.po_id), 'poNo':g.po.document_no,
            'vendor':g.po.vendor.legal_name, 'vehicle':g.vehicle, 'challanNo':g.challan_no, 'challanDate':g.challan_date.isoformat(),
            'photos':[{'id':str(f.pk),'filename':f.filename} for f in photos],
            'receiptId':str(g.receipt.pk) if hasattr(g,'receipt') else None,
            'permissions':{'edit':authz.can(g.RESOURCE,'edit_draft',g).allowed and g.status=='draft'}, 'permittedTransitions':[]}


def receipt_row(r, authz):
    acts = []
    if r.status in ('draft','returned') and authz.can(r.RESOURCE,'submit',r).allowed: acts += ['submit','cancel']
    if r.status=='in_review' and engine.eligible_task(r,authz.user,authz)[0]: acts += ['approve','return','reject']
    return {'id':str(r.pk), 'documentNo':r.document_no, 'status':r.status, 'version':r.version,
            'gate':gate_row(r.gate,authz), 'partialReason':r.partial_reason, 'exceptionReason':r.exception_reason,
            'flags':svc.flags(r) if r.status!='posted' else r.flags, 'tolerancePct':q(r.tolerance_pct),
            'permissions':{'edit':r.status in ('draft','returned') and authz.can(r.RESOURCE,'edit_draft',r).allowed},
            'permittedTransitions':acts, 'approvals':engine.history(r),
            'lines':[{'id':str(l.pk),'item':l.item.name,'uom':l.uom.code,'qty':q(l.qty),'batch':l.batch,'heat':l.heat,
                      'bin':l.bin.code, 'spec':l.spec_snapshot,'scheduleDate':l.schedule.due_date.isoformat() if l.schedule_id else None,
                      'lotId':str(l.lot.pk) if hasattr(l,'lot') else None} for l in r.lines.select_related('item','uom','bin','schedule')]}


class GateViewSet(ScopedViewSetMixin, viewsets.GenericViewSet):
    resource = 'gate_entry'
    def _get(self,pk):return self.get_object_or_404(GateEntry.objects.select_related('po__vendor'),pk)
    def list(self,request):
        return Response({'items':[gate_row(g,self.authz) for g in self.scope_filter(GateEntry.objects.select_related('po__vendor')).order_by('-created_at')[:200]],'nextCursor':None})
    def retrieve(self,request,pk=None):return Response(gate_row(self._get(pk),self.authz))
    @idempotent
    def create(self,request):
        s=GateIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data;p=d['po']
        if not self.authz.check(self.resource,'create_draft',entity_id=p.entity_id,project_id=p.project_id,site_id=p.site_id).allowed:raise Http404
        return Response(gate_row(svc.gate_create(request.user,**d),self.authz),status=201)
    @action(detail=True,methods=['get'],url_path='ocr-proposals')
    def ocr_proposals(self,request,pk=None):
        from .challan_ocr import propose
        return Response(propose(self._get(pk)))
    @action(detail=False,methods=['get'])
    def sources(self,request):
        qs=PurchaseOrder.objects.filter(status='released').filter(self.authz.scope_q(self.resource,'create_draft'))
        return Response({'items':[{'id':str(p.pk),'documentNo':p.document_no,'vendor':p.vendor.legal_name} for p in qs]})


class ReceiptViewSet(ScopedViewSetMixin, viewsets.GenericViewSet):
    resource='goods_receipt'
    def _get(self,pk):return self.get_object_or_404(GoodsReceipt.objects.select_related('gate__po__vendor'),pk)
    def list(self,request):
        return Response({'items':[receipt_row(r,self.authz) for r in self.scope_filter(GoodsReceipt.objects.select_related('gate__po__vendor')).order_by('-created_at')[:200]],'nextCursor':None})
    def retrieve(self,request,pk=None):return Response(receipt_row(self._get(pk),self.authz))
    @idempotent
    def create(self,request):
        s=ReceiptIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data;g=d['gate']
        if not self.authz.check(self.resource,'create_draft',entity_id=g.entity_id,project_id=g.project_id,site_id=g.site_id).allowed:raise Http404
        return Response(receipt_row(svc.create(request.user,**d),self.authz),status=201)
    def partial_update(self,request,pk=None):
        from django.db import transaction
        with transaction.atomic():
            r=self._get(pk)
            # PO lock serialises receipt edits and posting.
            PurchaseOrder.objects.select_for_update().get(pk=r.gate.po_id)
            r=GoodsReceipt.objects.select_for_update().get(pk=r.pk)
            svc.require(self.authz,r,'edit_draft');check_version(r,request.data.get('expectedVersion'))
            if r.status not in ('draft','returned'):raise svc.DomainError('Receipt is not editable',status=409)
            for key,field in [('partialReason','partial_reason'),('exceptionReason','exception_reason')]:
                if key in request.data:
                    val=str(request.data[key]).strip()
                    if len(val)>500:raise svc.DomainError('Reason must be at most 500 characters')
                    setattr(r,field,val)
            svc.changed(r,request.user,'update')
        return Response(receipt_row(r,self.authz))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        r=self._get(pk);s=TransitionIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        r=svc.transition(request.user,r,d['action'],d['expectedVersion'],d.get('note',''),self.authz)
        return Response(receipt_row(r,self.authz))
    @action(detail=False,methods=['get'])
    def sources(self,request):
        gs=GateEntry.objects.filter(status='draft',receipt__isnull=True).filter(self.authz.scope_q(self.resource,'create_draft'))
        return Response({'gates':[gate_row(g,self.authz) for g in gs],
            'items':[{'id':str(i.pk),'name':i.name} for i in Item.objects.filter(org=request.user.org,is_active=True)]})
    @action(detail=True,methods=['get'],url_path='arrival-sources')
    def arrival_sources(self,request,pk=None):
        # pk here is a gate ID, still scoped with the receiving resource.
        g=self.get_object_or_404(GateEntry.objects.all(),pk)
        schedules=PurchaseOrderSchedule.objects.filter(line__po=g.po).select_related('line__item')
        bins=Bin.objects.filter(warehouse__project_id=g.project_id,warehouse__entity_id=g.entity_id,warehouse__status='active',is_active=True)
        if g.site_id:
            from django.db.models import Q
            bins=bins.filter(Q(warehouse__site_id=g.site_id)|Q(warehouse__site__isnull=True))
        return Response({'schedules':[{'id':str(s.pk),'itemId':str(s.line.item_id),'item':s.line.item.name,'date':s.due_date,'qty':q(s.qty),'spec':s.line.spec} for s in schedules],
                         'bins':[{'id':str(b.pk),'name':f'{b.warehouse.code} / {b.code}'} for b in bins]})


class ReceiptPolicyViewSet(ScopedViewSetMixin, viewsets.GenericViewSet):
    resource='receipt_policy'
    @action(detail=False,methods=['get','post'])
    def policy(self,request):
        from core.models import LegalEntity
        from django.db import transaction
        entity=LegalEntity.objects.filter(pk=request.query_params.get('entity'),org=request.user.org).first()
        if not entity or not self.authz.check(self.resource,'administer',entity_id=entity.pk).allowed:raise Http404
        with transaction.atomic():
            LegalEntity.objects.select_for_update().get(pk=entity.pk)
            obj,_=ReceiptPolicy.objects.get_or_create(entity=entity)
            if request.method=='POST':
                class PolicyIn(serializers.Serializer):
                    expectedVersion=serializers.IntegerField(min_value=1)
                    tolerancePct=serializers.DecimalField(max_digits=5,decimal_places=2,min_value=Decimal('0'),max_value=Decimal('100'))
                s=PolicyIn(data=request.data);s.is_valid(raise_exception=True)
                check_version(obj,s.validated_data['expectedVersion'])
                obj.tolerance_pct=s.validated_data['tolerancePct'];obj.version+=1;obj.save()
                svc.audit('receipt_policy.update',obj,actor=request.user,data={'tolerancePct':q(obj.tolerance_pct)})
                svc.emit('receipt_policy.changed',f'policy:{obj.pk}:{obj.version}',{'entityId':str(obj.pk)})
        return Response({'tolerancePct':q(obj.tolerance_pct),'version':obj.version})
