"""Scoped snag API and source-matched exports; no external-party broad reads."""
import csv,json
from datetime import timedelta
from django.db import transaction
from django.http import Http404,HttpResponse
from django.utils import timezone
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from core.models import Project,Site
from core.services import DomainError,Forbidden,check_version,bump,audit,emit
from projects.models import WbsNode
from contracts.models import WorkOrder
from files.models import FileObject
from workflow import engine
from . import services as svc
from .models import Snag,SnagWaiver,SEVERITIES,CATEGORIES

class SnagIn(serializers.Serializer):
    projectId=serializers.UUIDField()
    clientDraftId=serializers.UUIDField(source='client_draft_id')
    siteId=serializers.UUIDField(source='site_id',required=False,allow_null=True)
    wbsId=serializers.UUIDField(source='wbs_id',required=False,allow_null=True)
    woId=serializers.UUIDField(source='wo_id',required=False,allow_null=True)
    summary=serializers.CharField(max_length=300)
    description=serializers.CharField(required=False,allow_blank=True,default='')
    location=serializers.CharField(max_length=300)
    category=serializers.ChoiceField(choices=CATEGORIES,default='workmanship')
    severity=serializers.ChoiceField(choices=SEVERITIES,default='major')
    blocking=serializers.BooleanField(default=True)
    capturedAt=serializers.DateTimeField(source='captured_at')
    latitude=serializers.DecimalField(max_digits=9,decimal_places=6,required=False,allow_null=True)
    longitude=serializers.DecimalField(max_digits=9,decimal_places=6,required=False,allow_null=True)
    expectedVersion=serializers.IntegerField(min_value=1,required=False)

class EscalationIn(serializers.Serializer):
    afterHours=serializers.IntegerField(min_value=0,max_value=8760)
    roles=serializers.ListField(child=serializers.ChoiceField(choices=['PROJECT_MANAGER','QA_LEAD','MANAGEMENT_VIEWER']),allow_empty=False)

class AssignmentIn(serializers.Serializer):
    expectedVersion=serializers.IntegerField(min_value=1)
    assigneeId=serializers.UUIDField()
    verifierId=serializers.UUIDField()
    dueAt=serializers.DateTimeField()
    watchers=serializers.ListField(child=serializers.UUIDField(),default=list)
    note=serializers.CharField(max_length=2000)
    escalationStages=EscalationIn(many=True,allow_empty=False,required=False)

class ActionIn(serializers.Serializer):
    expectedVersion=serializers.IntegerField(min_value=1)
    action=serializers.ChoiceField(choices=['submit','acknowledge','start','progress','ready','verify','reopen'])
    note=serializers.CharField(max_length=4000,required=False,allow_blank=True,default='')
    photoIds=serializers.ListField(child=serializers.UUIDField(),required=False,default=list)
    resolutionSteps=serializers.CharField(max_length=4000,required=False,allow_blank=True,default='')

def actions(s,view):
    u=view.request.user;az=view.authz;out=[]
    if s.status=='draft' and s.created_by_id==u.pk and az.can(s.RESOURCE,'submit',s).allowed:out.append('submit')
    if s.assignee_id==u.pk and az.can(s.RESOURCE,'work',s).allowed:
        if s.status=='assigned':out+=['start'] if s.acknowledged_at else ['acknowledge']
        if s.status=='in_progress':out+=['progress','ready']
    if s.verifier_id==u.pk and u.pk not in [s.assignee_id,s.created_by_id] and az.can(s.RESOURCE,'verify',s).allowed:
        if s.status=='ready_verification' and engine.eligible_task(s,u,az)[0]:out+=['verify','reopen']
        if s.status in ['closed','waived']:out+=['reopen']
    return out

