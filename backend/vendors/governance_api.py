"""VN-02/03/05/06 and government debarment: scoped APIs and identical-filter exports."""
import csv,json
from decimal import Decimal
from django.db import transaction
from django.http import Http404,HttpResponse
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from core.models import LegalEntity,Project
from core.services import Forbidden,business_date
from iam.authz import Authz
from procurement.purchase_return_api import page
from workflow import engine
from . import governance as svc,intelligence as intel
from .models import Vendor,VendorAssessmentTemplate,VendorDebarment,VendorDocumentAlert
from .eligibility import DOCUMENT_TYPES,blockers


class Criterion(serializers.Serializer):
    key=serializers.RegexField(r'^[a-z][a-z0-9_]{0,39}$')
    label=serializers.CharField(max_length=200)
    basis=serializers.ChoiceField(choices=sorted(svc.BASIS))
    weight=serializers.DecimalField(max_digits=5,decimal_places=2,min_value=Decimal(1),max_value=Decimal(100))
class Rule(serializers.Serializer):
    documentType=serializers.ChoiceField(choices=list(DOCUMENT_TYPES))
    vendorTypes=serializers.ListField(child=serializers.ChoiceField(choices=Vendor.Type.values),allow_empty=False)
    expiryRequired=serializers.BooleanField(default=True)
class Score(serializers.Serializer):
    key=serializers.CharField(max_length=40)
    score=serializers.DecimalField(max_digits=5,decimal_places=2,min_value=Decimal(0),max_value=Decimal(100),required=False,allow_null=True)
    comment=serializers.CharField(max_length=2000,required=False,allow_blank=True,default='')
class Input(serializers.Serializer):
    entityId=serializers.UUIDField(required=False)
    projectId=serializers.UUIDField(required=False)
    vendorId=serializers.UUIDField(required=False)
    supersedesId=serializers.UUIDField(source='supersedes_id',required=False)
    title=serializers.CharField(max_length=200,required=False)
    rules=Rule(many=True,required=False)
    criteria=Criterion(many=True,required=False)
    reassessAfterDays=serializers.IntegerField(source='reassess_after_days',min_value=1,max_value=3650,required=False)
    documentType=serializers.ChoiceField(source='document_type',choices=list(DOCUMENT_TYPES),required=False)
    reference=serializers.CharField(max_length=200,required=False)
    validFrom=serializers.DateField(source='valid_from',required=False)
    expiresOn=serializers.DateField(source='expires_on',required=False,allow_null=True)
    revisionReason=serializers.CharField(source='revision_reason',max_length=1000,required=False,allow_blank=True)
    templateId=serializers.UUIDField(required=False)
    periodFrom=serializers.DateField(source='period_from',required=False)
    periodTo=serializers.DateField(source='period_to',required=False)
    scores=Score(many=True,required=False)
    comments=serializers.CharField(max_length=8000,required=False,allow_blank=True)
    authority=serializers.CharField(max_length=200,required=False)
    reason=serializers.CharField(max_length=2000,required=False)
    startsOn=serializers.DateField(source='starts_on',required=False)
    endsOn=serializers.DateField(source='ends_on',required=False,allow_null=True)
    debarmentId=serializers.UUIDField(required=False)
    expectedVersion=serializers.IntegerField(min_value=1,required=False)
class Decision(serializers.Serializer):
    expectedVersion=serializers.IntegerField(min_value=1)
    action=serializers.ChoiceField(choices=['submit','approve','return','reject','cancel'])
    note=serializers.CharField(max_length=2000,required=False,allow_blank=True,default='')

REQUIRED={'policies':{'title','rules'},'documents':{'vendorId','document_type','reference','valid_from'},'templates':{'title','criteria'},'assessments':{'projectId','vendorId','templateId','period_from','period_to','scores'},'debarments':{'vendorId','authority','reference','reason','starts_on'},'revocations':{'debarmentId','reference','reason'}}
FIELDS={k:v|REQUIRED[k]|{'supersedes_id'} for k,v in svc.FIELDS.items()}
ALIASES={'document_type':'documentType','valid_from':'validFrom','expires_on':'expiresOn','revision_reason':'revisionReason','reassess_after_days':'reassessAfterDays','period_from':'periodFrom','period_to':'periodTo','starts_on':'startsOn','ends_on':'endsOn'}
def serial(value):return json.loads(json.dumps(value,default=str))
def who(u):return u.get_full_name() or u.username

