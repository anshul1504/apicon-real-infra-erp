"""WK-04 scoped completion certificates, punch items and independent waivers."""
from django.db import transaction
from django.http import Http404
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from procurement.purchase_return_api import page
from workflow import engine
from . import certificates as svc
from .common import transitions,EDITABLE
from .models import CompletionCertificate,WorkOrderSnag,SnagWaiver
from .execution_api import get_wo,execution_choices
from .wo_api import Decision,q


class CheckIn(serializers.Serializer):
    item=serializers.CharField(max_length=300)
    passed=serializers.BooleanField()
    evidenceRef=serializers.CharField(max_length=500)


class CertificateIn(serializers.Serializer):
    woId=serializers.UUIDField()
    kind=serializers.ChoiceField(choices=['partial','final'])
    certifiedOn=serializers.DateField(source='certified_on')
    remarks=serializers.CharField(max_length=4000,required=False,allow_blank=True,default='')
    checklist=CheckIn(many=True,allow_empty=False)
    expectedVersion=serializers.IntegerField(min_value=1,required=False)


class SnagIn(serializers.Serializer):
    woId=serializers.UUIDField()
    lineId=serializers.UUIDField(required=False,allow_null=True)
    description=serializers.CharField(max_length=1000)
    location=serializers.CharField(max_length=200,required=False,allow_blank=True,default='')
    blocking=serializers.BooleanField(default=True)


class WaiverIn(serializers.Serializer):
    snagId=serializers.UUIDField()
    reason=serializers.CharField(max_length=2000)


def cert_out(c,view,detail=False):
    out={'id':str(c.pk),'documentNo':c.document_no,'woId':str(c.wo_id),'workOrder':c.wo.document_no,'contractor':c.wo.vendor.legal_name,
         'projectId':str(c.project_id),'entityId':str(c.entity_id),'kind':c.kind,'certifiedOn':c.certified_on,'completionPct':q(c.completion_pct),
         'status':c.status,'version':c.version,'signedAt':c.signed_at,'signedBy':(c.signed_by.get_full_name() or c.signed_by.username) if c.signed_by_id else None}
    if detail:
        out.update({'remarks':c.remarks,'scope':c.scope,'checklist':c.checklist,'snags':c.snags,'evidence':c.evidence,'approvals':engine.history(c),
                    'permittedTransitions':transitions(c,view.authz,view.request.user),'permissions':{'edit':c.status in EDITABLE and view.authz.can(c.RESOURCE,'edit_draft',c).allowed}})
    return out


def snag_out(s,view):
    return {'id':str(s.pk),'woId':str(s.wo_id),'workOrder':s.wo.document_no,'lineId':str(s.line_id) if s.line_id else None,'description':s.description,
            'location':s.location,'blocking':s.blocking,'status':s.status,'version':s.version,'raisedAt':s.raised_at,
            'raisedBy':s.raised_by.get_full_name() or s.raised_by.username,'resolution':s.resolution,'resolvedAt':s.resolved_at,
            'permissions':{'close':s.status=='open' and s.raised_by_id!=view.request.user.pk and view.authz.can('wo_snag','close',s.wo).allowed,
                           'requestWaiver':s.status=='open' and view.authz.can('wo_snag_waiver','create_draft',s.wo).allowed}}


def waiver_out(v,view):
    return {'id':str(v.pk),'documentNo':v.document_no,'woId':str(v.wo_id),'workOrder':v.wo.document_no,'snagId':str(v.snag_id),'snag':v.snag.description,
            'reason':v.reason,'status':v.status,'version':v.version,'approvedAt':v.approved_at,'entityId':str(v.entity_id),'projectId':str(v.project_id),
            'permissions':{'edit':v.status in EDITABLE and view.authz.can(v.RESOURCE,'edit_draft',v).allowed},'approvals':engine.history(v),'permittedTransitions':transitions(v,view.authz,view.request.user)}


