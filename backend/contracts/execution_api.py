"""Typed scoped APIs for WK-02 deployment and WK-03 measurement verification."""
from decimal import Decimal
from django.db import transaction
from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.idempotency import idempotent
from core.api.scoped import ScopedViewSetMixin
from core.models import Project
from procurement.purchase_return_api import page
from vendors.models import Vendor
from . import labour, measurements
from .common import transitions, EDITABLE
from .models import ContractWorker, WorkerAttendance, LabourReport, Measurement, WorkOrder, SHIFTS, TRADES
from .wo_api import q, Decision


class WorkerIn(serializers.Serializer):
    projectId=serializers.UUIDField()
    vendorId=serializers.UUIDField()
    name=serializers.CharField(max_length=120)
    trade=serializers.ChoiceField(choices=TRADES)
    card=serializers.CharField(max_length=30)


class AttendanceIn(serializers.Serializer):
    workerId=serializers.UUIDField()
    date=serializers.DateField()
    shift=serializers.ChoiceField(choices=SHIFTS)
    hours=serializers.DecimalField(max_digits=5,decimal_places=2,min_value=Decimal(0),max_value=Decimal(24))


class DeploymentLineIn(serializers.Serializer):
    trade=serializers.ChoiceField(choices=TRADES)
    basis=serializers.ChoiceField(choices=['roster','aggregate'])
    claimedCount=serializers.IntegerField(min_value=0,max_value=100000)
    approvedCount=serializers.IntegerField(min_value=0,max_value=100000)
    manHours=serializers.DecimalField(max_digits=9,decimal_places=2,min_value=Decimal(0))
    exception=serializers.CharField(max_length=1000,required=False,allow_blank=True)
    workArea=serializers.CharField(max_length=200,required=False,allow_blank=True)


class DeploymentIn(serializers.Serializer):
    woId=serializers.UUIDField()
    date=serializers.DateField()
    shift=serializers.ChoiceField(choices=SHIFTS)
    workArea=serializers.CharField(max_length=200,required=False,allow_blank=True,default='')
    remarks=serializers.CharField(max_length=4000,required=False,allow_blank=True,default='')
    lines=DeploymentLineIn(many=True,allow_empty=False)
    expectedVersion=serializers.IntegerField(min_value=1,required=False)


class DimensionIn(serializers.Serializer):
    formula=serializers.ChoiceField(choices=['count','length','area','volume','direct'])
    description=serializers.CharField(max_length=500,required=False,allow_blank=True)
    nos=serializers.DecimalField(max_digits=12,decimal_places=3,required=False)
    length=serializers.DecimalField(max_digits=12,decimal_places=3,required=False)
    breadth=serializers.DecimalField(max_digits=12,decimal_places=3,required=False)
    depth=serializers.DecimalField(max_digits=12,decimal_places=3,required=False)
    qty=serializers.DecimalField(max_digits=18,decimal_places=3,required=False)


class MeasurementIn(serializers.Serializer):
    woId=serializers.UUIDField()
    lineId=serializers.UUIDField()
    measuredOn=serializers.DateField(source='measured_on')
    location=serializers.CharField(max_length=200)
    chainage=serializers.CharField(max_length=40,required=False,allow_blank=True)
    drawingRevisionId=serializers.UUIDField(source='drawing_revision_id',required=False,allow_null=True)
    elementId=serializers.UUIDField(source='element_id',required=False,allow_null=True)
    adjustsId=serializers.UUIDField(source='adjusts_id',required=False)
    adjustmentReason=serializers.CharField(source='adjustment_reason',max_length=1000,required=False,allow_blank=True)
    adjustmentSign=serializers.ChoiceField(source='adjustment_sign',choices=[-1,1],required=False,default=1)
    rows=DimensionIn(many=True,allow_empty=False)
    expectedVersion=serializers.IntegerField(min_value=1,required=False)


def get_wo(view,pk):
    wo=WorkOrder.objects.filter(pk=pk,org=view.request.user.org).filter(view.authz.scope_q('work_order','view')).first()
    if not wo:raise Http404
    return wo


