"""Scoped EMD/BG/deposit register and independent finance change requests."""
from decimal import Decimal
from django.db import transaction
from django.db.models import F
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from core.services import DomainError
from procurement.purchase_return_api import page
from workflow import engine
from .models import ContractSecurity,SecurityAction,SecurityAlert,Tender,ClientAgreement
from . import securities as svc


class InstrumentIn(serializers.Serializer):
    tenderId=serializers.PrimaryKeyRelatedField(source='tender',queryset=Tender.objects.all())
    agreementId=serializers.PrimaryKeyRelatedField(source='agreement',queryset=ClientAgreement.objects.all(),required=False,allow_null=True)
    kind=serializers.ChoiceField(choices=svc.KINDS)
    form=serializers.ChoiceField(choices=svc.FORMS)
    instrumentNo=serializers.CharField(source='instrument_no',max_length=100)
    bank=serializers.CharField(max_length=200)
    issueDate=serializers.DateField(source='issue_date')
    amount=serializers.DecimalField(max_digits=18,decimal_places=2,min_value=Decimal('.01'))
    expiryDate=serializers.DateField(source='expiry_date',required=False,allow_null=True)
    claimDeadline=serializers.DateField(source='claim_deadline',required=False,allow_null=True)
    returnDueDate=serializers.DateField(source='return_due_date',required=False,allow_null=True)
    custodian=serializers.CharField(max_length=200)
    notes=serializers.CharField(max_length=10000,allow_blank=True,required=False)


class ChangeIn(serializers.Serializer):
    kind=serializers.ChoiceField(choices=['renew','release','invoke'])
    reference=serializers.CharField(max_length=100)
    actionDate=serializers.DateField(source='action_date')
    amount=serializers.DecimalField(max_digits=18,decimal_places=2,min_value=Decimal('0'),default=Decimal('0'))
    expiryDate=serializers.DateField(source='expiry_date',required=False,allow_null=True)
    claimDeadline=serializers.DateField(source='claim_deadline',required=False,allow_null=True)
    returnDueDate=serializers.DateField(source='return_due_date',required=False,allow_null=True)
    reason=serializers.CharField(max_length=1000)


class Decision(serializers.Serializer):
    expectedVersion=serializers.IntegerField(min_value=1)
    action=serializers.ChoiceField(choices=['submit','approve','return','reject','cancel'])
    note=serializers.CharField(max_length=1000,allow_blank=True,required=False,default='')


def output(obj,authz,detail=True):
    is_instrument=isinstance(obj,ContractSecurity);schema=InstrumentIn() if is_instrument else ChangeIn()
    out={'id':str(obj.pk),'documentNo':obj.document_no,'status':obj.status,'version':obj.version,'entityId':str(obj.entity_id),
        'projectId':str(obj.project_id),'project':obj.project.code,'createdAt':obj.created_at,'currency':'INR'}
    for name,f in schema.fields.items():
        if name in ['tenderId','agreementId']:continue
        v=getattr(obj,f.source or name);out[name]=svc.q(v) if isinstance(v,Decimal) else v
    edit=obj.status in svc.EDITABLE and authz.can(obj.RESOURCE,'edit_draft',obj).allowed
    acts=['submit','cancel'] if edit else []
    if obj.status=='in_review' and engine.eligible_task(obj,authz.user,authz)[0]:acts+=['approve','return','reject']
    out.update({'permissions':{'edit':edit},'permittedTransitions':acts})
    if is_instrument:
        out.update({'tenderId':str(obj.tender_id),'tenderNo':obj.tender.document_no,'authority':obj.beneficiary,'agreementId':str(obj.agreement_id) if obj.agreement_id else None,
            'agreementNo':obj.agreement.agreement_no if obj.agreement_id else None,'heldAmount':svc.q(svc.held(obj)),
            'releasedAmount':svc.q(obj.released_amount),'invokedAmount':svc.q(obj.invoked_amount),'deadlines':svc.deadlines(obj)})
        out['permissions']['change']=obj.status=='active' and svc.held(obj)>0 and not obj.changes.filter(status__in=['draft','returned','in_review']).exists() and authz.can('contract_security_action','create_draft',obj).allowed
        if detail:
            out['changes']=[output(c,authz,False) for c in obj.changes.select_related('project').order_by('-created_at') if authz.can(c.RESOURCE,'view',c).allowed]
            out['events']=[{'id':str(e.pk),'kind':e.kind,'at':e.at,'delta':svc.q(e.delta),'snapshot':e.snapshot} for e in obj.events.order_by('at')]
    else:out.update({'instrumentId':str(obj.instrument_id),'instrumentNo':obj.instrument.document_no,'originalReference':obj.instrument.instrument_no,'heldAmount':svc.q(svc.held(obj.instrument))})
    if detail:out['approvals']=engine.history(obj)
    return out


class SecurityViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    resource='contract_security'
    def qs(self):return ContractSecurity.objects.select_related('project','tender','agreement')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):return page(self.scope_filter(self.qs()),request,lambda o:output(o,self.authz,False))
    def retrieve(self,request,pk=None):return Response(output(self._get(pk),self.authz))
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=InstrumentIn(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        obj=svc.create(request.user,d.pop('tender'),self.authz,**d);return Response(output(obj,self.authz),status=201)
    def partial_update(self,request,pk=None):
        class Patch(InstrumentIn):expectedVersion=serializers.IntegerField(min_value=1)
        s=Patch(data=request.data,partial=True);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        if 'expectedVersion' not in d:raise DomainError('expectedVersion is required')
        obj=self._get(pk)
        if 'tender' in d and d.pop('tender').pk!=obj.tender_id:raise DomainError('Instrument tender is fixed')
        return Response(output(svc.update(request.user,obj,d.pop('expectedVersion'),self.authz,**d),self.authz))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        return Response(output(svc.transition(request.user,self._get(pk),d['action'],d['expectedVersion'],d['note'],self.authz),self.authz))
    @action(detail=True,methods=['post'])
    @transaction.atomic
    def changes(self,request,pk=None):
        self._get(pk);r=self._change_create(request,pk)
        obj=SecurityAction.objects.get(pk=r.data['id'])
        from django.http import Http404
        if not self.authz.can(obj.RESOURCE,'view',obj).allowed:raise Http404
        return r
    @idempotent
    def _change_create(self,request,pk=None):
        class In(ChangeIn):expectedVersion=serializers.IntegerField(min_value=1)
        s=In(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        obj=svc.action_create(request.user,self._get(pk),d.pop('expectedVersion'),self.authz,**d)
        return Response(output(obj,self.authz),status=201)
    @action(detail=False,methods=['get'])
    def sources(self,request):
        tenders=Tender.objects.filter(self.authz.scope_q(self.resource,'view')).select_related('project')
        if request.query_params.get('entity'):tenders=tenders.filter(entity_id=request.query_params['entity'])
        if request.query_params.get('project'):tenders=tenders.filter(project_id=request.query_params['project'])
        rows=list(tenders.order_by('-created_at')[:500]);ids=[t.pk for t in rows]
        agreements=ClientAgreement.objects.filter(tender_id__in=ids,status='approved')
        return Response({'tenders':[{'id':str(t.pk),'documentNo':t.document_no,'authority':t.authority,'title':t.title,'projectId':str(t.project_id),'entityId':str(t.entity_id)} for t in rows],
            'agreements':[{'id':str(a.pk),'tenderId':str(a.tender_id),'documentNo':a.document_no,'agreementNo':a.agreement_no} for a in agreements],
            'truncated':tenders.count()>500})
    @action(detail=False,methods=['get'])
    def alerts(self,request):
        qs=SecurityAlert.objects.filter(self.authz.scope_q(self.resource,'view',entity_field='instrument__entity_id',project_field='instrument__project_id',site_field='instrument__site_id',owner_field='instrument__created_by_id')).select_related('instrument__project')
        if request.query_params.get('entity'):qs=qs.filter(instrument__entity_id=request.query_params['entity'])
        if request.query_params.get('project'):qs=qs.filter(instrument__project_id=request.query_params['project'])
        def row(a):
            due=svc.deadlines(a.instrument);current=any(d['kind']==a.kind and d['date']==str(a.deadline) and d['level']==a.level for d in due)
            return {'id':str(a.pk),'instrumentId':str(a.instrument_id),'documentNo':a.instrument.document_no,'reference':a.instrument.instrument_no,
                'kind':a.kind,'deadline':a.deadline,'asOf':a.as_of,'level':a.level,'exposureAtAlert':svc.q(a.exposure),'current':current,'at':a.at}
        return page(qs.annotate(created_at=F('at')),request,row)


class SecurityActionViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    resource='contract_security_action'
    def qs(self):return SecurityAction.objects.select_related('instrument','project')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):return page(self.scope_filter(self.qs()),request,lambda o:output(o,self.authz,False))
    def retrieve(self,request,pk=None):return Response(output(self._get(pk),self.authz))
    def partial_update(self,request,pk=None):
        class Patch(ChangeIn):expectedVersion=serializers.IntegerField(min_value=1)
        s=Patch(data=request.data,partial=True);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        if 'expectedVersion' not in d:raise DomainError('expectedVersion is required')
        return Response(output(svc.action_update(request.user,self._get(pk),d.pop('expectedVersion'),self.authz,**d),self.authz))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        return Response(output(svc.action_transition(request.user,self._get(pk),d['action'],d['expectedVersion'],d['note'],self.authz),self.authz))
