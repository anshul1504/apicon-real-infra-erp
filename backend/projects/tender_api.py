"""Scope and serializer boundary for the govt tender / client agreement register."""
from decimal import Decimal
from django.db import transaction
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from core.models import Project
from procurement.purchase_return_api import page
from workflow import engine
from .models import Tender,ClientAgreement
from . import tenders as svc


class TenderIn(serializers.Serializer):
    projectId=serializers.PrimaryKeyRelatedField(source='project',queryset=Project.objects.all())
    nitNo=serializers.CharField(source='nit_no',max_length=100)
    authority=serializers.CharField(max_length=200)
    title=serializers.CharField(max_length=300)
    publicationDate=serializers.DateField(source='publication_date')
    submissionDeadline=serializers.DateTimeField(source='submission_deadline')
    estimatedValue=serializers.DecimalField(source='estimated_value',max_digits=18,decimal_places=2,min_value=Decimal('.01'))
    bidValue=serializers.DecimalField(source='bid_value',max_digits=18,decimal_places=2,min_value=Decimal('.01'))
    completionDays=serializers.IntegerField(source='completion_days',min_value=1,max_value=36500)
    location=serializers.CharField(max_length=300,allow_blank=True,required=False)
    notes=serializers.CharField(max_length=10000,allow_blank=True,required=False)


class AgreementIn(serializers.Serializer):
    loaNo=serializers.CharField(source='loa_no',max_length=100)
    loaDate=serializers.DateField(source='loa_date')
    agreementNo=serializers.CharField(source='agreement_no',max_length=100)
    agreementDate=serializers.DateField(source='agreement_date')
    contractValue=serializers.DecimalField(source='contract_value',max_digits=18,decimal_places=2,min_value=Decimal('.01'))
    commencementDate=serializers.DateField(source='commencement_date')
    completionDate=serializers.DateField(source='completion_date')
    engineer=serializers.CharField(max_length=200,allow_blank=True,required=False)
    variationReason=serializers.CharField(source='variation_reason',max_length=1000,allow_blank=True,required=False)
    notes=serializers.CharField(max_length=10000,allow_blank=True,required=False)


class Decision(serializers.Serializer):
    expectedVersion=serializers.IntegerField(min_value=1)
    action=serializers.ChoiceField(choices=['submit','approve','return','reject','record_bid','won','lost','cancel'])
    note=serializers.CharField(max_length=1000,allow_blank=True,required=False,default='')
    bidReference=serializers.CharField(source='bid_reference',max_length=100,required=False)
    bidSubmittedAt=serializers.DateTimeField(source='bid_submitted_at',required=False)
    resultDate=serializers.DateField(source='result_date',required=False)
    proofFileId=serializers.UUIDField(source='proof_file',required=False)


def output(obj,authz):
    is_tender=isinstance(obj,Tender);schema=TenderIn() if is_tender else AgreementIn()
    out={'id':str(obj.pk),'documentNo':obj.document_no,'status':obj.status,'version':obj.version,'entityId':str(obj.entity_id),
        'projectId':str(obj.project_id),'project':obj.project.code,'currency':'INR','createdAt':obj.created_at,'approvals':engine.history(obj)}
    for name,field in schema.fields.items():
        if name=='projectId':continue
        value=getattr(obj,field.source or name)
        out[name]=f'{value.normalize():f}' if isinstance(value,Decimal) else value
    edit=obj.status in svc.EDITABLE and authz.can(obj.RESOURCE,'edit_draft',obj).allowed
    acts=['submit'] if edit else []
    if is_tender:
        if obj.status in (*svc.EDITABLE,'approved') and authz.can(obj.RESOURCE,'edit_draft',obj).allowed:acts+=['cancel']
        if obj.status=='approved' and authz.can(obj.RESOURCE,'edit_draft',obj).allowed:acts+=['record_bid']
        if obj.status=='bid_submitted' and authz.can(obj.RESOURCE,'edit_draft',obj).allowed:acts+=['won','lost']
        agreement=ClientAgreement.objects.filter(tender=obj).first()
        out.update({'bidReference':obj.bid_reference,'bidSubmittedAt':obj.bid_submitted_at,'resultDate':obj.result_date,'resultNote':obj.result_note,
            'evidence':obj.evidence_snapshot,'agreementId':str(agreement.pk) if agreement and authz.can('client_agreement','view',agreement).allowed else None})
    else:out.update({'tenderId':str(obj.tender_id),'tenderNo':obj.tender.document_no,'authority':obj.tender.authority,'approvedAt':obj.approved_at})
    if obj.status=='in_review' and engine.eligible_task(obj,authz.user,authz)[0]:acts+=['approve','return','reject']
    out['permissions']={'edit':edit,'attachments':authz.can(obj.RESOURCE,'edit_draft',obj).allowed and obj.status in ((*svc.EDITABLE,'approved','bid_submitted') if is_tender else svc.EDITABLE),
        'createAgreement':is_tender and obj.status=='won' and not ClientAgreement.objects.filter(tender=obj).exists() and authz.can('client_agreement','create_draft',obj).allowed}
    out['permittedTransitions']=acts
    return out


class TenderViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    resource='tender'
    def qs(self):return Tender.objects.select_related('project','entity')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):return page(self.scope_filter(self.qs()),request,lambda o:output(o,self.authz))
    def retrieve(self,request,pk=None):return Response(output(self._get(pk),self.authz))
    @transaction.atomic
    def create(self,request):
        response=self._create(request)
        self._get(response.data['id'])  # Re-authorise cached create responses after scope revocation.
        return response
    @idempotent
    def _create(self,request):
        s=TenderIn(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        obj=svc.create(request.user,d.pop('project'),self.authz,**d);return Response(output(obj,self.authz),status=201)
    def partial_update(self,request,pk=None):
        class Patch(TenderIn):expectedVersion=serializers.IntegerField(min_value=1)
        s=Patch(data=request.data,partial=True);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        from core.services import DomainError
        if 'expectedVersion' not in d:raise DomainError('expectedVersion is required')
        obj=self._get(pk)
        if 'project' in d and d.pop('project').pk!=obj.project_id:raise DomainError('Tender project cannot be changed')
        obj=svc.update(request.user,obj,d.pop('expectedVersion'),self.authz,**d);return Response(output(obj,self.authz))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        obj=svc.transition(request.user,self._get(pk),d.pop('action'),d.pop('expectedVersion'),d.pop('note'),self.authz,**d);return Response(output(obj,self.authz))
    @action(detail=True,methods=['post'])
    @transaction.atomic
    def agreement(self,request,pk=None):
        self._get(pk)
        response=self._agreement(request,pk)
        obj=ClientAgreement.objects.get(pk=response.data['id'])
        from django.http import Http404
        if not self.authz.can('client_agreement','view',obj).allowed:raise Http404
        return response
    @idempotent
    def _agreement(self,request,pk=None):
        class In(AgreementIn):expectedVersion=serializers.IntegerField(min_value=1)
        s=In(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        obj=svc.agreement_create(request.user,self._get(pk),d.pop('expectedVersion'),self.authz,**d)
        return Response(output(obj,self.authz),status=201)


class AgreementViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    resource='client_agreement'
    def qs(self):return ClientAgreement.objects.select_related('project','tender')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):return page(self.scope_filter(self.qs()),request,lambda o:output(o,self.authz))
    def retrieve(self,request,pk=None):return Response(output(self._get(pk),self.authz))
    def partial_update(self,request,pk=None):
        class Patch(AgreementIn):expectedVersion=serializers.IntegerField(min_value=1)
        s=Patch(data=request.data,partial=True);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        from core.services import DomainError
        if 'expectedVersion' not in d:raise DomainError('expectedVersion is required')
        obj=svc.agreement_update(request.user,self._get(pk),d.pop('expectedVersion'),self.authz,**d);return Response(output(obj,self.authz))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        obj=svc.agreement_transition(request.user,self._get(pk),d['action'],d['expectedVersion'],d['note'],self.authz);return Response(output(obj,self.authz))