def deployment_out(r,view,detail=False):
    from workflow import engine
    out={'id':str(r.pk),'documentNo':r.document_no,'projectId':str(r.project_id),'entityId':str(r.entity_id),'woId':str(r.work_order_id),
         'workOrder':r.work_order.document_no if r.work_order_id else None,'contractor':r.vendor.legal_name,'vendorId':str(r.vendor_id),
         'approvedAt':r.approved_at,'date':r.report_date,'shift':r.shift,'workArea':r.work_area,'remarks':r.remarks,'status':r.status,'version':r.version,
         'headcount':sum(l.approved_count for l in r.lines.all()),'manHours':q(sum((l.man_hours for l in r.lines.all()),Decimal(0)))}
    if detail:
        out.update({'snapshot':r.snapshot,'lines':[{'trade':l.trade,'basis':l.basis,'rosterCount':l.roster_count,'claimedCount':l.claimed_count,
                    'approvedCount':l.approved_count,'manHours':q(l.man_hours),'workArea':l.work_area,'exception':l.exception} for l in r.lines.all()],
                    'permittedTransitions':transitions(r,view.authz,view.request.user),'approvals':engine.history(r),
                    'permissions':{'edit':r.status in EDITABLE and view.authz.can(r.RESOURCE,'edit_draft',r).allowed}})
    return out


def measurement_out(m,view,detail=False):
    from workflow import engine
    out={'id':str(m.pk),'documentNo':m.document_no,'projectId':str(m.project_id),'entityId':str(m.entity_id),'woId':str(m.wo_id),'workOrder':m.wo.document_no,
         'lineId':str(m.line_id),'description':m.line.description,'uom':m.line.uom,'measuredOn':m.measured_on,'location':m.location,'chainage':m.chainage,
         'qty':q(m.qty),'rate':q(m.rate),'amount':q(m.amount),'priorCumulative':q(m.prior_cumulative),'cumulative':q(m.cumulative),
         'lateAgainstPlan':m.measured_on>m.wo.end_date,'kind':m.kind,'status':m.status,'version':m.version,'lineRevision':m.line_revision.revision_no,'verifiedAt':m.verified_at,'verifiedBy':(m.verified_by.get_full_name() or m.verified_by.username) if m.verified_by_id else None,
         'allocated':m.allocations.filter(active=True).exists()}
    if detail:
        out.update({'rows':m.rows,'adjustsId':str(m.adjusts_id) if m.adjusts_id else None,'adjustmentReason':m.adjustment_reason,
                    'drawingRevisionId':str(m.drawing_revision_id) if m.drawing_revision_id else None,'elementId':str(m.element_id) if m.element_id else None,
                    'permittedTransitions':transitions(m,view.authz,view.request.user),'approvals':engine.history(m),
                    'permissions':{'edit':m.status in EDITABLE and view.authz.can(m.RESOURCE,'edit_draft',m).allowed}})
    return out


class WorkerViewSet(ScopedViewSetMixin,viewsets.ViewSet):
    resource='labour_report';entity_field='project__entity_id';project_field='project_id';site_field=None;owner_field='created_by_id'
    def qs(self):return ContractWorker.objects.filter(project__org=self.request.user.org).select_related('project','vendor')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def out(self,w):return {'id':str(w.pk),'projectId':str(w.project_id),'vendorId':str(w.vendor_id),'contractor':w.vendor.legal_name,'name':w.name,'trade':w.trade,'card':w.id_no,'active':w.is_active}
    def list(self,request):return Response({'items':[self.out(w) for w in self.scope_filter(self.qs())],'nextCursor':None,'trades':TRADES,'shifts':SHIFTS})
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=WorkerIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        p=Project.objects.filter(pk=d['projectId'],org=request.user.org).first()
        if not p or not self.authz.check(self.resource,'create_draft',entity_id=p.entity_id,project_id=p.pk).allowed:raise Http404
        v=Vendor.objects.filter(pk=d['vendorId'],entity_id=p.entity_id).first()
        if not v:raise Http404
        return Response(self.out(labour.worker_create(request.user,self.authz,p,v,d['name'],d['trade'],d['card'])),status=201)


class AttendanceViewSet(ScopedViewSetMixin,viewsets.ViewSet):
    resource='labour_report';entity_field='worker__project__entity_id';project_field='worker__project_id';site_field=None;owner_field='marked_by_id'
    def qs(self):return WorkerAttendance.objects.filter(worker__project__org=self.request.user.org).select_related('worker__project','worker__vendor')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def out(self,a):return {'id':str(a.pk),'workerId':str(a.worker_id),'name':a.worker.name,'trade':a.worker.trade,'vendorId':str(a.worker.vendor_id),'date':a.date,'shift':a.shift,'hours':q(a.hours),'approvedAt':a.approved_at,'version':a.version}
    def list(self,request):
        qs=self.scope_filter(self.qs())
        for k,f in [('date','date'),('shift','shift'),('vendor','worker__vendor_id')]:
            if request.query_params.get(k):qs=qs.filter(**{f:request.query_params[k]})
        from core.api.paging import window
        page,nxt=window(request,qs.order_by('-date','worker__name'),default=200)
        return Response({'items':[self.out(a) for a in page],'nextCursor':nxt,'total':qs.count()})
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=AttendanceIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        w=ContractWorker.objects.filter(pk=d['workerId'],project__org=request.user.org).first()
        if not w or not self.authz.check(self.resource,'view',entity_id=w.project.entity_id,project_id=w.project_id).allowed:raise Http404
        return Response(self.out(labour.attendance_create(request.user,self.authz,w,d['date'],d['shift'],d['hours'])),status=201)
    @action(detail=True,methods=['post'])
    def approve(self,request,pk=None):
        s=serializers.Serializer()
        class V(serializers.Serializer):expectedVersion=serializers.IntegerField(min_value=1)
        s=V(data=request.data);s.is_valid(raise_exception=True)
        return Response(self.out(labour.attendance_approve(request.user,self.authz,self._get(pk),s.validated_data['expectedVersion'])))