def output(o,view,full=False):
    kind=view.kind
    d={'id':str(o.pk),'documentNo':o.document_no,'status':o.status,'version':o.version,'entityId':str(o.entity_id),'entity':o.entity.name,'company':{'name':o.entity.name,'address':o.entity.address,'city':o.entity.city,'state':o.entity.state,'pincode':o.entity.pincode,'gstin':o.entity.gstin,'pan':o.entity.pan},'projectId':str(o.project_id) if o.project_id else None,'project':o.project.code if o.project_id else None,'createdAt':o.created_at,'createdBy':who(o.created_by),'approvedAt':o.approved_at,
       'permissions':{'edit':o.status in svc.EDITABLE and view.authz.can(o.RESOURCE,'edit_draft',o).allowed,'export':view.authz.can(o.RESOURCE,'export',o).allowed}}
    for f in svc.FIELDS[kind]:
        value=getattr(o,f)
        d[ALIASES.get(f,f)]=intel.q(value) if f=='weighted_score' else value
    if hasattr(o,'vendor_id'):d.update({'vendorId':str(o.vendor_id),'vendor':o.vendor.legal_name,'vendorInfo':{'name':o.vendor.legal_name,'address':o.vendor.address,'city':o.vendor.city,'state':o.vendor.state,'gstin':o.vendor.gstin,'pan':o.vendor.pan}})
    if kind in ['documents','templates']:d.update({'revision':o.revision,'supersedesId':str(o.supersedes_id) if o.supersedes_id else None})
    if kind=='documents':d.update({'documentType':o.document_type,'file':o.file_snapshot,'daysRemaining':(o.expires_on-business_date()).days if o.expires_on else None,'validNow':o.status=='approved' and o.valid_from<=business_date() and (not o.expires_on or o.expires_on>=business_date())})
    if kind=='assessments':d.update({'templateId':str(o.template_id),'template':o.template_snapshot or {'title':o.template.title,'revision':o.template.revision,'criteria':o.template.criteria},'weightedScore':intel.q(o.weighted_score),'reassessmentDue':o.reassessment_due,'assessedBy':who(o.assessed_by)})
    if kind=='debarments':d.update({'revokedAt':o.revoked_at,'revocationRef':o.revocation_ref,'revocationReason':o.revocation_reason,'activeNow':o.status=='approved' and not o.revoked_at and o.starts_on<=business_date() and (not o.ends_on or o.ends_on>=business_date())})
    if kind=='revocations':d.update({'debarmentId':str(o.debarment_id),'vendorId':str(o.debarment.vendor_id),'vendor':o.debarment.vendor.legal_name})
    if full:
        acts=[]
        if o.status in svc.EDITABLE and view.authz.can(o.RESOURCE,'submit',o).allowed:acts=['submit','cancel']
        if o.status=='in_review' and engine.eligible_task(o,view.request.user,view.authz)[0]:acts=['approve','return','reject']
        d.update({'permittedTransitions':acts,'approvals':engine.history(o)})
        if kind=='assessments':d['evidence']=o.evidence_snapshot
        if kind=='documents':d['history']=[{'id':str(p.pk),'documentNo':p.document_no,'revision':p.revision,'status':p.status,'validFrom':p.valid_from,'expiresOn':p.expires_on,'file':p.file_snapshot} for p in type(o).objects.filter(vendor=o.vendor,document_type=o.document_type).order_by('-revision','-created_at')]
    return d


