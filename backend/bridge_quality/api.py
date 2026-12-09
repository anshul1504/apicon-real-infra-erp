"""Project-scoped bridge QA plans, field/lab records and retained formal exports."""
import csv,json
from decimal import Decimal
from django.db import transaction
from django.http import Http404,HttpResponse
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from core.models import Project,Site
from core.services import Forbidden
from contracts.common import transitions,EDITABLE
from contracts.models import WorkOrder
from projects.models import WbsNode,StructureElement,DrawingRevision,StageRecord
from workflow import engine
from .models import TestPlan,QualityRecord,PLAN_KINDS,KINDS
from . import services as svc


def q(v):return f'{v.normalize():f}' if v is not None else None


class PlanIn(serializers.Serializer):
    projectId=serializers.UUIDField()
    title=serializers.CharField(max_length=200)
    kind=serializers.ChoiceField(choices=PLAN_KINDS)
    specification=serializers.CharField(max_length=500)
    criteria=serializers.ListField(child=serializers.DictField(),allow_empty=False)
    configuration=serializers.DictField(required=False,default=dict)
    supersedesId=serializers.UUIDField(required=False)
    revisionReason=serializers.CharField(source='revision_reason',required=False,allow_blank=True,default='')
    expectedVersion=serializers.IntegerField(min_value=1,required=False)


class RecordIn(serializers.Serializer):
    projectId=serializers.UUIDField()
    title=serializers.CharField(max_length=200)
    kind=serializers.ChoiceField(choices=KINDS)
    location=serializers.CharField(max_length=250)
    reference=serializers.CharField(max_length=200,required=False,allow_blank=True,default='')
    on=serializers.DateField()
    planId=serializers.UUIDField(required=False,allow_null=True)
    wbsId=serializers.UUIDField(required=False,allow_null=True)
    woId=serializers.UUIDField(required=False,allow_null=True)
    siteId=serializers.UUIDField(required=False,allow_null=True)
    elementId=serializers.UUIDField(required=False,allow_null=True)
    drawingId=serializers.UUIDField(required=False,allow_null=True)
    stageId=serializers.UUIDField(required=False,allow_null=True)
    sourceId=serializers.UUIDField(required=False,allow_null=True)
    ageDays=serializers.IntegerField(source='age_days',min_value=1,required=False,allow_null=True)
    data=serializers.DictField(required=False,default=dict)
    supersedesId=serializers.UUIDField(required=False)
    revisionReason=serializers.CharField(source='revision_reason',required=False,allow_blank=True,default='')
    expectedVersion=serializers.IntegerField(min_value=1,required=False)


class Decision(serializers.Serializer):
    expectedVersion=serializers.IntegerField(min_value=1)
    action=serializers.ChoiceField(choices=['submit','approve','return','reject','cancel'])
    note=serializers.CharField(max_length=2000,required=False,allow_blank=True,default='')


class PourIn(serializers.Serializer):
    expectedVersion=serializers.IntegerField(min_value=1)
    on=serializers.DateField()
    volume=serializers.DecimalField(max_digits=15,decimal_places=3,min_value=Decimal('0.001'))
    batch=serializers.CharField(max_length=200)


def output(o,view,detail=False):
    plan=isinstance(o,TestPlan)
    d={'id':str(o.pk),'documentNo':o.document_no,'projectId':str(o.project_id),'entityId':str(o.entity_id),'title':o.title,'kind':o.kind,'status':o.status,'version':o.version,'revision':o.revision,'signedAt':o.signed_at,'signedBy':(o.signed_by.get_full_name() or o.signed_by.username) if o.signed_by_id else None,'supersedesId':str(o.supersedes_id) if o.supersedes_id else None,
       'permissions':{'revise':o.status in ['approved','posted'] and view.authz.can(o.RESOURCE,'create_draft',o).allowed,'edit':o.status in EDITABLE and view.authz.can(o.RESOURCE,'edit_draft',o).allowed,'export':view.authz.can(o.RESOURCE,'export',o).allowed,'execute':not plan and o.kind=='pour' and o.status=='approved' and view.authz.can(o.RESOURCE,'execute',o).allowed},'permittedTransitions':transitions(o,view.authz,view.request.user)}
    if plan:d.update(specification=o.specification,criteria=o.criteria,configuration=o.configuration)
    else:
        d.update(location=o.location,reference=o.reference,on=o.on,dueOn=o.due_on,ageDays=o.age_days,result=o.result,actualOn=o.actual_on,actualVolume=q(o.actual_volume),batchReference=o.batch_reference)
        if detail:d.update(data=o.data,criteriaSnapshot=o.criteria_snapshot,evidence=o.evidence,closure=o.closure,followups=[{'id':str(r.pk),'documentNo':r.document_no,'kind':r.kind,'status':r.status,'dueOn':r.due_on,'result':r.result} for r in o.followups.order_by('kind','age_days','pk')])
        for key in ['plan','wbs','wo','site','element','drawing','stage','source']:
            ident=getattr(o,key+'_id');d[key+'Id']=str(ident) if ident else None
        if o.element:d['element']=o.element.code+' · '+o.element.name
        if o.wo:d['workOrder']=o.wo.document_no
    if detail:
        d.update(revisionReason=o.revision_reason,approvals=engine.history(o),company={'name':o.entity.name,'address':o.entity.address,'city':o.entity.city,'state':o.entity.state,'gstin':o.entity.gstin,'pan':o.entity.pan},project=o.project.code)
    return d


