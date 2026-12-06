"""PR-09 shared shipment visibility with endpoint-specific command authority."""
from decimal import Decimal
from django.db.models import Q, Sum
from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from masters.models import Bin
from workflow import engine
from . import transfers as svc
from .models import MaterialTransfer, MaterialTransferLine, TransferReceipt, TransferDiscrepancy, StockLot
from .receipt_api import q
from .purchase_return_api import page, transitions
from .stock import available


class Decision(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['submit','approve','return','reject','cancel','close'])
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000)


class SourceLine(serializers.Serializer):
    lotId = serializers.PrimaryKeyRelatedField(source='lot', queryset=StockLot.objects.all())
    qty = serializers.DecimalField(max_digits=18, decimal_places=3, min_value=Decimal('.001'))


class TransferIn(serializers.Serializer):
    destinationBinId = serializers.PrimaryKeyRelatedField(source='destination_bin', queryset=Bin.objects.all())
    reason = serializers.CharField(max_length=500)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=5000)
    lines = SourceLine(many=True, allow_empty=False)


class ReceiptLineIn(serializers.Serializer):
    transferLineId = serializers.PrimaryKeyRelatedField(source='transfer_line', queryset=MaterialTransferLine.objects.all())
    qty = serializers.DecimalField(max_digits=18, decimal_places=3, min_value=Decimal('.001'))
    condition = serializers.ChoiceField(choices=['accepted','quarantine','rejected'])


def envelope(obj):
    return {'id':str(obj.pk),'documentNo':obj.document_no,'version':obj.version,'status':obj.status,
            'entityId':str(obj.entity_id),'projectId':str(obj.project_id),'siteId':str(obj.site_id) if obj.site_id else None,
            'createdAt':obj.created_at.isoformat(),'createdBy':obj.created_by.get_full_name() or obj.created_by.username}


def receipt_row(obj, authz):
    acts = transitions(obj, authz, svc.PENDING[:2])
    if obj.status in ('draft','returned') and authz.can(obj.RESOURCE,'submit',obj).allowed: acts.append('cancel')
    return {**envelope(obj),'transferId':str(obj.transfer_id),'transferNo':obj.transfer.document_no,
        'originProjectId':str(obj.origin_project_id),'receiptRef':obj.receipt_ref,'note':obj.note,
        'permissions':{'edit':obj.status in ('draft','returned') and authz.can(obj.RESOURCE,'edit_draft',obj).allowed},
        'permittedTransitions':acts,'approvals':engine.history(obj),
        'lines':[{'id':str(l.pk),'transferLineId':str(l.transfer_line_id),'item':l.transfer_line.lot.item.name,
                  'batch':l.transfer_line.lot.batch,'heat':l.transfer_line.lot.heat,'uom':l.transfer_line.lot.uom.code,
                  'qty':q(l.qty),'condition':l.condition,'destinationLotId':str(l.destination_lot_id) if l.destination_lot_id else None} for l in obj.lines.select_related('transfer_line__lot__item','transfer_line__lot__uom')]}


def discrepancy_row(obj, authz):
    acts = transitions(obj, authz, ('draft','returned'))
    if obj.status in svc.PENDING and authz.can(obj.RESOURCE,'submit',obj).allowed: acts.append('cancel')
    line=obj.transfer_line
    task=engine.active_instance(obj)
    pending=task.tasks.filter(status='pending').first() if task else None
    return {**envelope(obj),'transferId':str(line.transfer_id),'transferNo':line.transfer.document_no,
        'destinationProjectId':str(obj.destination_project_id),'destinationSiteId':str(obj.destination_site_id) if obj.destination_site_id else None,
        'qty':q(obj.qty),'item':line.lot.item.name,'uom':line.lot.uom.code,'resolution':obj.resolution,'reason':obj.reason,
        'reviewStage':pending.stage_name if pending else None,'permittedTransitions':acts,'approvals':engine.history(obj),
        'permissions':{'edit':obj.status in ('draft','returned') and authz.can(obj.RESOURCE,'edit_draft',obj).allowed}}