def out(s,view,detail=False):
    can=lambda a:view.authz.can(s.RESOURCE,a,s).allowed
    d={'id':str(s.pk),'documentNo':s.document_no,'status':s.status,'version':s.version,'entityId':str(s.entity_id),'projectId':str(s.project_id),
       'siteId':str(s.site_id) if s.site_id else None,'site':s.site.name if s.site_id else None,'wbsId':str(s.wbs_id) if s.wbs_id else None,'wbs':f'{s.wbs.code} · {s.wbs.name}' if s.wbs_id else None,
       'woId':str(s.wo_id) if s.wo_id else None,'workOrder':s.wo.document_no if s.wo_id else None,'summary':s.summary,'location':s.location,'category':s.category,'severity':s.severity,'blocking':s.blocking,
       'assigneeId':str(s.assignee_id) if s.assignee_id else None,'assignee':svc.who(s.assignee) if s.assignee_id else None,'verifierId':str(s.verifier_id) if s.verifier_id else None,'verifier':svc.who(s.verifier) if s.verifier_id else None,
       'dueAt':s.due_at,'originalDueAt':s.original_due_at,'createdAt':s.created_at,'submittedAt':s.submitted_at,'acknowledgedAt':s.acknowledged_at,'closedAt':s.closed_at,
       'overdue':bool(s.due_at and s.due_at<timezone.now() and s.status in svc.ACTIVE),'sourceType':s.source_type,'sourceId':str(s.source_id) if s.source_id else None,
       'permissions':{'edit':s.status=='draft' and s.created_by_id==view.request.user.pk and can('edit_draft'),'upload':svc.can_write_evidence(view.request.user,s),
                      'assign':s.status in ['open','assigned','in_progress'] and can('assign'),'waiver':s.status in svc.ACTIVE and view.authz.can('quality_snag_waiver','create_draft',s).allowed,'export':can('export')},
       'permittedTransitions':actions(s,view)}
    if detail:
        d.update({'description':s.description,'capturedAt':s.captured_at,'latitude':str(s.latitude) if s.latitude is not None else None,'longitude':str(s.longitude) if s.longitude is not None else None,
                  'watchers':s.watchers,'assignmentCycle':s.assignment_cycle,'escalationStages':s.escalation_stages,'resolution':s.resolution,'requiredSteps':s.required_steps,'initialEvidence':s.initial_evidence,'fixEvidence':s.fix_evidence,'history':s.history,
                  'source':s.source_snapshot,'approvals':engine.history(s),'createdBy':svc.who(s.created_by),
                  'notices':[{'id':str(n.pk),'trigger':n.trigger,'stage':n.stage,'recipient':svc.who(n.recipient),'deliveryState':n.delivery_state,'queuedAt':n.queued_at,'deliveredAt':n.delivered_at,'error':n.error} for n in s.notices.select_related('recipient').order_by('queued_at')],
                  'waivers':[waiver_out(v,view) for v in s.waivers.select_related('snag').order_by('-created_at')],
                  'company':{'name':s.entity.name,'address':s.entity.address,'city':s.entity.city,'state':s.entity.state,'gstin':s.entity.gstin,'pan':s.entity.pan}})
    return d

def waiver_out(v,view):
    az=view.authz;u=view.request.user;acts=[]
    if v.status in ['draft','returned','rejected'] and az.can(v.RESOURCE,'submit',v).allowed:acts.append('submit')
    if v.status=='in_review' and engine.eligible_task(v,u,az)[0] and u.pk not in [v.snag.created_by_id,v.snag.assignee_id,v.created_by_id]:acts+=['approve','return','reject']
    return {'id':str(v.pk),'documentNo':v.document_no,'status':v.status,'version':v.version,'entityId':str(v.entity_id),'projectId':str(v.project_id),'snagId':str(v.snag_id),'snagNo':v.snag.document_no,'summary':v.snag.summary,
            'reason':v.reason,'riskControls':v.risk_controls,'evidence':v.evidence,'snagSnapshot':v.snag_snapshot,'approvedAt':v.approved_at,'approvedBy':svc.who(v.approved_by) if v.approved_by_id else None,
            'approvals':engine.history(v),'permittedTransitions':acts,'permissions':{'edit':v.status in ['draft','returned','rejected'] and v.created_by_id==u.pk and az.can(v.RESOURCE,'edit_draft',v).allowed}}

