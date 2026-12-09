"""Scoped QC transactions, exact revision report and source-safe exports."""
import csv,copy
from django.db import transaction
from django.http import Http404,HttpResponse
from django.utils import timezone
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from core.models import Project,Site
from core.services import DomainError,Forbidden,check_version
from iam.models import User
from projects.models import WbsNode,Activity
from contracts.models import WorkOrder
from contracts.common import transitions
from workflow import engine
from procurement.purchase_return_api import page
from .models import ChecklistTemplate,Inspection,InspectionWaiver,EscalationNotice,InspectionRevision
from . import services as svc

class ItemIn(serializers.Serializer):
    id=serializers.RegexField(r'^[A-Za-z0-9_-]{1,60}$')
    question=serializers.CharField(max_length=500)
    mandatory=serializers.BooleanField(default=True)
    severity=serializers.ChoiceField(choices=['low','medium','high','critical'],default='medium')
    blockCompletion=serializers.BooleanField(default=True)
    photoRequired=serializers.BooleanField(default=False)
    raiseSnag=serializers.BooleanField(default=False)
    minimum=serializers.DecimalField(max_digits=18,decimal_places=4,required=False,allow_null=True)
    maximum=serializers.DecimalField(max_digits=18,decimal_places=4,required=False,allow_null=True)
    unit=serializers.CharField(max_length=30,required=False,allow_blank=True)
    def validate(self,d):
        for k in ['minimum','maximum']:
            if d.get(k) is not None:d[k]=f'{d[k].normalize():f}'
        return d
class StageIn(serializers.Serializer):
    trigger=serializers.ChoiceField(choices=['critical','overdue'])
    afterHours=serializers.IntegerField(min_value=0,max_value=8760)
    recipientId=serializers.UUIDField()
    alternateId=serializers.UUIDField(required=False,allow_null=True)
    def validate(self,d):return {k:str(v) if v is not None and k.endswith('Id') else v for k,v in d.items()}
class TemplateIn(serializers.Serializer):
    projectId=serializers.UUIDField(required=False)
    title=serializers.CharField(max_length=200)
    items=ItemIn(many=True,allow_empty=False)
    escalationStages=StageIn(many=True,source='escalation_stages',default=list)
    supersedesId=serializers.UUIDField(required=False)
    expectedVersion=serializers.IntegerField(min_value=1,required=False)
class PhotoIn(serializers.Serializer):
    fileId=serializers.UUIDField()
    capturedAt=serializers.DateTimeField()
    location=serializers.CharField(max_length=200,required=False,allow_blank=True)
    def validate(self,d):return {**d,'fileId':str(d['fileId']),'capturedAt':d['capturedAt'].isoformat()}
class ResponseIn(serializers.Serializer):
    itemId=serializers.CharField(max_length=60)
    outcome=serializers.ChoiceField(choices=['pass','fail','na'])
    value=serializers.CharField(max_length=50,required=False,allow_blank=True)
    remark=serializers.CharField(max_length=2000,required=False,allow_blank=True)
    photos=PhotoIn(many=True,default=list)
class InspectionIn(serializers.Serializer):
    projectId=serializers.UUIDField(required=False)
    templateId=serializers.UUIDField(required=False)
    clientDraftId=serializers.UUIDField(source='client_draft_id',required=False)
    siteId=serializers.UUIDField(source='site_id',required=False,allow_null=True)
    wbsId=serializers.UUIDField(source='wbs_id',required=False,allow_null=True)
    woId=serializers.UUIDField(source='wo_id',required=False,allow_null=True)
    activityKey=serializers.CharField(source='activity_key',max_length=80,required=False,allow_blank=True)
    location=serializers.CharField(max_length=300)
    inspectedOn=serializers.DateField(source='inspected_on')
    responses=ResponseIn(many=True,required=False)
    remarks=serializers.CharField(required=False,allow_blank=True)
    expectedVersion=serializers.IntegerField(min_value=1,required=False)
class Decision(serializers.Serializer):
    expectedVersion=serializers.IntegerField(min_value=1)
    action=serializers.ChoiceField(choices=['submit','approve','return','reject','cancel','revise'])
    note=serializers.CharField(required=False,allow_blank=True,default='')
