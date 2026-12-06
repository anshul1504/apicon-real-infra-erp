from decimal import Decimal
from django.http import Http404
from django.db.models import Sum
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from masters.models import Bin,Item
from .models import StockLot,StockAdjustment,StockEvent
from .receipts import balance
from .receipt_api import q,TransitionIn
from . import stock as svc
from workflow import engine


def lot_row(l):
    from .purchase_returns import held_for_return
    return {'id':str(l.pk),'documentNo':l.document_no,'version':l.version,'projectId':str(l.project_id),'itemId':str(l.item_id),
        'item':l.item.name,'uom':l.uom.code,'binId':str(l.bin_id),'bin':f'{l.bin.warehouse.code} / {l.bin.code}',
        'batch':l.batch,'heat':l.heat,'status':l.status,'balances':{c:q(balance(l,c)) for c in ['quarantine','accepted','rejected','hold']},
        'supplierReturnReserved':{c:q(held_for_return(l,c)) for c in ['accepted','rejected']},'reserved':q(svc.reserved(l)),'available':q(svc.available(l))}


class LotViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    resource='stock_lot'
    def qs(self):return StockLot.objects.select_related('item','uom','bin__warehouse')
    def list(self,request):return Response({'items':[lot_row(l) for l in self.scope_filter(self.qs()).order_by('created_at')[:200]],'nextCursor':None})
    def retrieve(self,request,pk=None):
        l=self.get_object_or_404(self.qs(),pk);d=lot_row(l)
        d['events']=[{'id':str(e.pk),'at':e.at.isoformat(),'condition':e.condition,'qty':q(e.qty),'unitCost':q(e.unit_cost),'sourceKey':e.source_key} for e in l.events.all()]
        return Response(d)


class AdjustmentIn(serializers.Serializer):
    binId=serializers.PrimaryKeyRelatedField(queryset=Bin.objects.select_related('warehouse'),source='bin')
    itemId=serializers.PrimaryKeyRelatedField(queryset=Item.objects.all(),source='item')
    lotId=serializers.PrimaryKeyRelatedField(queryset=StockLot.objects.all(),source='lot',allow_null=True,required=False)
    kind=serializers.ChoiceField(choices=['opening','count'])
    countedQty=serializers.DecimalField(source='counted_qty',max_digits=18,decimal_places=3,min_value=Decimal('0'))
    unitCost=serializers.DecimalField(source='unit_cost',max_digits=18,decimal_places=6,min_value=Decimal('0'))
    reason=serializers.CharField(max_length=500)
    batch=serializers.CharField(max_length=100,required=False,allow_blank=True)
    heat=serializers.CharField(max_length=100,required=False,allow_blank=True)


def adjustment_row(o,authz):
    acts=[]
    if o.status in ('draft','returned') and authz.can(o.RESOURCE,'submit',o).allowed:acts=['submit']
    if o.status=='in_review' and engine.eligible_task(o,authz.user,authz)[0]:acts=['approve','return','reject']
    return {'id':str(o.pk),'documentNo':o.document_no,'version':o.version,'status':o.status,'kind':o.kind,'item':o.item.name,
        'bin':o.bin.code,'batch':o.batch,'snapshotAt':o.snapshot_at.isoformat(),'snapshotQty':q(o.snapshot_qty),
        'countedQty':q(o.counted_qty),'unitCost':q(o.unit_cost),'reason':o.reason,'permittedTransitions':acts,'permissions':{},'approvals':engine.history(o)}


class AdjustmentViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    resource='stock_adjustment'
    def _get(self,pk):return self.get_object_or_404(StockAdjustment.objects.select_related('item','bin'),pk)
    def list(self,request):return Response({'items':[adjustment_row(o,self.authz) for o in self.scope_filter(StockAdjustment.objects.select_related('item','bin')).order_by('-created_at')[:200]],'nextCursor':None})
    def retrieve(self,request,pk=None):return Response(adjustment_row(self._get(pk),self.authz))
    @idempotent
    def create(self,request):
        s=AdjustmentIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data;b=d['bin'];w=b.warehouse
        if not self.authz.check(self.resource,'create_draft',entity_id=w.entity_id,project_id=w.project_id,site_id=w.site_id).allowed:raise Http404
        if d.get('lot') and not self.authz.can(self.resource,'view',d['lot']).allowed:raise Http404
        return Response(adjustment_row(svc.create_adjustment(request.user,**d),self.authz),status=201)
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=TransitionIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        o=svc.transition(request.user,self._get(pk),d['action'],d['expectedVersion'],d.get('note',''),self.authz)
        return Response(adjustment_row(o,self.authz))
    @action(detail=False,methods=['get'])
    def sources(self,request):
        bins=Bin.objects.select_related('warehouse').filter(warehouse__status='active',is_active=True).filter(self.authz.scope_q(self.resource,'create_draft',entity_field='warehouse__entity_id',project_field='warehouse__project_id',site_field='warehouse__site_id',owner_field=None))
        return Response({'bins':[{'id':str(b.pk),'name':f'{b.warehouse.code} / {b.code}'} for b in bins],
                         'items':[{'id':str(i.pk),'name':i.name,'uom':i.base_uom.code} for i in Item.objects.filter(org=request.user.org,is_active=True)]})


class StockRuleViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    resource='stock_adjustment'
    def qs(self):
        from .models import StockRule
        return StockRule.objects.select_related('item','bin__warehouse')
    def out(self,obj):
        lots=StockLot.objects.filter(bin=obj.bin,item=obj.item)
        qty=sum((svc.available(l) for l in lots),Decimal('0'))
        return {'id':str(obj.pk),'version':obj.version,'binId':str(obj.bin_id),'itemId':str(obj.item_id),
            'bin':obj.bin.code,'item':obj.item.name,'reorderQty':q(obj.reorder_qty),'lotPolicy':obj.lot_policy,
            'available':q(qty),'reorderRequired':qty<obj.reorder_qty}
    def list(self,request):return Response({'items':[self.out(o) for o in self.scope_filter(self.qs())],'nextCursor':None})
    @idempotent
    def create(self,request):return self.save(request)
    def partial_update(self,request,pk=None):return self.save(request,pk)
    def save(self,request,pk=None):
        from django.db import transaction
        from .models import StockRule
        from .receipts import changed,require
        from core.services import check_version,DomainError
        class RuleIn(serializers.Serializer):
            binId=serializers.PrimaryKeyRelatedField(queryset=Bin.objects.select_related('warehouse'),source='bin',required=False)
            itemId=serializers.PrimaryKeyRelatedField(queryset=Item.objects.all(),source='item',required=False)
            reorderQty=serializers.DecimalField(source='reorder_qty',max_digits=18,decimal_places=3,min_value=Decimal('0'))
            lotPolicy=serializers.ChoiceField(source='lot_policy',choices=['fifo','manual'])
            expectedVersion=serializers.IntegerField(required=False,min_value=1)
        s=RuleIn(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        with transaction.atomic():
            if pk:
                obj=self.get_object_or_404(self.qs(),pk)
                svc.live_location(obj.bin)
                obj=StockRule.objects.select_for_update().get(pk=obj.pk)
                require(self.authz,obj,'edit_draft');check_version(obj,d.pop('expectedVersion',None))
                if 'bin' in d or 'item' in d:raise DomainError('Rule location / item cannot change')
                obj.reorder_qty=d['reorder_qty'];obj.lot_policy=d['lot_policy']
            else:
                d.pop('expectedVersion',None)
                if not d.get('bin') or not d.get('item'):raise DomainError('Bin and material required')
                b=d['bin'];w=b.warehouse
                if not self.authz.check(self.resource,'create_draft',entity_id=w.entity_id,project_id=w.project_id,site_id=w.site_id).allowed:raise Http404
                svc.live_location(b)
                if d['item'].org_id!=request.user.org_id:raise Http404
                if StockRule.objects.filter(bin=b,item=d['item']).exists():raise DomainError('Edit the existing bin/material rule',code='RULE_EXISTS',status=409)
                obj=StockRule(org_id=w.org_id,entity_id=w.entity_id,project_id=w.project_id,site_id=w.site_id,created_by=request.user,updated_by=request.user,**d)
            changed(obj,request.user,'update' if pk else 'create')
        return Response(self.out(obj),status=200 if pk else 201)