class SnagViewSet(ScopedViewSetMixin,viewsets.ViewSet):
    resource='quality_snag'
    def qs(self):return Snag.objects.filter(org=self.request.user.org).select_related('entity','project','site','wbs','wo','assignee','verifier','created_by')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def filtered(self,action='view'):
        class Filters(serializers.Serializer):
            entity=serializers.UUIDField(required=False)
            project=serializers.UUIDField(required=False)
            assignee=serializers.UUIDField(required=False)
            status=serializers.ChoiceField(choices=['draft',*svc.ACTIVE,'closed','waived'],required=False)
            severity=serializers.ChoiceField(choices=SEVERITIES,required=False)
            category=serializers.ChoiceField(choices=CATEGORIES,required=False)
        f=Filters(data=self.request.query_params);f.is_valid(raise_exception=True)
        qs=self.scope_filter(self.qs(),action)
        for field in ['status','severity','category']:
            if self.request.query_params.get(field):qs=qs.filter(**{field:self.request.query_params[field]})
        if self.request.query_params.get('assignee'):qs=qs.filter(assignee_id=self.request.query_params['assignee'])
        if self.request.query_params.get('overdue')=='true':qs=qs.filter(status__in=svc.ACTIVE,due_at__lt=timezone.now())
        term=self.request.query_params.get('search','').strip()
        if term:
            from django.db.models import Q
            qs=qs.filter(Q(document_no__icontains=term)|Q(summary__icontains=term)|Q(location__icontains=term)|Q(assignee__username__icontains=term))
        return qs.order_by('-created_at','id')
    def list(self,request):
        return Response({'items':[out(s,self) for s in self.filtered()],'nextCursor':None})
    def retrieve(self,request,pk=None):return Response(out(self._get(pk),self,True))
    @action(detail=False,methods=['get'])
    def choices(self,request):
        class Query(serializers.Serializer):project=serializers.UUIDField()
        q=Query(data=request.query_params);q.is_valid(raise_exception=True)
        p=Project.objects.filter(pk=q.validated_data['project'],org=request.user.org).first()
        if not p or not self.authz.check(self.resource,'view',entity_id=p.entity_id,project_id=p.pk).allowed:raise Http404
        dummy=Snag(org=p.org,entity=p.entity,project=p,created_by=request.user,updated_by=request.user)
        return Response({'sites':[{'id':str(s.pk),'name':s.name} for s in p.sites.filter(is_active=True)],
          'wbs':[{'id':str(w.pk),'label':f'{w.code} · {w.name}'} for w in WbsNode.objects.filter(project=p,is_active=True)],
          'workOrders':[{'id':str(w.pk),'documentNo':w.document_no} for w in WorkOrder.objects.filter(project=p,status='released').filter(self.authz.scope_q('work_order','view'))],
          'assignees':[svc.pick(u) for u in svc.staff(dummy,'work')],
          'verifiers':[svc.pick(u) for u in svc.staff(dummy,'verify')],
          'watchers':[svc.pick(u) for u in svc.staff(dummy)],'severities':SEVERITIES,'categories':CATEGORIES,
          'permissions':{'create':p.status!='closed' and self.authz.can(self.resource,'create_draft',dummy).allowed,'export':self.authz.can(self.resource,'export',dummy).allowed}})
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=SnagIn(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data);pk=d.pop('projectId');d.pop('expectedVersion',None)
        p=Project.objects.filter(pk=pk,org=request.user.org).first()
        if not p or not self.authz.check(self.resource,'create_draft',entity_id=p.entity_id,project_id=p.pk).allowed:raise Http404
        o=svc.create(request.user,self.authz,p,d);return Response(out(o,self,True),status=201)
    def partial_update(self,request,pk=None):
        s=SnagIn(data=request.data,partial=True);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        if any(k in d for k in ['projectId','client_draft_id']):raise DomainError('Project and client draft identity are fixed')
        v=d.pop('expectedVersion',None);o=svc.update(request.user,self.authz,self._get(pk),v,d);return Response(out(o,self,True))
    @action(detail=True,methods=['post'])
    def assign(self,request,pk=None):
        s=AssignmentIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        o=svc.assign(request.user,self.authz,self._get(pk),d['expectedVersion'],d['assigneeId'],d['verifierId'],d['dueAt'],d['watchers'],d['note'],d.get('escalationStages'));return Response(out(o,self,True))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=ActionIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        o=svc.transition(request.user,self.authz,self._get(pk),d['expectedVersion'],d['action'],d['note'],d['photoIds'],d['resolutionSteps']);return Response(out(o,self,True))
    @action(detail=False,methods=['get'],url_path='export')
    def export_register(self,request):return csv_export(self)
    @action(detail=True,methods=['get'],url_path='export')
    def export_record(self,request,pk=None):return csv_export(self,pk)