class WaiverIn(serializers.Serializer):
    inspectionId=serializers.UUIDField(required=False)
    reason=serializers.CharField(max_length=4000)
    expectedVersion=serializers.IntegerField(min_value=1,required=False)


def company(e):return {'name':e.name,'address':e.address,'city':e.city,'state':e.state,'gstin':e.gstin,'pan':e.pan}
def out(o,view,detail=False):
    d={'id':str(o.pk),'documentNo':o.document_no,'status':o.status,'version':o.version,'entityId':str(o.entity_id),'projectId':str(o.project_id),'project':o.project.code,
       'createdAt':o.created_at,'createdBy':o.created_by.get_full_name() or o.created_by.username,'company':company(o.entity)}
    if isinstance(o,ChecklistTemplate):d.update(title=o.title,revision=o.revision,items=o.items,escalationStages=o.escalation_stages,approvedAt=o.approved_at)
    elif isinstance(o,Inspection):
        d.update(title=o.template_snapshot['title'],revision=o.revision,location=o.location,inspectedOn=o.inspected_on,passed=o.passed,blocking=o.blocking,
                 siteId=str(o.site_id) if o.site_id else None,wbsId=str(o.wbs_id) if o.wbs_id else None,woId=str(o.wo_id) if o.wo_id else None,activityKey=o.activity_key,
                 template=o.template_snapshot,responses=o.responses,remarks=o.remarks,snapshot=o.snapshot,reviewedAt=o.reviewed_at,
                 reviewedBy=(o.reviewed_by.get_full_name() or o.reviewed_by.username) if o.reviewed_by_id else None)
        if detail:d['revisions']=[{'revision':r.revision,'snapshot':r.snapshot,'submittedAt':r.submitted_at,'reviewedAt':r.reviewed_at,'reviewedBy':(r.reviewed_by.get_full_name() or r.reviewed_by.username) if r.reviewed_by_id else None,'decision':r.decision,'reviewNote':r.review_note} for r in o.revisions.select_related('reviewed_by').order_by('revision')];d['waivers']=[{'id':str(w.pk),'documentNo':w.document_no,'status':w.status,'revision':w.inspection_revision,'reason':w.reason} for w in o.waivers.order_by('created_at')]
    elif isinstance(o,InspectionWaiver):d.update(inspectionId=str(o.inspection_id),inspection=o.inspection.document_no,revision=o.inspection_revision,reason=o.reason,approvedAt=o.approved_at)
    elif isinstance(o,EscalationNotice):d.update(inspectionId=str(o.inspection_id),inspection=o.inspection.document_no,revision=o.inspection_revision,trigger=o.trigger,stage=o.stage,recipient=o.recipient_snapshot,queuedAt=o.queued_at,deliveryState=o.delivery_state,acknowledgedAt=o.acknowledged_at)
    d['permissions']={'edit':o.status in svc.EDITABLE and view.authz.can(o.RESOURCE,'edit_draft',o).allowed,'export':view.authz.can(o.RESOURCE,'export',o).allowed,
                      'revise':isinstance(o,ChecklistTemplate) and o.status=='approved' and view.authz.can(o.RESOURCE,'edit_draft',o).allowed,'waive':isinstance(o,Inspection) and o.blocking and view.authz.can('qc_waiver','create_draft',o).allowed}
    if not isinstance(o,EscalationNotice):
        d['permittedTransitions']=transitions(o,view.authz,view.request.user)
        if isinstance(o,Inspection) and o.status=='approved' and view.authz.can(o.RESOURCE,'edit_draft',o).allowed:d['permittedTransitions'].append('revise')
        if detail:d['approvals']=engine.history(o)
    return d