def transfer_row(obj,authz,detail=True):
    acts=transitions(obj,authz,('draft','returned'))
    if obj.status in svc.RESERVING and authz.can(obj.RESOURCE,'submit',obj).allowed: acts.append('cancel')
    if obj.status=='approved' and authz.can(obj.RESOURCE,'dispatch',obj).allowed: acts.append('dispatch')
    if obj.status in svc.MOVING:
        if authz.can(obj.RESOURCE,'receive',obj).allowed and obj.dispatched_by_id != authz.user.pk: acts.extend(['receive','investigate'])
        if authz.can(obj.RESOURCE,'close',obj).allowed: acts.append('close')
    lines=list(obj.lines.select_related('lot__item','lot__uom','lot__bin__warehouse'))
    data={**envelope(obj),'entityName':obj.entity.name,'originProject':obj.project.code,'destinationProject':obj.destination_project.code,
        'destinationProjectId':str(obj.destination_project_id),'destinationSiteId':str(obj.destination_site_id) if obj.destination_site_id else None,
        'destinationBin':f'{obj.destination_bin.warehouse.code} / {obj.destination_bin.code}',
        'reason':obj.reason,'notes':obj.notes,'vehicle':obj.vehicle,'shipmentRef':obj.shipment_ref,
        'dispatchedAt':obj.dispatched_at.isoformat() if obj.dispatched_at else None,
        'lineCount':len(lines),'openTransitLines':sum(svc.transit_qty(l)>0 for l in lines),
        'permittedTransitions':acts,'permissions':{'edit':obj.status in ('draft','returned','approved') and authz.can(obj.RESOURCE,'edit_draft',obj).allowed}}
    if detail:
        data.update(approvals=engine.history(obj),
            lines=[{'id':str(l.pk),'lotId':str(l.lot_id),'lotNo':l.lot.document_no,'item':l.lot.item.name,'uom':l.lot.uom.code,
                'batch':l.lot.batch,'heat':l.lot.heat,'originBin':f'{l.lot.bin.warehouse.code} / {l.lot.bin.code}',
                'qty':q(l.qty),'inTransit':q(svc.transit_qty(l)),'freeTransit':q(svc.free_transit(l)),
                'receivedQty':q(-(l.transit_events.filter(kind='received').aggregate(n=Sum('qty'))['n'] or 0)),
                'lossQty':q(-(l.transit_events.filter(kind='loss').aggregate(n=Sum('qty'))['n'] or 0)),
                'returnedQty':q(-(l.transit_events.filter(kind='returned').aggregate(n=Sum('qty'))['n'] or 0)),
                'unitCost':q(l.dispatch_unit_cost) if l.dispatch_unit_cost is not None else None} for l in lines],
            receipts=[receipt_row(r,authz) for r in obj.receipts.all()],
            discrepancies=[discrepancy_row(d,authz) for d in TransferDiscrepancy.objects.filter(transfer_line__transfer=obj)],
            ledger=[{'id':str(e.pk),'at':e.at.isoformat(),'kind':e.kind,'qty':q(e.qty),'uom':l.lot.uom.code,'item':l.lot.item.name,'source':e.source_key} for l in lines for e in l.transit_events.all()])
    return data


class TwoPartyScope(ScopedViewSetMixin):
    def scope_filter(self, qs, action='view'):
        qs=qs.filter(self.authz.scope_q(self.resource,action))
        p=self.request.query_params
        if p.get('entity'): qs=qs.filter(entity_id=p['entity'])
        if p.get('project'):
            other='origin_project_id' if self.resource=='transfer_receipt' else 'destination_project_id'
            qs=qs.filter(Q(project_id=p['project'])|Q(**{other:p['project']}))
        if p.get('status'): qs=qs.filter(status=p['status'])
        return qs