class WaiverViewSet(ScopedViewSetMixin,viewsets.ViewSet):
    resource='quality_snag_waiver'
    def qs(self):return SnagWaiver.objects.filter(org=self.request.user.org).select_related('snag','approved_by')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):return Response({'items':[waiver_out(v,self) for v in self.scope_filter(self.qs()).order_by('-created_at')],'nextCursor':None})
    def retrieve(self,request,pk=None):return Response(waiver_out(self._get(pk),self))
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        class Body(serializers.Serializer):
            snagId=serializers.UUIDField()
            reason=serializers.CharField(max_length=4000)
            riskControls=serializers.CharField(max_length=4000)
        s=Body(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        ticket=Snag.objects.filter(pk=d['snagId'],org=request.user.org).filter(self.authz.scope_q('quality_snag','view')).first()
        if not ticket:raise Http404
        return Response(waiver_out(svc.waiver_create(request.user,self.authz,ticket,d['reason'],d['riskControls']),self),status=201)
    @transaction.atomic
    def partial_update(self,request,pk=None):
        class Body(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            reason=serializers.CharField(max_length=4000)
            riskControls=serializers.CharField(max_length=4000)
        s=Body(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data;old=self._get(pk);svc.lock_project(old.project)
        v=SnagWaiver.objects.select_for_update().get(pk=old.pk);check_version(v,d['expectedVersion']);svc.need(self.authz,v,'edit_draft')
        if v.status not in ['draft','returned','rejected'] or v.created_by_id!=request.user.pk:raise DomainError('Submitted waiver basis is frozen',code='NOT_EDITABLE',status=409)
        v.reason=d['reason'];v.risk_controls=d['riskControls'];v.save();bump(v,request.user);audit('quality_snag_waiver.update',v,actor=request.user);emit('quality_snag_waiver.updated',f'quality-waiver:{v.pk}:{v.version}',{'id':str(v.pk)})
        return Response(waiver_out(v,self))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        class Body(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            action=serializers.ChoiceField(choices=['submit','approve','return','reject'])
            note=serializers.CharField(max_length=4000,required=False,allow_blank=True,default='')
        s=Body(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        return Response(waiver_out(svc.waiver_transition(request.user,self.authz,self._get(pk),d['expectedVersion'],d['action'],d['note']),self))

def csv_export(view,pk=None):
    rows=[view._get(pk)] if pk else view.filtered('export')
    r=HttpResponse(content_type='text/csv; charset=utf-8');r['Content-Disposition']='attachment; filename="quality-snags.csv"';r.write('\ufeff');w=csv.writer(r)
    keys=['documentNo','summary','location','category','severity','blocking','status','assignee','verifier','dueAt','originalDueAt','resolution','requiredSteps']
    w.writerow(keys+['history','initialEvidence','fixEvidence'])
    for o in rows:
        svc.need(view.authz,o,'export');d=out(o,view,True)
        vals=[d.get(k,'') for k in keys]+[json.dumps(d[k],default=str) for k in ['history','initialEvidence','fixEvidence']]
        w.writerow(["'"+str(v) if str(v).lstrip().startswith(('=','+','-','@','\t','\r')) else str(v) for v in vals])
    return r