class DeploymentViewSet(ScopedViewSetMixin,viewsets.ViewSet):
    resource='labour_report'
    @action(detail=False,methods=['get'],url_path='export')
    def export_register(self,request):return execution_export(self)
    @action(detail=True,methods=['get'],url_path='export')
    def export_record(self,request,pk=None):return execution_export(self,pk)

    @action(detail=False,methods=['get'])
    def choices(self,request):return execution_choices(self)
    def _get(self,pk):return self.get_object_or_404(LabourReport.objects.filter(org=self.request.user.org).select_related('work_order','vendor').prefetch_related('lines'),pk)
    def list(self,request):return page(self.scope_filter(LabourReport.objects.filter(org=request.user.org).select_related('work_order','vendor').prefetch_related('lines')),request,lambda r:deployment_out(r,self))
    def retrieve(self,request,pk=None):return Response(deployment_out(self._get(pk),self,True))
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=DeploymentIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        r=labour.report_create(request.user,self.authz,get_wo(self,d['woId']),d['date'],d['shift'],d['workArea'],d['remarks'],d['lines'])
        return Response(deployment_out(r,self,True),status=201)
    def partial_update(self,request,pk=None):
        s=DeploymentIn(data=request.data,partial=True);s.is_valid(raise_exception=True);d=s.validated_data;r=self._get(pk)
        if 'expectedVersion' not in d or 'lines' not in d:raise serializers.ValidationError({'lines':['Full reconciled lines and expectedVersion required']})
        if any(k in d for k in ['woId','date','shift']):raise serializers.ValidationError({'date':['Date, shift and contractor are fixed']})
        r=labour.report_update(request.user,self.authz,r,d['expectedVersion'],d['lines'],d.get('workArea',r.work_area),d.get('remarks',r.remarks))
        return Response(deployment_out(r,self,True))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        return Response(deployment_out(labour.report_transition(request.user,self.authz,self._get(pk),d['expectedVersion'],d['action'],d['note']),self,True))


class MeasurementViewSet(ScopedViewSetMixin,viewsets.ViewSet):
    resource='measurement'
    @action(detail=False,methods=['get'],url_path='export')
    def export_register(self,request):return execution_export(self)
    @action(detail=True,methods=['get'],url_path='export')
    def export_record(self,request,pk=None):return execution_export(self,pk)

    @action(detail=False,methods=['get'])
    def choices(self,request):return execution_choices(self)
    def qs(self):return Measurement.objects.filter(org=self.request.user.org).select_related('wo','line','line_revision')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):
        qs=self.scope_filter(self.qs())
        if request.query_params.get('wo'):qs=qs.filter(wo_id=request.query_params['wo'])
        return page(qs,request,lambda m:measurement_out(m,self))
    def retrieve(self,request,pk=None):return Response(measurement_out(self._get(pk),self,True))
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=MeasurementIn(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data);wo=get_wo(self,d.pop('woId'))
        line=wo.lines.filter(pk=d.pop('lineId')).first()
        if not line:raise Http404
        return Response(measurement_out(measurements.create(request.user,self.authz,wo,line,d,d.pop('rows')),self,True),status=201)
    def partial_update(self,request,pk=None):
        s=MeasurementIn(data=request.data,partial=True);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        if 'expectedVersion' not in d or 'rows' not in d:raise serializers.ValidationError({'rows':['Full dimensions and expectedVersion required']})
        if any(k in d for k in ['woId','lineId','adjusts_id','adjustment_sign']):raise serializers.ValidationError({'lineId':['Work, line and adjustment original are fixed']})
        m=measurements.update(request.user,self.authz,self._get(pk),d.pop('expectedVersion'),d,d.pop('rows'))
        return Response(measurement_out(m,self,True))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        return Response(measurement_out(measurements.transition(request.user,self.authz,self._get(pk),d['expectedVersion'],d['action'],d['note']),self,True))