class GovernanceViewSet(ScopedViewSetMixin,viewsets.ViewSet):
    kind=''
    def qs(self):return svc.MODELS[self.kind].objects.filter(org=self.request.user.org).select_related('entity','project','created_by')
    @property
    def resource(self):return svc.MODELS[self.kind].RESOURCE
    def rows(self):
        class Query(serializers.Serializer):
            entity=serializers.UUIDField(required=False)
            project=serializers.UUIDField(required=False)
            vendor=serializers.UUIDField(required=False)
            search=serializers.CharField(max_length=200,required=False,allow_blank=True)
            status=serializers.ChoiceField(choices=['draft','returned','rejected','in_review','approved','superseded','cancelled'],required=False)
        query=Query(data=self.request.query_params);query.is_valid(raise_exception=True)
        qs=self.scope_filter(self.qs());p=self.request.query_params
        if p.get('vendor') and self.kind in ['documents','assessments','debarments']:qs=qs.filter(vendor_id=p['vendor'])
        if p.get('status'):qs=qs.filter(status=p['status'])
        if p.get('search'):
            from django.db.models import Q
            term=p['search'][:200];qs=qs.filter(Q(document_no__icontains=term))
        return qs
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):return page(self.rows(),request,lambda o:output(o,self))
    def retrieve(self,request,pk=None):return Response(output(self._get(pk),self,True))
    @action(detail=False,methods=['get'])
    def choices(self,request):
        class Query(serializers.Serializer):entity=serializers.UUIDField()
        s=Query(data=request.query_params);s.is_valid(raise_exception=True)
        e=LegalEntity.objects.filter(pk=s.validated_data['entity'],org=request.user.org).first()
        if not e or not self.authz.check(self.resource,'view',entity_id=e.pk).allowed:raise Http404
        projects=Project.objects.filter(entity=e).filter(self.authz.scope_q(self.resource,'view',entity_field='entity_id',project_field='pk',site_field=None,owner_field=None))
        return Response({'vendors':[{'id':str(v.pk),'name':v.legal_name,'code':v.document_no,'vendorType':v.vendor_type,'status':v.status} for v in intel.vendor_choices(self.authz,e)],
                         'projects':[{'id':str(p.pk),'code':p.code,'name':p.name} for p in projects],
                         'templates':[{'id':str(t.pk),'title':t.title,'revision':t.revision,'criteria':t.criteria} for t in VendorAssessmentTemplate.objects.filter(entity=e,status='approved').filter(self.authz.scope_q('vendor_assessment_template','view'))],
                         'documentTypes':[{'value':k,'label':v} for k,v in DOCUMENT_TYPES.items()],'vendorTypes':[{'value':k,'label':v} for k,v in Vendor.Type.choices],
                         'permissions':{'create':self.authz.check(self.resource,'create_draft',entity_id=e.pk).allowed,'export':self.authz.check(self.resource,'export',entity_id=e.pk).allowed}})
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=Input(data=request.data);s.is_valid(raise_exception=True);data=dict(s.validated_data)
        missing=REQUIRED[self.kind]-set(data)
        if missing:raise serializers.ValidationError({ALIASES.get(k,k):['Required'] for k in missing})
        if set(data)-FIELDS[self.kind]-{'entityId','projectId'}:raise serializers.ValidationError({'fields':['Unexpected fields for this record']})
        entity_id=data.pop('entityId',None);project_id=data.pop('projectId',None);project=None
        if project_id:
            project=Project.objects.filter(pk=project_id,org=request.user.org).first()
            if not project:raise Http404
            entity_id=project.entity_id
        if data.get('vendorId'):
            vendor=Vendor.objects.filter(pk=data.pop('vendorId'),org=request.user.org).filter(self.authz.scope_q('vendor','view')).first()
            if not vendor:raise Http404
            if entity_id and str(entity_id)!=str(vendor.entity_id):raise serializers.ValidationError({'vendorId':['Entity mismatch']})
            entity_id=vendor.entity_id;data['vendor']=vendor
        if data.get('templateId'):
            template=VendorAssessmentTemplate.objects.filter(pk=data.pop('templateId'),entity_id=entity_id,status='approved').filter(self.authz.scope_q('vendor_assessment_template','view')).first()
            if not template:raise Http404
            data['template']=template
        if data.get('debarmentId'):
            debarment=VendorDebarment.objects.filter(pk=data.pop('debarmentId'),org=request.user.org).filter(self.authz.scope_q('vendor_debarment','view')).first()
            if not debarment:raise Http404
            entity_id=debarment.entity_id;data['debarment']=debarment
        entity=LegalEntity.objects.filter(pk=entity_id,org=request.user.org).first()
        if not entity or not self.authz.check(self.resource,'create_draft',entity_id=entity.pk,project_id=project.pk if project else None).allowed:raise Http404
        # JSON fields contain canonical strings, never binary floats/Decimal adapters.
        for key in ['criteria','rules','scores']:
            if key in data:data[key]=serial(data[key])
        obj=svc.create(request.user,self.authz,self.kind,entity,data,project)
        return Response(output(obj,self,True),status=201)
    def partial_update(self,request,pk=None):
        s=Input(data=request.data);s.is_valid(raise_exception=True);data=dict(s.validated_data);ver=data.pop('expectedVersion',None)
        if ver is None:raise serializers.ValidationError({'expectedVersion':['Required']})
        for key in ['criteria','rules','scores']:
            if key in data:data[key]=serial(data[key])
        o=svc.update(request.user,self.authz,self.kind,self._get(pk),ver,data);return Response(output(o,self,True))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        o=svc.transition(request.user,self.authz,self.kind,self._get(pk),d['expectedVersion'],d['action'],d['note']);return Response(output(o,self,True))
    @action(detail=False,methods=['get'],url_path='export')
    def export_register(self,request):return self.export_rows(self.rows())
    @action(detail=True,methods=['get'],url_path='export')
    def export_record(self,request,pk=None):return self.export_rows([self._get(pk)])
    def export_rows(self,rows):
        if not any(r==self.resource and a=='export' for _,r,a in self.authz.grants):raise Forbidden('Not permitted to export vendor records')
        res=HttpResponse(content_type='text/csv; charset=utf-8');res['Content-Disposition']=f'attachment; filename="vendor-{self.kind}.csv"';res.write('\ufeff');w=csv.writer(res)
        w.writerow(['Document','Vendor','Project','Status','Details'])
        for o in rows:
            if not self.authz.can(self.resource,'export',o).allowed:continue
            d=output(o,self,True);w.writerow([safe(d['documentNo']),safe(d.get('vendor','')),safe(d.get('project','')),safe(d['status']),safe(json.dumps(d,default=str))])
        return res