class CertificateViewSet(ScopedViewSetMixin,viewsets.ViewSet):
    resource='completion_certificate'
    @action(detail=False,methods=['get'])
    def choices(self,request):
        r=execution_choices(self)
        from core.models import Project
        p=Project.objects.get(pk=request.query_params['project'])
        r.data['permissions']['raiseSnag']=self.authz.check('wo_snag','create_draft',entity_id=p.entity_id,project_id=p.pk).allowed
        return r
    @action(detail=False,methods=['get'],url_path='export')
    def export_register(self,request):return export_certificates(self)
    @action(detail=True,methods=['get'],url_path='export')
    def export_record(self,request,pk=None):return export_certificates(self,pk)

    def qs(self):return CompletionCertificate.objects.filter(org=self.request.user.org).select_related('wo__vendor','signed_by')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):return page(self.scope_filter(self.qs()),request,lambda c:cert_out(c,self))
    def retrieve(self,request,pk=None):return Response(cert_out(self._get(pk),self,True))
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=CertificateIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        c=svc.create(request.user,self.authz,get_wo(self,d['woId']),d['kind'],d['certified_on'],d['remarks'],d['checklist'])
        return Response(cert_out(c,self,True),status=201)
    def partial_update(self,request,pk=None):
        s=CertificateIn(data=request.data,partial=True);s.is_valid(raise_exception=True);d=s.validated_data
        if 'expectedVersion' not in d or 'checklist' not in d:raise serializers.ValidationError({'checklist':['Full checklist and expectedVersion required']})
        if any(k in d for k in ['woId','kind','certified_on']):raise serializers.ValidationError({'kind':['Work, scope kind and certification date are fixed']})
        current=self._get(pk)
        c=svc.update(request.user,self.authz,current,d['expectedVersion'],d.get('remarks',current.remarks),d['checklist']);return Response(cert_out(c,self,True))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        c=svc.transition(request.user,self.authz,self._get(pk),d['expectedVersion'],d['action'],d['note']);return Response(cert_out(c,self,True))


class SnagViewSet(ScopedViewSetMixin,viewsets.ViewSet):
    resource='wo_snag';entity_field='wo__entity_id';project_field='wo__project_id';site_field='wo__site_id';owner_field='raised_by_id'
    def qs(self):return WorkOrderSnag.objects.filter(wo__org=self.request.user.org).select_related('wo','raised_by')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):
        qs=self.scope_filter(self.qs())
        if request.query_params.get('wo'):qs=qs.filter(wo_id=request.query_params['wo'])
        return Response({'items':[snag_out(s,self) for s in qs.order_by('-raised_at')],'nextCursor':None})
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=SnagIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        return Response(snag_out(svc.raise_snag(request.user,self.authz,get_wo(self,d.pop('woId')),d),self),status=201)
    @action(detail=True,methods=['post'])
    def close(self,request,pk=None):
        class Close(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            note=serializers.CharField(max_length=1000)
        s=Close(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        return Response(snag_out(svc.close_snag(request.user,self.authz,self._get(pk),d['expectedVersion'],d['note']),self))


class WaiverViewSet(ScopedViewSetMixin,viewsets.ViewSet):
    resource='wo_snag_waiver'
    def qs(self):return SnagWaiver.objects.filter(org=self.request.user.org).select_related('wo','snag')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):return page(self.scope_filter(self.qs()),request,lambda v:waiver_out(v,self))
    def retrieve(self,request,pk=None):return Response(waiver_out(self._get(pk),self))
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=WaiverIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        snag_view=SnagViewSet();snag_view.request=request
        v=svc.waiver_create(request.user,self.authz,snag_view._get(d['snagId']),d['reason']);return Response(waiver_out(v,self),status=201)
    def partial_update(self,request,pk=None):
        class Edit(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            reason=serializers.CharField(max_length=2000)
        s=Edit(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        v=svc.waiver_update(request.user,self.authz,self._get(pk),d['expectedVersion'],d['reason']);return Response(waiver_out(v,self))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        v=svc.waiver_transition(request.user,self.authz,self._get(pk),d['expectedVersion'],d['action'],d['note']);return Response(waiver_out(v,self))


def export_certificates(view,pk=None):
    import csv,json
    from django.http import HttpResponse
    from core.services import Forbidden
    if not any(r==view.resource and a=='export' for _,r,a in view.authz.grants):raise Forbidden('Not permitted to export certificates')
    qs=[view._get(pk)] if pk else view.scope_filter(view.qs()).filter(view.authz.scope_q(view.resource,'export')).order_by('document_no')
    response=HttpResponse(content_type='text/csv; charset=utf-8');response['Content-Disposition']='attachment; filename="completion-certificates.csv"';response.write('\ufeff');writer=csv.writer(response)
    keys=['documentNo','workOrder','contractor','kind','certifiedOn','status','completionPct','signedBy','lineNo','wbs','description','uom','authorisedQty','verifiedQty','pct','complete']
    writer.writerow(keys);term=view.request.query_params.get('search','').strip().lower()
    for c in qs:
        if not view.authz.can(view.resource,'export',c).allowed:raise Forbidden('Not permitted to export this certificate')
        out=cert_out(c,view,True)
        if term and term not in json.dumps(out,default=str).lower():continue
        for row in out['scope']:
            d={**out,**row};values=[]
            for key in keys:
                v=str(d.get(key,''));values.append("'"+v if v.lstrip().startswith(('=','+','-','@','\t','\r')) else v)
            writer.writerow(values)
    return response
