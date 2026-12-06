"""Scoped physical gate-pass register, source directory and explicit guard verification."""
from django.http import Http404
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from workflow import engine
from workflow.models import WorkflowTask
from core.services import DomainError
from .models import MaterialGatePass
from .purchase_return_api import page,transitions
from . import gate_passes as svc


class Details(serializers.Serializer):
    vehicle=serializers.CharField(max_length=40)
    driverName=serializers.CharField(source='driver_name',max_length=100)
    driverIdentity=serializers.CharField(source='driver_identity',max_length=100)
    movementRef=serializers.CharField(source='movement_ref',max_length=100)
    challanDate=serializers.DateField(source='challan_date',required=False,allow_null=True)
    validFrom=serializers.DateTimeField(source='valid_from')
    validUntil=serializers.DateTimeField(source='valid_until')
    purpose=serializers.CharField(max_length=500)


def row(p,authz,detail=True):
    acts=transitions(p,authz,('draft','returned'))
    if p.status in ('draft','returned','in_review','active') and authz.can(p.RESOURCE,'amend',p).allowed:acts.append('cancel')
    if p.status=='active' and authz.can(p.RESOURCE,'verify',p).allowed and p.created_by_id!=authz.user.pk and not WorkflowTask.objects.filter(instance__object_type=p._meta.label_lower,instance__object_id=p.pk,decided_by=authz.user,status='approved').exists():acts.append('verify')
    data={'id':str(p.pk),'documentNo':p.document_no,'status':p.status,'version':p.version,
        'entityId':str(p.entity_id),'entityName':p.entity.name,'projectId':str(p.project_id),'projectCode':p.project.code,
        'siteId':str(p.site_id) if p.site_id else None,'sourceType':p.source_type,'sourceId':str(p.source_id),
        'sourceNo':p.snapshot['sourceNo'],'party':p.snapshot['party'],'direction':p.direction,
        'vehicle':p.vehicle,'driverName':p.driver_name,'driverIdentity':p.driver_identity,
        'movementRef':p.movement_ref,'challanDate':p.challan_date.isoformat() if p.challan_date else None,
        'validFrom':p.valid_from.isoformat(),'validUntil':p.valid_until.isoformat(),'purpose':p.purpose,
        'createdAt':p.created_at.isoformat(),'createdBy':p.created_by.get_full_name() or p.created_by.username,
        'consumedAt':p.consumed_at.isoformat() if p.consumed_at else None,
        'permissions':{'amend':p.status in ('draft','returned','active') and authz.can(p.RESOURCE,'amend',p).allowed,
                       'edit':p.status in ('draft','returned','active') and authz.can(p.RESOURCE,'edit_draft',p).allowed},
        'permittedTransitions':acts}
    if detail:
        source=svc.source(p.source_type,p.source_id)
        paths={'po_in':'/procurement/purchase-orders/','transfer_out':'/procurement/transfers/','transfer_in':'/procurement/transfers/','supplier_return':'/procurement/returns/passes/'}
        data.update(lines=p.snapshot['lines'],gateNote=p.gate_note,approvals=engine.history(p),
            sourceLink=paths[p.source_type]+str(p.source_id) if authz.can(source.RESOURCE,'view',source).allowed else None,
            consumedBy=(p.consumed_by.get_full_name() or p.consumed_by.username) if p.consumed_by_id else None)
        movement=getattr(p,'movement',None)
        result_paths={'procurement.gateentry':'/procurement/grn/gate/','procurement.materialtransfer':'/procurement/transfers/','procurement.purchasereturnpass':'/procurement/returns/passes/'}
        data['resultLink']=result_paths.get(movement.result_type,'')+str(movement.result_id) if movement and authz.can(source.RESOURCE,'view',source).allowed else None
    return data


class GatePassViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    resource='gate_pass'
    def _get(self,pk):return self.get_object_or_404(MaterialGatePass.objects.select_related('entity','project','created_by','consumed_by'),pk)
    def list(self,request):
        qs=self.scope_filter(MaterialGatePass.objects.all())
        if request.query_params.get('status'):qs=qs.filter(status=request.query_params['status'])
        if request.query_params.get('direction'):qs=qs.filter(direction=request.query_params['direction'])
        return page(qs,request,lambda p:row(p,self.authz,False))
    def retrieve(self,request,pk=None):return Response(row(self._get(pk),self.authz))
    @idempotent
    def create(self,request):
        class In(Details):
            sourceType=serializers.ChoiceField(source='source_type',choices=list(svc.TYPES))
            sourceId=serializers.UUIDField(source='source_id')
            expectedSourceVersion=serializers.IntegerField(source='expected_source_version',min_value=1)
        s=In(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        model=svc.TYPES[d['source_type']]
        obj=model.objects.filter(self.authz.scope_q(model.RESOURCE,'view'),pk=d['source_id']).first()
        if not obj:raise Http404
        p=svc.create(request.user,authz=self.authz,**d)
        return Response(row(p,self.authz),status=201)
    def partial_update(self,request,pk=None):
        class In(Details):
            expectedVersion=serializers.IntegerField(min_value=1)
            reason=serializers.CharField(max_length=1000)
        s=In(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        return Response(row(svc.amend(request.user,self._get(pk),d.pop('expectedVersion'),authz=self.authz,**d),self.authz))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        class In(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            action=serializers.ChoiceField(choices=['submit','approve','return','reject','cancel'])
            note=serializers.CharField(required=False,allow_blank=True,max_length=1000)
        s=In(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        return Response(row(svc.transition(request.user,self._get(pk),d['action'],d['expectedVersion'],d.get('note',''),self.authz),self.authz))
    @action(detail=True,methods=['post'])
    @idempotent
    def verify(self,request,pk=None):
        class In(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            vehicle=serializers.CharField(max_length=40)
            driverName=serializers.CharField(source='driver_name',max_length=100)
            driverIdentity=serializers.CharField(source='driver_identity',max_length=100)
            direction=serializers.ChoiceField(choices=['inward','outward'])
            note=serializers.CharField(max_length=1000)
        s=In(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        return Response(row(svc.consume(request.user,self._get(pk),d.pop('expectedVersion'),authz=self.authz,**d),self.authz))
    @action(detail=False,methods=['get'])
    def sources(self,request):
        items=[]
        for kind,model in svc.TYPES.items():
            states={'po_in':['released'],'transfer_out':['approved'],'transfer_in':['dispatched','part_received'],'supplier_return':['active']}
            qs=model.objects.filter(self.authz.scope_q(model.RESOURCE,'view'),status__in=states[kind])
            for obj in qs.order_by('-created_at'):
                project,site=svc.location(obj,kind)
                if request.query_params.get('entity') and str(obj.entity_id)!=request.query_params['entity']:continue
                if request.query_params.get('project') and str(project)!=request.query_params['project']:continue
                if not self.authz.check(self.resource,'create_draft',entity_id=obj.entity_id,project_id=project,site_id=site).allowed:continue
                if kind!='po_in' and MaterialGatePass.objects.filter(authority_key=svc.authority_key(obj,kind,''),status__in=svc.LIVE).exists():continue
                try:svc.validate_source(obj,kind);snap=svc.snapshot(obj,kind)
                except DomainError:continue
                items.append({'id':str(obj.pk),'sourceType':kind,'version':obj.version,'documentNo':obj.document_no,
                    'party':snap['party'],'lines':snap['lines'],'direction':svc.DIRECTIONS[kind],
                    'vehicle':getattr(obj,'vehicle',''),'driverName':getattr(obj,'driver_name',''),
                    'movementRef':getattr(obj,'dispatch_ref','') or getattr(obj,'shipment_ref',''),
                    'validFrom':obj.valid_from.isoformat() if kind=='supplier_return' else None,
                    'validUntil':obj.valid_until.isoformat() if kind=='supplier_return' else None})
        return Response({'items':items,'nextCursor':None})