def execution_choices(view):
    from projects.models import DrawingRevision, StructureElement
    class Query(serializers.Serializer):
        project=serializers.UUIDField()
        wo=serializers.UUIDField(required=False)
        date=serializers.DateField(required=False)
        shift=serializers.ChoiceField(choices=SHIFTS,required=False)
    s=Query(data=view.request.query_params);s.is_valid(raise_exception=True);d=s.validated_data
    p=Project.objects.filter(pk=d['project'],org=view.request.user.org).first()
    if not p or not view.authz.check(view.resource,'view',entity_id=p.entity_id,project_id=p.pk).allowed:raise Http404
    wos=WorkOrder.objects.filter(project=p,status='released').filter(view.authz.scope_q('work_order','view')).select_related('vendor')
    if view.resource=='measurement':
        from .models import CompletionCertificate
        wos=wos.exclude(pk__in=CompletionCertificate.objects.filter(kind='final',status='approved').values('wo_id'))
    selected=wos.filter(pk=d['wo']).first() if d.get('wo') else None
    data={'workOrders':[{'id':str(w.pk),'documentNo':w.document_no,'contractor':w.vendor.legal_name,'vendorId':str(w.vendor_id)} for w in wos],
          'permissions':{'export':view.authz.check(view.resource,'export',entity_id=p.entity_id,project_id=p.pk).allowed,'create':p.status!='closed' and view.authz.check(view.resource,'create_draft',entity_id=p.entity_id,project_id=p.pk).allowed,
                         'approveAttendance':view.authz.check('labour_report','approve_attendance',entity_id=p.entity_id,project_id=p.pk).allowed},'trades':TRADES,'shifts':SHIFTS}
    if selected:
        data['lines']=[{'id':str(l.pk),'description':l.description,'uom':l.uom,'qty':q(l.qty),'rate':q(l.rate)} for l in selected.lines.all()]
        if view.resource=='labour_report' and d.get('date') and d.get('shift'):
            roster=list(labour.roster(p,selected.vendor,d['date'],d['shift']));by={}
            for a in roster:
                cell=by.setdefault(a.worker.trade,{'trade':a.worker.trade,'basis':'roster','rosterCount':0,'claimedCount':0,'approvedCount':0,'manHours':Decimal(0)})
                cell['rosterCount']+=1;cell['claimedCount']+=1;cell['approvedCount']+=1;cell['manHours']+=a.hours
            data['prefill']=[{**v,'manHours':q(v['manHours'])} for v in by.values()]
    data['drawings']=[{'id':str(r.pk),'label':f'{r.drawing.number} · {r.revision_code}'} for r in DrawingRevision.objects.filter(project=p,status__in=['issued','superseded']).filter(view.authz.scope_q('drawing','view')).select_related('drawing')]
    data['elements']=[{'id':str(e.pk),'label':e.name} for e in StructureElement.objects.filter(project=p)] if view.authz.check('bridge_register','view',entity_id=p.entity_id,project_id=p.pk).allowed else []
    return Response(data)




def execution_export(view, pk=None):
    import csv,json
    from django.http import HttpResponse
    from core.services import Forbidden
    if not any(r==view.resource and a=='export' for _,r,a in view.authz.grants):raise Forbidden('Not permitted to export this register')
    model,output=(LabourReport,deployment_out) if view.resource=='labour_report' else (Measurement,measurement_out)
    rows=[view._get(pk)] if pk else view.scope_filter(model.objects.filter(org=view.request.user.org)).filter(view.authz.scope_q(view.resource,'export')).order_by('document_no')
    response=HttpResponse(content_type='text/csv; charset=utf-8');response['Content-Disposition']=f'attachment; filename="{view.resource}.csv"';response.write('\ufeff');writer=csv.writer(response)
    if view.resource=='labour_report':keys=['documentNo','workOrder','contractor','date','shift','status','headcount','manHours','trade','basis','rosterCount','claimedCount','approvedCount','exception']
    else:keys=['documentNo','workOrder','description','measuredOn','location','uom','status','kind','qty','priorCumulative','cumulative','lineRevision','rate','amount','allocated']
    writer.writerow(keys)
    term=view.request.query_params.get('search','').strip().lower()
    for obj in rows:
        if not view.authz.can(view.resource,'export',obj).allowed:raise Forbidden('Not permitted to export this record')
        row=output(obj,view,True)
        if term and term not in json.dumps(row,default=str).lower():continue
        children=row['lines'] if view.resource=='labour_report' else [{}]
        for child in children:
            merged={**row,**child};values=[]
            for k in keys:
                v=str(merged.get(k,''));values.append("'"+v if v.lstrip().startswith(('=','+','-','@','\t','\r')) else v)
            writer.writerow(values)
    return response
