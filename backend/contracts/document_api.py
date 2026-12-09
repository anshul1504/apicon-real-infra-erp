"""WK-05 published work-order document revisions with explicit external release."""
from django.db import transaction
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from core.services import DomainError,check_version
from procurement.purchase_return_api import page
from .models import ContractDocument,DOC_STAGES
from .execution_api import get_wo,execution_choices
from .common import need,stamp,open_project
from . import work_orders as svc


class DocumentIn(serializers.Serializer):
    woId=serializers.UUIDField()
    stage=serializers.ChoiceField(choices=DOC_STAGES)
    title=serializers.CharField(max_length=200)
    reference=serializers.CharField(max_length=120,required=False,allow_blank=True)
    releaseToContractor=serializers.BooleanField(source='release_to_contractor',default=False)
    linkedType=serializers.ChoiceField(source='linked_type',choices=['','measurement','contractor_bill','completion_certificate'],required=False,allow_blank=True)
    linkedId=serializers.UUIDField(source='linked_id',required=False,allow_null=True)
    expectedVersion=serializers.IntegerField(min_value=1,required=False)


class DocumentAction(serializers.Serializer):
    expectedVersion=serializers.IntegerField(min_value=1)
    action=serializers.ChoiceField(choices=['publish','revise','withdraw','release'])
    note=serializers.CharField(max_length=2000,required=False,allow_blank=True,default='')
    releaseToContractor=serializers.BooleanField(required=False)


def out(d,view,detail=False):
    external=bool(view.request.user.party_id)
    can=lambda a:not external and view.authz.can(d.RESOURCE,a,d).allowed
    row={'id':str(d.pk),'documentNo':d.document_no,'title':d.title,'stage':d.stage,'reference':d.reference,'status':d.status,'revision':d.revision,'version':d.version,
         'woId':str(d.wo_id),'workOrder':d.wo.document_no,'contractor':d.wo.vendor.legal_name,'projectId':str(d.project_id),'entityId':str(d.entity_id),
         'releaseToContractor':d.release_to_contractor,'publishedAt':d.published_at,'createdAt':d.created_at}
    if detail:
        acts=[]
        if can('publish'):
            if d.status=='draft':acts.append('publish')
            if d.status in ['draft','published']:acts.append('withdraw')
            if d.status=='published':acts.append('release')
        if d.status=='published' and can('edit_draft'):acts.append('revise')
        row.update({'publishedFiles':d.published_files,'history':[] if external else d.history,'linkedType':'' if external else d.linked_type,
                    'linkedId':None if external or not d.linked_id else str(d.linked_id),'permissions':{'edit':d.status=='draft' and can('edit_draft')},'permittedTransitions':acts})
    return row


class DocumentViewSet(ScopedViewSetMixin,viewsets.ViewSet):
    resource='contract_document'
    def qs(self):return ContractDocument.objects.filter(org=self.request.user.org).select_related('wo__vendor')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):return page(self.scope_filter(self.qs()),request,lambda d:out(d,self))
    def retrieve(self,request,pk=None):return Response(out(self._get(pk),self,True))
    @action(detail=False,methods=['get'],url_path='export')
    def export_register(self,request):return document_export(self)
    @action(detail=True,methods=['get'],url_path='export')
    def export_record(self,request,pk=None):return document_export(self,pk)
    @action(detail=False,methods=['get'])
    def choices(self,request):
        r=execution_choices(self);r.data['stages']=DOC_STAGES;return r
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=DocumentIn(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        doc=svc.doc_create(request.user,self.authz,get_wo(self,d.pop('woId')),d)
        return Response(out(doc,self,True),status=201)
    @transaction.atomic
    def partial_update(self,request,pk=None):
        s=DocumentIn(data=request.data,partial=True);s.is_valid(raise_exception=True);data=dict(s.validated_data)
        if 'expectedVersion' not in data:raise serializers.ValidationError({'expectedVersion':['Required']})
        current=self._get(pk);open_project(current.project)
        from .models import WorkOrder
        WorkOrder.objects.select_for_update().get(pk=current.wo_id)
        doc=ContractDocument.objects.select_for_update().get(pk=current.pk);check_version(doc,data.pop('expectedVersion'));need(self.authz,doc,'edit_draft')
        if doc.status!='draft':raise DomainError('Revise published documents before changing metadata',code='NOT_EDITABLE',status=409)
        if 'woId' in data:raise serializers.ValidationError({'woId':['Work order is fixed']})
        for k,v in data.items():setattr(doc,k,v)
        if doc.linked_type:svc._check_link(doc)
        elif doc.linked_id:raise DomainError('Select the linked transaction type')
        stamp(doc,request.user,'update');return Response(out(doc,self,True))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=DocumentAction(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        doc=svc.doc_transition(request.user,self.authz,self._get(pk),d['action'],d['expectedVersion'],d['note'],d.get('releaseToContractor'))
        return Response(out(doc,self,True))


def document_export(view,pk=None):
    import csv
    from django.http import HttpResponse
    from core.services import Forbidden
    if not any(r==view.resource and a=='export' for _,r,a in view.authz.grants):raise Forbidden('Not permitted to export contract documents')
    rows=[view._get(pk)] if pk else view.scope_filter(view.qs()).filter(view.authz.scope_q(view.resource,'export')).order_by('document_no')
    response=HttpResponse(content_type='text/csv; charset=utf-8');response['Content-Disposition']='attachment; filename="contract-documents.csv"';response.write('\ufeff');w=csv.writer(response)
    keys=['documentNo','title','stage','reference','workOrder','contractor','status','revision','releaseToContractor','publishedAt'];w.writerow(keys+['filename','fileRevision','checksum'])
    term=view.request.query_params.get('search','').casefold().strip()
    for doc in rows:
        if not view.authz.can(view.resource,'export',doc).allowed:raise Forbidden('Not permitted to export this document')
        d=out(doc,view,True)
        if term and term not in str(d).casefold():continue
        for f in doc.published_files or [{}]:
            values=[d.get(k,'') for k in keys]+[f.get('filename',''),f.get('revision',''),f.get('checksum','')]
            w.writerow(["'"+str(v) if str(v).lstrip().startswith(('=','+','-','@','\t','\r')) else str(v) for v in values])
    return response