class Base(ScopedViewSetMixin,viewsets.ViewSet):
    model=None
    def qs(self):
        q=self.model.objects.filter(org=self.request.user.org).select_related('entity','project','created_by')
        p=self.request.query_params
        if p.get('status'):q=q.filter(status=p['status'])
        if self.model==Inspection:
            class Period(serializers.Serializer):
                dateFrom=serializers.DateField(required=False)
                dateTo=serializers.DateField(required=False)
            dates=Period(data=p);dates.is_valid(raise_exception=True);d=dates.validated_data
            if d.get('dateFrom') and d.get('dateTo') and d['dateFrom']>d['dateTo']:raise DomainError('Period end precedes start')
            if d.get('dateFrom'):q=q.filter(inspected_on__gte=d['dateFrom'])
            if d.get('dateTo'):q=q.filter(inspected_on__lte=d['dateTo'])
        return q
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):return page(self.scope_filter(self.qs()),request,lambda o:out(o,self))
    def retrieve(self,request,pk=None):return Response(out(self._get(pk),self,True))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        return Response(out(svc.transition(request.user,self.authz,self._get(pk),d['expectedVersion'],d['action'],d['note']),self,True))
    @action(detail=False,methods=['get'],url_path='export')
    def export(self,request):return csv_export(self)
    @action(detail=True,methods=['get'],url_path='export')
    def export_record(self,request,pk=None):return csv_export(self,pk)
    @action(detail=False,methods=['get'])
    def choices(self,request):return choices(self)

def project(view,pk,action='view'):
    p=Project.objects.filter(pk=pk,org=view.request.user.org).select_related('entity').first()
    if not p or not view.authz.check(view.resource,action,entity_id=p.entity_id,project_id=p.pk).allowed:raise Http404
    return p