def safe(v):
    value=str(v or '')
    return "'"+value if value.lstrip().startswith(('=','+','-','@','\t','\r')) else value

class PolicyViewSet(GovernanceViewSet):kind='policies'
class DocumentViewSet(GovernanceViewSet):
    kind='documents'
    @action(detail=False,methods=['get'])
    def alerts(self,request):
        docs=self.scope_filter(self.qs());rows=VendorDocumentAlert.objects.filter(document__in=docs).select_related('document__vendor').order_by('-at')[:200]
        return Response({'items':[{'id':str(a.pk),'documentId':str(a.document_id),'documentNo':a.document.document_no,'vendor':a.document.vendor.legal_name,'on':a.on,'bucket':a.bucket,'snapshot':a.snapshot,'currentlyApplicable':a.document.status=='approved'} for a in rows],'nextCursor':None})

class TemplateViewSet(GovernanceViewSet):kind='templates'
class AssessmentViewSet(GovernanceViewSet):kind='assessments'
class DebarmentViewSet(GovernanceViewSet):kind='debarments'
class RevocationViewSet(GovernanceViewSet):kind='revocations'


class ReportFilter(serializers.Serializer):
    entity=serializers.UUIDField()
    vendor=serializers.UUIDField(required=False)
    project=serializers.UUIDField(required=False)
    dateFrom=serializers.DateField(required=False)
    dateTo=serializers.DateField(required=False)
    category=serializers.UUIDField(required=False)
    vendorType=serializers.ChoiceField(choices=Vendor.Type.values,required=False)
    events=serializers.CharField(required=False,allow_blank=True)


