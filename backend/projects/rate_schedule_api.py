"""Government SOR editions and client BOQ revisions, scoped independently of the shared work library."""
from decimal import Decimal
from django.db import transaction
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from core.models import LegalEntity
from core.services import DomainError
from procurement.purchase_return_api import page
from workflow import engine
from .models import ScheduleOfRates,SorLine,WorkItem,BillOfQuantities,BoqLine,ClientAgreement
from .catalogue_api import Decision,RevisionIn
from . import rate_schedules as svc


class SorLineIn(serializers.Serializer):
    workId=serializers.PrimaryKeyRelatedField(source='work',queryset=WorkItem.objects.all())
    rate=serializers.DecimalField(max_digits=18,decimal_places=4,min_value=Decimal('0'))
    rateBasis=serializers.CharField(source='rate_basis',max_length=1000)


class SorIn(serializers.Serializer):
    entityId=serializers.PrimaryKeyRelatedField(source='entity',queryset=LegalEntity.objects.all())
    editionCode=serializers.CharField(source='edition_code',max_length=80)
    publisher=serializers.CharField(max_length=200)
    region=serializers.CharField(max_length=200)
    effectiveFrom=serializers.DateField(source='effective_from')
    publicationRef=serializers.CharField(source='publication_ref',max_length=200)
    revisionReason=serializers.CharField(source='revision_reason',max_length=1000,required=False,allow_blank=True)
    notes=serializers.CharField(max_length=10000,required=False,allow_blank=True)
    lines=SorLineIn(many=True,allow_empty=False,max_length=1000)


class BoqLineIn(serializers.Serializer):
    code=serializers.CharField(max_length=40)
    description=serializers.CharField(max_length=10000)
    workId=serializers.PrimaryKeyRelatedField(source='work',queryset=WorkItem.objects.all())
    sorLineId=serializers.PrimaryKeyRelatedField(source='sor_line',queryset=SorLine.objects.all(),required=False,allow_null=True)
    qty=serializers.DecimalField(max_digits=18,decimal_places=3,min_value=Decimal('.001'))
    rate=serializers.DecimalField(max_digits=18,decimal_places=4,min_value=Decimal('0'))
    rateBasis=serializers.CharField(source='rate_basis',max_length=1000)


class BoqIn(serializers.Serializer):
    agreementId=serializers.PrimaryKeyRelatedField(source='agreement',queryset=ClientAgreement.objects.all())
    expectedVersion=serializers.IntegerField(min_value=1)
    effectiveDate=serializers.DateField(source='effective_date')
    valueBasis=serializers.CharField(source='value_basis',max_length=1000)
    reconciliationNote=serializers.CharField(source='reconciliation_note',max_length=1000,required=False,allow_blank=True)
    revisionReason=serializers.CharField(source='revision_reason',max_length=1000,required=False,allow_blank=True)
    lines=BoqLineIn(many=True,allow_empty=False,max_length=1000)


def line_out(ln):
    if isinstance(ln,SorLine):return {'id':str(ln.pk),'workId':str(ln.work_id),'rate':f'{ln.rate.normalize():f}','rateBasis':ln.rate_basis,'work':ln.work_snapshot}
    return {'id':str(ln.pk),'code':ln.code,'description':ln.description,'workId':str(ln.work_id),'sorLineId':str(ln.sor_line_id) if ln.sor_line_id else None,
        'qty':f'{ln.qty.normalize():f}','rate':f'{ln.rate.normalize():f}','amount':f'{ln.amount.normalize():f}','rateBasis':ln.rate_basis,'snapshot':ln.snapshot,'uom':ln.snapshot['work']['uom']}


def output(obj,authz,detail=True):
    sor=isinstance(obj,ScheduleOfRates);edit=obj.status in svc.EDITABLE and authz.can(obj.RESOURCE,'edit_draft',obj).allowed
    acts=['submit','cancel'] if edit else []
    if obj.status=='in_review' and engine.eligible_task(obj,authz.user,authz)[0]:acts+=['approve','return','reject']
    if sor and obj.status=='approved' and authz.can(obj.RESOURCE,'archive',obj).allowed:acts+=['archive']
    out={'id':str(obj.pk),'documentNo':obj.document_no,'entityId':str(obj.entity_id),'projectId':str(obj.project_id) if obj.project_id else None,
        'status':obj.status,'version':obj.version,'revision':obj.revision,'revisionReason':obj.revision_reason,'currency':'INR',
        'approvedAt':obj.approved_at,'createdAt':obj.created_at,'permittedTransitions':acts,
        'permissions':{'edit':edit,'revise':obj.status in (('approved','archived') if sor else ('approved',)) and authz.can(obj.RESOURCE,'create_draft',obj).allowed}}
    if sor:out.update({'family':str(obj.family),'editionCode':obj.edition_code,'publisher':obj.publisher,'region':obj.region,'effectiveFrom':obj.effective_from,'publicationRef':obj.publication_ref,'notes':obj.notes})
    else:out.update({'agreementId':str(obj.agreement_id),'agreementNo':obj.agreement.agreement_no,'contractValue':f'{obj.agreement.contract_value.normalize():f}',
        'project':obj.project.code,'effectiveDate':obj.effective_date,'valueBasis':obj.value_basis,'reconciliationNote':obj.reconciliation_note,'total':f'{obj.total.normalize():f}'})
    if detail:
        out['lines']=[line_out(ln) for ln in obj.lines.order_by('pk')];out['approvals']=engine.history(obj)
        history=ScheduleOfRates.objects.filter(family=obj.family) if sor else BillOfQuantities.objects.filter(agreement_id=obj.agreement_id)
        history=history.filter(authz.scope_q(obj.RESOURCE,'view'))
        open_q=ScheduleOfRates.objects.filter(family=obj.family) if sor else BillOfQuantities.objects.filter(agreement_id=obj.agreement_id)
        out['permissions']['revise']=out['permissions']['revise'] and not open_q.filter(status__in=['draft','returned','in_review']).exists() and not open_q.filter(revision__gt=obj.revision,status__in=['approved','archived','superseded']).exists()
        out['history']=[{'id':str(h.pk),'documentNo':h.document_no,'revision':h.revision,'status':h.status,'approvedAt':h.approved_at} for h in history.order_by('revision')]
    else:out['lineCount']=obj.lines.count()
    return out


class RateDocumentViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    model=None;input_schema=None;sor=False
    def qs(self):return self.model.objects.all() if self.sor else self.model.objects.select_related('agreement','project')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):return page(self.scope_filter(self.qs()),request,lambda o:output(o,self.authz,False))
    def retrieve(self,request,pk=None):return Response(output(self._get(pk),self.authz))
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=self.input_schema(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        if self.sor:obj=svc.sor_create(request.user,d.pop('entity'),authz=self.authz,**d)
        else:obj=svc.boq_create(request.user,d.pop('agreement'),d.pop('expectedVersion'),authz=self.authz,**d)
        return Response(output(obj,self.authz),status=201)
    def partial_update(self,request,pk=None):
        # Make required expectedVersion explicit even for partial updates.
        version=serializers.IntegerField(min_value=1).run_validation(request.data.get('expectedVersion'))
        s=self.input_schema(data=request.data,partial=True);s.is_valid(raise_exception=True);d=dict(s.validated_data);d.pop('expectedVersion',None);obj=self._get(pk)
        if self.sor:
            if 'entity' in d and d.pop('entity').pk!=obj.entity_id:raise DomainError('SOR entity is fixed')
            saved=svc.sor_update(request.user,obj,version,authz=self.authz,**d)
        else:
            if 'agreement' in d and d.pop('agreement').pk!=obj.agreement_id:raise DomainError('BOQ agreement is fixed')
            saved=svc.boq_update(request.user,obj,version,authz=self.authz,**d)
        return Response(output(saved,self.authz))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        fn=svc.sor_transition if self.sor else svc.boq_transition
        return Response(output(fn(request.user,self._get(pk),d['action'],d['expectedVersion'],d['note'],self.authz),self.authz))
    @action(detail=True,methods=['post'])
    @transaction.atomic
    def revise(self,request,pk=None):
        self._get(pk);r=self._revise(request,pk);self._get(r.data['id']);return r
    @idempotent
    def _revise(self,request,pk=None):
        s=RevisionIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        fn=svc.sor_revise if self.sor else svc.boq_revise
        return Response(output(fn(request.user,self._get(pk),d['expectedVersion'],reason=d['reason'],authz=self.authz),self.authz),status=201)
    @action(detail=False,methods=['get'])
    def sources(self,request):
        agreements=ClientAgreement.objects.filter(self.authz.scope_q('client_boq','view'),self.authz.scope_q('client_agreement','view'),status='approved').select_related('project')
        if request.query_params.get('entity'):agreements=agreements.filter(entity_id=request.query_params['entity'])
        if request.query_params.get('project'):agreements=agreements.filter(project_id=request.query_params['project'])
        entities=[e for e in LegalEntity.objects.filter(org=request.user.org,is_active=True) if self.authz.check(self.resource,'view',entity_id=e.pk).allowed]
        ids=[e.pk for e in entities]
        if request.query_params.get('entity'):ids=[i for i in ids if str(i)==request.query_params['entity']]
        works=WorkItem.objects.filter(self.authz.scope_q('work_catalogue','view'),entity_id__in=ids,status='approved',category__status='active').select_related('uom','category','parent')
        from .work_catalogue import work_snapshot
        rates=SorLine.objects.filter(self.authz.scope_q('schedule_of_rates','view',entity_field='sor__entity_id',project_field='sor__project_id',site_field='sor__site_id',owner_field='sor__created_by_id'),sor__entity_id__in=ids,sor__status__in=['approved','superseded']).select_related('sor')
        return Response({'entities':[{'id':str(e.pk),'code':e.code,'name':e.name,'canCreate':self.authz.check(self.resource,'create_draft',entity_id=e.pk).allowed} for e in entities],
            'works':[work_snapshot(w) for w in works],
            'agreements':[{'id':str(a.pk),'version':a.version,'projectId':str(a.project_id),'entityId':str(a.entity_id),'project':a.project.code,'agreementNo':a.agreement_no,
                'documentNo':a.document_no,'contractValue':f'{a.contract_value.normalize():f}','agreementDate':a.agreement_date} for a in agreements],
            'rates':[{'id':str(r.pk),'workId':str(r.work_id),'workFamily':r.work_snapshot['family'],'work':r.work_snapshot,'entityId':str(r.sor.entity_id),
                'edition':r.sor.edition_code,'documentNo':r.sor.document_no,'revision':r.sor.revision,'status':r.sor.status,'effectiveFrom':r.sor.effective_from,
                'rate':f'{r.rate.normalize():f}','rateBasis':r.rate_basis} for r in rates]})


class SorViewSet(RateDocumentViewSet):
    model=ScheduleOfRates;input_schema=SorIn;sor=True;resource='schedule_of_rates';project_field=''


class BoqViewSet(RateDocumentViewSet):
    model=BillOfQuantities;input_schema=BoqIn;resource='client_boq'