class TemplateViewSet(Base):
    resource='qc_template';model=ChecklistTemplate
    @transaction.atomic
    def create(self,request):r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=TemplateIn(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        if 'projectId' not in d:raise DomainError('Select a project')
        p=project(self,d.pop('projectId'),'create_draft');d.pop('expectedVersion',None);prior=self._get(d.pop('supersedesId')) if d.get('supersedesId') else None
        return Response(out(svc.template_create(request.user,self.authz,p,d,prior),self,True),status=201)
    def partial_update(self,request,pk=None):
        s=TemplateIn(data=request.data,partial=True);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        if 'expectedVersion' not in d:raise DomainError('expectedVersion is required')
        if {'projectId','supersedesId'}&d.keys():raise DomainError('Project / prior template cannot be changed')
        return Response(out(svc.template_update(request.user,self.authz,self._get(pk),d.pop('expectedVersion'),d),self,True))
class InspectionViewSet(Base):
    resource='qc_inspection';model=Inspection
    @transaction.atomic
    def create(self,request):r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=InspectionIn(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        if not d.get('projectId') or not d.get('templateId'):raise DomainError('Select project and checklist template')
        p=project(self,d.pop('projectId'),'create_draft');t=ChecklistTemplate.objects.filter(pk=d.pop('templateId'),project=p).first()
        if not t:raise Http404
        d.pop('expectedVersion',None)
        return Response(out(svc.inspection_create(request.user,self.authz,p,t,d),self,True),status=201)
    def partial_update(self,request,pk=None):
        s=InspectionIn(data=request.data,partial=True);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        if 'expectedVersion' not in d:raise DomainError('expectedVersion is required')
        if {'projectId','templateId','client_draft_id'}&d.keys():raise DomainError('Inspection template / identity is fixed')
        return Response(out(svc.inspection_update(request.user,self.authz,self._get(pk),d.pop('expectedVersion'),d),self,True))
class WaiverViewSet(Base):
    resource='qc_waiver';model=InspectionWaiver
    @transaction.atomic
    def create(self,request):r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=WaiverIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        if not d.get('inspectionId'):raise DomainError('Select a blocking inspection')
        i=Inspection.objects.filter(pk=d['inspectionId'],org=request.user.org).filter(self.authz.scope_q('qc_inspection','view')).first()
        if not i:raise Http404
        return Response(out(svc.waiver_create(request.user,self.authz,i,d['reason']),self,True),status=201)
    @transaction.atomic
    def partial_update(self,request,pk=None):
        s=WaiverIn(data=request.data,partial=True);s.is_valid(raise_exception=True);d=s.validated_data;w=self._get(pk);svc.project_lock(w.project)
        w=InspectionWaiver.objects.select_for_update().get(pk=w.pk);check_version(w,d.get('expectedVersion'));svc.need(self.authz,w,'edit_draft')
        if w.status not in svc.EDITABLE:raise DomainError('Waiver is frozen',status=409)
        w.reason=d.get('reason',w.reason);svc.changed(w,request.user,'update');return Response(out(w,self,True))
class EscalationViewSet(Base):
    resource='qc_escalation';model=EscalationNotice
    @action(detail=True,methods=['post'])
    @transaction.atomic
    def acknowledge(self,request,pk=None):
        class In(serializers.Serializer):expectedVersion=serializers.IntegerField(min_value=1)
        s=In(data=request.data);s.is_valid(raise_exception=True);o=self._get(pk);svc.project_lock(o.project);o=EscalationNotice.objects.select_for_update().get(pk=o.pk);check_version(o,s.validated_data['expectedVersion'])
        if o.recipient_id!=request.user.pk and not self.authz.can(self.resource,'approve',o).allowed:raise Forbidden('Only the recipient or QA supervisor can acknowledge this notice')
        if o.acknowledged_at:raise DomainError('Notice is already acknowledged',status=409)
        o.acknowledged_at=timezone.now();o.acknowledged_by=request.user;o.delivery_state='acknowledged_internal';o.status='acknowledged';svc.changed(o,request.user,'acknowledge');return Response(out(o,self,True))

def choices(view):
    class Query(serializers.Serializer):project=serializers.UUIDField()
    s=Query(data=view.request.query_params);s.is_valid(raise_exception=True);p=project(view,s.validated_data['project'])
    templates=ChecklistTemplate.objects.filter(project=p,status='approved').filter(view.authz.scope_q('qc_template','view'))
    people=[{'id':str(u.pk),'name':u.get_full_name() or u.username} for u in User.objects.filter(org=p.org,is_active=True,party_id__isnull=True) if svc.eligible(u.pk,p)]
    return Response({'templates':[{'id':str(t.pk),'title':t.title,'revision':t.revision,'items':t.items} for t in templates],
          'sites':[{'value':str(x.pk),'label':x.name} for x in p.sites.all()],
          'wbs':[{'value':str(x.pk),'label':x.code+' · '+x.name} for x in WbsNode.objects.filter(project=p,is_active=True)],
          'workOrders':[{'value':str(w.pk),'label':w.document_no+' · '+w.vendor.legal_name,'wbsIds':[str(x) for x in w.lines.values_list('wbs_id',flat=True)]} for w in WorkOrder.objects.filter(project=p,status='released').filter(view.authz.scope_q('work_order','view')).select_related('vendor')],
          'activities':list({a.key:{'value':a.key,'label':a.key+' · '+a.name} for a in Activity.objects.filter(schedule__project=p).order_by('schedule__revision_no')}.values()),
          'people':people,'permissions':{'create':p.status!='closed' and view.authz.check(view.resource,'create_draft',entity_id=p.entity_id,project_id=p.pk).allowed,'export':view.authz.check(view.resource,'export',entity_id=p.entity_id,project_id=p.pk).allowed}})

def csv_export(view,pk=None):
    if not any(r==view.resource and a=='export' for _,r,a in view.authz.grants):raise Forbidden('Export is not permitted')
    rows=[view._get(pk)] if pk else view.scope_filter(view.qs()).filter(view.authz.scope_q(view.resource,'export')).order_by('document_no')
    response=HttpResponse(content_type='text/csv; charset=utf-8');response['Content-Disposition']=f'attachment; filename="{view.resource}.csv"';response.write('\ufeff');w=csv.writer(response)
    def safe(v):
        s=str(v if v is not None else '');return "'"+s if s.lstrip().startswith(('=','+','-','@','\t','\r')) else s
    w.writerow(['Document','Project','Status','Revision','Location / title','Item','Original question','Outcome','Threshold min','Threshold max','Remark','Exact photo revisions / checksums','Reviewer'])
    for o in rows:
        svc.need(view.authz,o,'export');d=out(o,view,True)
        records=o.snapshot.get('responses',[]) if isinstance(o,Inspection) else [{}]
        for r in records or [{}]:
            w.writerow([safe(x) for x in [o.document_no,o.project.code,o.status,getattr(o,'revision',''),getattr(o,'location',getattr(o,'title','')),r.get('itemId',''),r.get('question',''),r.get('outcome',''),r.get('minimum',''),r.get('maximum',''),r.get('remark',''),'; '.join(f"{p['filename']} rev {p['revision']} {p['checksum']}" for p in r.get('photos',[])),d.get('reviewedBy','')]])
    return response

class VersionViewSet(ScopedViewSetMixin,viewsets.ViewSet):
    resource='qc_versions'
    def queryset(self):
        q=Inspection.objects.filter(org=self.request.user.org).filter(self.authz.scope_q('qc_inspection','view'))
        return self.scope_filter(q)
    def list(self,request):
        class Query(serializers.Serializer):
            dateFrom=serializers.DateField(required=False)
            dateTo=serializers.DateField(required=False)
        s=Query(data=request.query_params);s.is_valid(raise_exception=True);d=s.validated_data;q=self.queryset()
        if d.get('dateFrom'):q=q.filter(inspected_on__gte=d['dateFrom'])
        if d.get('dateTo'):q=q.filter(inspected_on__lte=d['dateTo'])
        if d.get('dateFrom') and d.get('dateTo') and d['dateFrom']>d['dateTo']:raise DomainError('Period end precedes start')
        return page(q,request,lambda o:out(o,self))
    def retrieve(self,request,pk=None):
        i=self.get_object_or_404(self.queryset(),pk);d=out(i,self,True)
        class Compare(serializers.Serializer):
            left=serializers.IntegerField(min_value=0,required=False)
            right=serializers.IntegerField(min_value=0,required=False)
        s=Compare(data=request.query_params);s.is_valid(raise_exception=True);p=s.validated_data;versions=d['revisions']
        if not versions:return Response({**d,'comparison':[]})
        left=next((r for r in versions if r['revision']==p.get('left',versions[0]['revision'])),None);right=next((r for r in versions if r['revision']==p.get('right',versions[-1]['revision'])),None)
        if not left or not right:raise Http404
        a={r['itemId']:r for r in left['snapshot']['responses']};b={r['itemId']:r for r in right['snapshot']['responses']}
        comparison=[{'itemId':k,'left':a.get(k),'right':b.get(k),'changed':a.get(k)!=b.get(k)} for k in sorted(set(a)|set(b))]
        return Response({**d,'leftRevision':left['revision'],'rightRevision':right['revision'],'comparison':comparison,'leftSignature':{'reviewedBy':left['reviewedBy'],'reviewedAt':left['reviewedAt'],'decision':left['decision']},'rightSignature':{'reviewedBy':right['reviewedBy'],'reviewedAt':right['reviewedAt'],'decision':right['decision']}})
    @action(detail=True,methods=['get'],url_path='export')
    def export(self,request,pk=None):
        if not any(r==self.resource and a=='export' for _,r,a in self.authz.grants):raise Forbidden('Version report export is not permitted')
        d=self.retrieve(request,pk).data;i=self.get_object_or_404(self.queryset(),pk);svc.need(self.authz,i,'export')
        response=HttpResponse(content_type='text/csv; charset=utf-8');response['Content-Disposition']='attachment; filename="quality-versions.csv"';response.write('\ufeff');writer=csv.writer(response)
        writer.writerow(['Inspection','Left revision','Right revision','Stable item','Changed','Original left question / outcome','Original right question / outcome','Left photo checksums','Right photo checksums'])
        for r in d['comparison']:
            cells=[d['documentNo'],d['leftRevision'],d['rightRevision'],r['itemId'],r['changed']]
            for side in ['left','right']:cells.append(f"{(r[side] or {}).get('question','')} / {(r[side] or {}).get('outcome','')}")
            for side in ['left','right']:cells.append('; '.join(p['checksum'] for p in (r[side] or {}).get('photos',[])))
            writer.writerow(["'"+str(v) if str(v).lstrip().startswith(('=','+','-','@')) else v for v in cells])
        return response