class IntelligenceViewSet(ScopedViewSetMixin,viewsets.ViewSet):
    resource='vendor_history'
    def load(self,request,resource=None,action='view'):
        s=ReportFilter(data=request.query_params);s.is_valid(raise_exception=True);f=s.validated_data
        if f.get('dateFrom') and f.get('dateTo') and f['dateFrom']>f['dateTo']:raise serializers.ValidationError({'dateTo':['Before start']})
        e=LegalEntity.objects.filter(pk=f['entity'],org=request.user.org).first();project=None
        if f.get('project'):project=Project.objects.filter(pk=f['project'],entity=e).first()
        if not e or f.get('project') and not project:raise Http404
        resource=resource or self.resource
        if not self.authz.check(resource,action,entity_id=e.pk,project_id=project.pk if project else None).allowed:raise Http404
        vendors=intel.vendor_choices(self.authz,e,f.get('category'),f.get('vendorType'))
        if f.get('vendor'):vendors=vendors.filter(pk=f['vendor'])
        if f.get('vendor') and not vendors.exists():raise Http404
        return e,project,vendors,f
    def list(self,request):
        e,p,vs,f=self.load(request);rows=[]
        for v in vs:rows.extend(intel.history(self.authz,v,p,f.get('dateFrom'),f.get('dateTo'),f.get('events','').split(',') if f.get('events') else None))
        rows.sort(key=lambda r:(r['date'],r['id']),reverse=True)
        return Response({'company':{'name':e.name,'address':e.address,'city':e.city,'state':e.state,'gstin':e.gstin,'pan':e.pan},'items':rows,'vendors':[{'id':str(v.pk),'name':v.legal_name} for v in vs],'nextCursor':None,'basis':'Only individually readable source documents; finance records require their own finance view grant; payment instrument details never exported','permissions':{'export':self.authz.check(self.resource,'export',entity_id=e.pk,project_id=p.pk if p else None).allowed}})
    @action(detail=False,methods=['get'])
    def analysis(self,request):
        e,p,vs,f=self.load(request,'vendor_analysis');rows=[intel.kpis(self.authz,v,p,f.get('dateFrom'),f.get('dateTo')) for v in vs]
        return Response({'company':{'name':e.name,'address':e.address,'city':e.city,'state':e.state,'gstin':e.gstin,'pan':e.pan},'items':rows,'asOf':str(f.get('dateTo') or business_date()),'periodFrom':f.get('dateFrom'),'projectId':str(p.pk) if p else None,'emptySample':'Unavailable, not zero','permissions':{'export':self.authz.check('vendor_analysis','export',entity_id=e.pk,project_id=p.pk if p else None).allowed}})
    @action(detail=False,methods=['get'])
    def eligibility(self,request):
        e,p,vs,f=self.load(request,'vendor_document');return Response({'items':[{'vendorId':str(v.pk),'vendor':v.legal_name,'eligible':not blockers(v),'blockers':blockers(v)} for v in vs]})
    @action(detail=False,methods=['get'],url_path='export')
    def export_history(self,request):
        e,p,vs,f=self.load(request,action='export');rows=[]
        for v in vs:
            for r in intel.history(self.authz,v,p,f.get('dateFrom'),f.get('dateTo'),f.get('events','').split(',') if f.get('events') else None):rows.append({'vendor':v.legal_name,**r})
        rows.sort(key=lambda r:(r['date'],r['id']),reverse=True);return report_csv(rows,'vendor-history',['vendor','kind','date','documentNo','project','status','description','amount','currency','link'])
    @action(detail=False,methods=['get'],url_path='analysis/export')
    def export_analysis(self,request):
        e,p,vs,f=self.load(request,'vendor_analysis','export');rows=[]
        for v in vs:
            result=intel.kpis(self.authz,v,p,f.get('dateFrom'),f.get('dateTo'))
            for key,m in result['metrics'].items():rows.append({'vendor':v.legal_name,'metric':key,**m,'basis':json.dumps(result['basis']),'exceptions':json.dumps(result['exceptions'])})
        return report_csv(rows,'vendor-analysis',['vendor','metric','value','numerator','denominator','available','basis','exceptions'])


def report_csv(rows,name,keys):
    r=HttpResponse(content_type='text/csv; charset=utf-8');r['Content-Disposition']=f'attachment; filename="{name}.csv"';r.write('\ufeff');w=csv.writer(r);w.writerow(keys)
    for row in rows:w.writerow([safe(row.get(k,'')) for k in keys])
    return r