class TransferViewSet(TwoPartyScope,viewsets.GenericViewSet):
    resource='material_transfer'
    def _get(self,pk):
        return self.get_object_or_404(MaterialTransfer.objects.select_related('project','destination_project','destination_bin__warehouse','created_by'),pk)
    def list(self,request):
        return page(self.scope_filter(MaterialTransfer.objects.all()),request,lambda o:transfer_row(o,self.authz,False))
    def retrieve(self,request,pk=None): return Response(transfer_row(self._get(pk),self.authz))
    @idempotent
    def create(self,request):
        s=TransferIn(data=request.data);s.is_valid(raise_exception=True)
        d=s.validated_data
        for l in d['lines']:
            if not self.authz.can(self.resource,'create_draft',l['lot']).allowed: raise Http404
        if not Bin.objects.filter(pk=d['destination_bin'].pk,warehouse__entity_id=d['lines'][0]['lot'].entity_id).exists(): raise Http404
        obj=svc.create(request.user,**d,authz=self.authz)
        return Response(transfer_row(obj,self.authz),status=201)
    def partial_update(self,request,pk=None):
        class Patch(serializers.Serializer):
            class Qty(serializers.Serializer):
                lineId=serializers.UUIDField(source='line_id')
                qty=serializers.DecimalField(max_digits=18,decimal_places=3,min_value=Decimal('.001'))
            expectedVersion=serializers.IntegerField(min_value=1)
            reason=serializers.CharField(max_length=500)
            notes=serializers.CharField(required=False,allow_blank=True,max_length=5000)
            quantities=Qty(many=True,allow_empty=False)
        s=Patch(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        return Response(transfer_row(svc.update(request.user,self._get(pk),d.pop('expectedVersion'),authz=self.authz,**d),self.authz))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        return Response(transfer_row(svc.transition(request.user,self._get(pk),d['action'],d['expectedVersion'],d.get('note',''),self.authz),self.authz))
    @action(detail=True,methods=['post'],url_path='dispatch')
    @idempotent
    def confirm_dispatch(self,request,pk=None):
        class In(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            vehicle=serializers.CharField(max_length=40)
            shipmentRef=serializers.CharField(source='shipment_ref',max_length=100)
            note=serializers.CharField(max_length=1000)
        s=In(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        return Response(transfer_row(svc.dispatch(request.user,self._get(pk),d.pop('expectedVersion'),authz=self.authz,**d),self.authz))
    @action(detail=True,methods=['post'],url_path='receipts')
    @idempotent
    def receive(self,request,pk=None):
        class In(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            receiptRef=serializers.CharField(source='receipt_ref',max_length=100)
            note=serializers.CharField(max_length=1000)
            lines=ReceiptLineIn(many=True,allow_empty=False)
        s=In(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        return Response(receipt_row(svc.receive(request.user,self._get(pk),d.pop('expectedVersion'),authz=self.authz,**d),self.authz),status=201)
    @action(detail=True,methods=['post'],url_path='discrepancies')
    @idempotent
    def investigate(self,request,pk=None):
        class In(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            transferLineId=serializers.PrimaryKeyRelatedField(source='transfer_line',queryset=MaterialTransferLine.objects.all())
            qty=serializers.DecimalField(max_digits=18,decimal_places=3,min_value=Decimal('.001'))
            resolution=serializers.ChoiceField(choices=['loss','returned_to_origin'])
            reason=serializers.CharField(max_length=1000)
        s=In(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        return Response(discrepancy_row(svc.discrepancy_create(request.user,self._get(pk),d.pop('expectedVersion'),authz=self.authz,**d),self.authz),status=201)
    @action(detail=False,methods=['get'])
    def sources(self,request):
        lots=StockLot.objects.filter(self.authz.scope_q(self.resource,'create_draft')).filter(bin__is_active=True,bin__warehouse__status='active').select_related('item','uom','project','bin__warehouse')
        if request.query_params.get('project'): lots=lots.filter(project_id=request.query_params['project'])
        if request.query_params.get('entity'): lots=lots.filter(entity_id=request.query_params['entity'])
        rows=[]
        for l in lots:
            qty=available(l)
            if qty>0: rows.append({'lotId':str(l.pk),'lotNo':l.document_no,'item':l.item.name,'available':q(qty),'uom':l.uom.code,'batch':l.batch,'heat':l.heat,'bin':f'{l.bin.warehouse.code} / {l.bin.code}','projectId':str(l.project_id),'siteId':str(l.site_id) if l.site_id else None})
        # Shared destination directory contains addresses only, never another project's inventory.
        entity_ids={g.entity_id for g in self.authz.grantables if ('material_transfer','create_draft') in {(r,a) for role,r,a in self.authz.grants if role==g.role}}
        bins=Bin.objects.filter(warehouse__entity_id__in=entity_ids,is_active=True,warehouse__status='active',warehouse__project__isnull=False).exclude(warehouse__project__status='closed').select_related('warehouse__project')
        return Response({'items':rows,'destinations':[{'id':str(b.pk),'label':f'{b.warehouse.project.code} · {b.warehouse.code} / {b.code}','entityId':str(b.warehouse.entity_id)} for b in bins]})


class TransferChildViewSet(TwoPartyScope,viewsets.GenericViewSet):
    model=None
    output=None
    service=None
    def _get(self,pk): return self.get_object_or_404(self.model.objects.all(),pk)
    def list(self,request): return page(self.scope_filter(self.model.objects.all()),request,lambda o:self.output(o,self.authz))
    def retrieve(self,request,pk=None): return Response(self.output(self._get(pk),self.authz))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        return Response(self.output(self.service(request.user,self._get(pk),d['action'],d['expectedVersion'],d.get('note',''),self.authz),self.authz))


class TransferReceiptViewSet(TransferChildViewSet):
    resource='transfer_receipt'
    model=TransferReceipt
    output=staticmethod(receipt_row)
    service=staticmethod(svc.receipt_transition)
    def partial_update(self,request,pk=None):
        class Patch(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            note=serializers.CharField(max_length=1000)
            lines=ReceiptLineIn(many=True,allow_empty=False)
        s=Patch(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        return Response(receipt_row(svc.receipt_update(request.user,self._get(pk),d.pop('expectedVersion'),authz=self.authz,**d),self.authz))


class TransferDiscrepancyViewSet(TransferChildViewSet):
    resource='transfer_discrepancy'
    model=TransferDiscrepancy
    output=staticmethod(discrepancy_row)
    service=staticmethod(svc.discrepancy_transition)
    def partial_update(self,request,pk=None):
        class Patch(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            qty=serializers.DecimalField(max_digits=18,decimal_places=3,min_value=Decimal('.001'))
            reason=serializers.CharField(max_length=1000)
            resolution=serializers.ChoiceField(choices=['loss','returned_to_origin'])
        s=Patch(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        return Response(discrepancy_row(svc.discrepancy_update(request.user,self._get(pk),d.pop('expectedVersion'),authz=self.authz,**d),self.authz))