class Base(ScopedViewSetMixin,viewsets.ViewSet):
    model=None;serializer=None
    def qs(self):return self.model.objects.filter(org=self.request.user.org).select_related('project','entity','signed_by')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def filtered(self):
        qs=self.scope_filter(self.qs());params=self.request.query_params
        if params.get('kind'):qs=qs.filter(kind=params['kind'])
        if params.get('status'):qs=qs.filter(status=params['status'])
        rows=qs.order_by('-created_at','pk')
        term=params.get('search','').strip().lower()
        return [o for o in rows if term in json.dumps(output(o,self),default=str,ensure_ascii=False).lower()] if term else rows
    def list(self,request):return Response({'items':[output(o,self) for o in self.filtered()],'nextCursor':None})
    def retrieve(self,request,pk=None):return Response(output(self._get(pk),self,True))
    def project(self,pk,action='view'):
        p=Project.objects.filter(pk=pk,org=self.request.user.org).first()
        if not p or not self.authz.check(self.resource,action,entity_id=p.entity_id,project_id=p.pk).allowed:raise Http404
        return p
    def parse(self,data,instance=None):
        s=self.serializer(data=data,partial=bool(instance));s.is_valid(raise_exception=True);d=dict(s.validated_data)
        if instance:
            if 'projectId' in d or 'kind' in d or 'supersedesId' in d:raise serializers.ValidationError('Project, kind and predecessor are fixed')
            if isinstance(instance,QualityRecord) and any(k in d for k in ['planId','wbsId','woId','siteId','elementId','drawingId','stageId','sourceId','age_days']):raise serializers.ValidationError('Source links are fixed; create a reasoned revision')
            if 'expectedVersion' not in d:raise serializers.ValidationError({'expectedVersion':['Required']})
            return instance.project,d
        p=self.project(d.pop('projectId'),'create_draft');d.pop('expectedVersion',None)
        mapping={'planId':(TestPlan,'bridge_quality_plan','plan'),'wbsId':(WbsNode,None,'wbs'),'woId':(WorkOrder,'work_order','wo'),'siteId':(Site,None,'site'),'elementId':(StructureElement,None,'element'),'drawingId':(DrawingRevision,'drawing','drawing'),'stageId':(StageRecord,None,'stage'),'sourceId':(QualityRecord,'bridge_quality_record','source'),'supersedesId':(self.model,self.resource,'supersedes')}
        for k,(model,res,target) in mapping.items():
            if k not in d:continue
            pk=d.pop(k);o=model.objects.filter(pk=pk,project=p).first() if pk else None
            if pk and (not o or res and not self.authz.can(res,'view',o).allowed):raise Http404
            d[target]=o
        return p,d
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        p,d=self.parse(request.data);o=(svc.plan_create if self.model is TestPlan else svc.record_create)(request.user,self.authz,p,d);return Response(output(o,self,True),status=201)
    def partial_update(self,request,pk=None):
        o=self._get(pk);p,d=self.parse(request.data,o);version=d.pop('expectedVersion');o=(svc.plan_update if self.model is TestPlan else svc.record_update)(request.user,self.authz,o,version,d);return Response(output(o,self,True))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data;o=(svc.plan_transition if self.model is TestPlan else svc.record_transition)(request.user,self.authz,self._get(pk),d['expectedVersion'],d['action'],d['note']);return Response(output(o,self,True))
    @action(detail=False,methods=['get'])
    def choices(self,request):
        p=self.project(request.query_params.get('project'));plans=TestPlan.objects.filter(project=p,status__in=['approved','superseded']).order_by('title','revision')
        return Response({'plans':[{'id':str(o.pk),'label':o.title+' · '+o.document_no+' / '+str(o.revision),'kind':o.kind,'status':o.status,'criteria':o.criteria,'configuration':o.configuration} for o in plans],'workOrders':[{'id':str(o.pk),'label':o.document_no} for o in WorkOrder.objects.filter(project=p,status='released').filter(self.authz.scope_q('work_order','view'))],'wbs':[{'id':str(o.pk),'label':o.code+' · '+o.name} for o in WbsNode.objects.filter(project=p,is_active=True)],'sites':[{'id':str(o.pk),'label':o.code+' · '+o.name} for o in Site.objects.filter(project=p,is_active=True)],'elements':[{'id':str(o.pk),'label':o.code+' · '+o.name,'kind':o.element_type,'wbsId':str(o.wbs_id) if o.wbs_id else None} for o in StructureElement.objects.filter(project=p)],'drawings':[{'id':str(o.pk),'label':o.drawing.number+' · '+o.revision_code} for o in DrawingRevision.objects.filter(project=p,status__in=['issued','superseded']).filter(self.authz.scope_q('drawing','view')).select_related('drawing')],'records':[{'id':str(o.pk),'label':o.document_no+' · '+o.title,'kind':o.kind,'result':o.result,'sourceId':str(o.source_id) if o.source_id else None,'ageDays':o.age_days,'planId':str(o.plan_id) if o.plan_id else None,'wbsId':str(o.wbs_id) if o.wbs_id else None,'elementId':str(o.element_id) if o.element_id else None,'drawingId':str(o.drawing_id) if o.drawing_id else None,'woId':str(o.wo_id) if o.wo_id else None} for o in QualityRecord.objects.filter(project=p,status__in=['approved','posted']).filter(self.authz.scope_q('bridge_quality_record','view'))],'permissions':{'create':p.status!='closed' and self.authz.check(self.resource,'create_draft',entity_id=p.entity_id,project_id=p.pk).allowed,'export':self.authz.check(self.resource,'export',entity_id=p.entity_id,project_id=p.pk).allowed}})
    @action(detail=False,methods=['get'],url_path='export')
    def export_register(self,request):return self.csv()
    @action(detail=True,methods=['get'],url_path='export')
    def export_record(self,request,pk=None):return self.csv(pk)
    def csv(self,pk=None):
        rows=[self._get(pk)] if pk else self.filtered()
        if not any(resource==self.resource and action=='export' for _,resource,action in self.authz.grants):raise Forbidden('Not permitted to export bridge QA')
        response=HttpResponse(content_type='text/csv; charset=utf-8');response['Content-Disposition']='attachment; filename="bridge-quality.csv"';response.write('\ufeff');w=csv.writer(response)
        keys=['documentNo','kind','title','location','on','status','result','revision','reference','signedBy','signedAt'];w.writerow(keys+['specification','criteria','data','evidence'])
        import json
        for o in rows:
            if not self.authz.can(self.resource,'export',o).allowed:raise Forbidden('Not permitted to export bridge QA')
            d=output(o,self,True);values=[d.get(k,'') for k in keys]+[d.get('specification') or d.get('criteriaSnapshot',{}).get('specification',''),json.dumps(d.get('criteria') or d.get('criteriaSnapshot',{})),json.dumps(d.get('data',{})),json.dumps(d.get('evidence',[]))]
            w.writerow(["'"+str(v) if str(v).lstrip().startswith(('=','+','-','@','\t','\r')) else str(v) for v in values])
        return response

class PlanViewSet(Base):
    resource='bridge_quality_plan';model=TestPlan;serializer=PlanIn

class RecordViewSet(Base):
    resource='bridge_quality_record';model=QualityRecord;serializer=RecordIn
    @action(detail=True,methods=['post'],url_path='record-pour')
    def record_pour(self,request,pk=None):
        s=PourIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data;o=svc.record_pour(request.user,self.authz,self._get(pk),d['expectedVersion'],d['on'],d['volume'],d['batch']);return Response(output(o,self,True))
