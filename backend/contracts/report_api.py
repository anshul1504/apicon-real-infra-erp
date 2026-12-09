"""WK-07–10 project reports and independently scoped CSV / frozen report snapshots."""
import csv,json
from decimal import Decimal
from functools import cached_property
from django.db import transaction
from django.http import Http404,HttpResponse
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.idempotency import idempotent
from core.models import Project
from iam.authz import Authz
from projects.models import WbsNode
from . import reports as svc
from .models import CashExpectation,CtcInput,PublishedReport,WorkOrder


class Filters(serializers.Serializer):
    asOf=serializers.DateField(source='as_of',required=False)
    periodFrom=serializers.DateField(source='period_from',required=False)
    periodTo=serializers.DateField(source='period_to',required=False)
    vendorId=serializers.UUIDField(source='vendor_id',required=False)
    wbsId=serializers.UUIDField(source='wbs_id',required=False)
    siteId=serializers.UUIDField(source='site_id',required=False)


class ExpectationIn(serializers.Serializer):
    direction=serializers.ChoiceField(choices=svc.DIRECTIONS)
    category=serializers.ChoiceField(choices=svc.CATEGORIES)
    description=serializers.CharField(max_length=300)
    amount=serializers.DecimalField(max_digits=18,decimal_places=2,min_value=Decimal('.01'))
    expectedDate=serializers.DateField(source='expected_date')
    sourceType=serializers.ChoiceField(source='source_type',choices=['contractor_bill','material_bill','work_order',''],required=False,default='')
    sourceId=serializers.UUIDField(source='source_id',required=False,allow_null=True,default=None)
    note=serializers.CharField(max_length=500)


class ExpectationRevision(serializers.Serializer):
    expectedVersion=serializers.IntegerField(min_value=1)
    amount=serializers.DecimalField(max_digits=18,decimal_places=2,min_value=Decimal('.01'))
    expectedDate=serializers.DateField(source='expected_date')
    note=serializers.CharField(max_length=500)


def expectation_out(e):
    return {'id':str(e.pk),'projectId':str(e.project_id),'description':e.description,'direction':e.direction,'category':e.category,'amount':svc.plain(e.amount),
            'expectedDate':e.expected_date,'sourceType':e.source_type,'sourceId':str(e.source_id) if e.source_id else None,'note':e.note,
            'version':e.version,'active':e.is_active,'supersededById':str(e.superseded_by_id) if e.superseded_by_id else None}


def csv_report(data):
    response=HttpResponse(content_type='text/csv; charset=utf-8');response['Content-Disposition']=f'attachment; filename="contracts-{data["kind"]}-{data["asOf"]}.csv"';response.write('\ufeff');writer=csv.writer(response)
    def safe(v):
        if isinstance(v,(dict,list)):v=json.dumps(svc.plain(v),ensure_ascii=False)
        s=str(v if v is not None else '')
        return "'"+s if s.lstrip().startswith(('=','+','-','@','\t','\r')) else s
    writer.writerow(['Report',data['kind'],'Project',data['project']['code'],'As of (IST)',data['asOf']])
    if data.get('periodFrom'):writer.writerow(['Period from',data['periodFrom'],'Period to',data['periodTo']])
    writer.writerow(['Basis / rules']);[writer.writerow([r]) for r in data.get('rules',[])]
    keys=sorted({k for row in data.get('rows',[]) for k in row})
    writer.writerow(keys)
    for row in data.get('rows',[]):writer.writerow([safe(row.get(k)) for k in keys])
    writer.writerow(['Totals',safe(data.get('totals',{}))])
    if data['kind']=='cash-flow':
        for title,key in [('Projected source transactions','expected'),('Actual cleared source transactions','actual'),('Overdue assumptions','overdueAssumptions')]:
            writer.writerow([]);writer.writerow([title]);items=data.get(key,[]);keys=sorted({k for row in items for k in row});writer.writerow(keys)
            for row in items:writer.writerow([safe(row.get(k)) for k in keys])
    return response


class ProjectReportViewSet(viewsets.ViewSet):
    @cached_property
    def authz(self):return Authz(self.request.user)
    def project(self,pk,kind,action='view'):
        resource=svc.KINDS.get(kind)
        if not resource:raise Http404
        p=Project.objects.filter(pk=pk,org=self.request.user.org).select_related('entity').first()
        if not p or not svc.can(self.authz,p,resource,action):raise Http404
        return p
    def filters(self,request):
        s=Filters(data=request.query_params);s.is_valid(raise_exception=True);return s.validated_data
    def retrieve(self,request,pk=None,kind=None):
        p=self.project(pk,kind);return Response(svc.plain(svc.report(self.authz,p,kind,**self.filters(request))))
    def export(self,request,pk=None,kind=None):
        p=self.project(pk,kind,'export');return csv_report(svc.report(self.authz,p,kind,**self.filters(request)))
    def choices(self,request,pk=None,kind=None):
        p=self.project(pk,kind);resource=svc.KINDS[kind]
        orders=svc.scoped(WorkOrder,self.authz,p).select_related('vendor')
        vendors={str(w.vendor_id):{'id':str(w.vendor_id),'name':w.vendor.legal_name} for w in orders}
        expectations=[]
        if kind=='cash-flow' and svc.financial(self.authz,p,resource):
            for e in CashExpectation.objects.filter(project=p).order_by('-at')[:200]:
                if e.source_type:
                    try:svc._source(self.authz,p,e.source_type,e.source_id)
                    except Exception as exc:
                        from rest_framework.exceptions import PermissionDenied
                        if isinstance(exc,PermissionDenied):continue
                        raise
                expectations.append(expectation_out(e))
        source_choices=[]
        if kind=='cash-flow' and svc.financial(self.authz,p,resource):
            from .models import ContractorBill
            from procurement.models import MaterialBill
            for model,stype in [(ContractorBill,'contractor_bill'),(MaterialBill,'material_bill')]:
                for b in svc.scoped(model,self.authz,p).filter(posted_at__isnull=False):
                    remaining=b.net_payable-getattr(b,'paid_amount',Decimal(0))
                    if remaining>0:source_choices.append({'value':f'{stype}:{b.pk}','label':b.document_no,'amount':svc.plain(remaining)})
        return Response({'forecastSources':source_choices,'wbs':[{'id':str(w.pk),'code':w.code,'name':w.name} for w in WbsNode.objects.filter(project=p,is_active=True)],
                         'vendors':list(vendors.values()),'sites':[{'id':str(s.pk),'code':s.code,'name':s.name} for s in p.sites.all()],
                         'expectations':expectations,'permissions':{'edit':p.status!='closed' and svc.can(self.authz,p,resource,'edit_draft'),
                         'publish':p.status!='closed' and svc.can(self.authz,p,resource,'publish'),'export':svc.can(self.authz,p,resource,'export')}})
    @transaction.atomic
    def expectations(self,request,pk=None):
        p=self.project(pk,'cash-flow');r=self._expectation(request,p);self.project(pk,'cash-flow');svc.need(self.authz,p,'contract_finance','view')
        e=CashExpectation.objects.get(pk=r.data['id'])
        if e.source_type:svc._source(self.authz,p,e.source_type,e.source_id)
        return r
    @idempotent
    def _expectation(self,request,p):
        s=ExpectationIn(data=request.data);s.is_valid(raise_exception=True)
        return Response(expectation_out(svc.expectation_create(request.user,self.authz,p,s.validated_data)),status=201)
    def revise_expectation(self,request,pk=None,eid=None):
        p=self.project(pk,'cash-flow');svc.need(self.authz,p,'contract_finance','view');e=CashExpectation.objects.filter(pk=eid,project=p).first()
        if not e:raise Http404
        s=ExpectationRevision(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        return Response(expectation_out(svc.expectation_revise(request.user,self.authz,e,d.pop('expectedVersion'),d)))
    @transaction.atomic
    def inputs(self,request,pk=None):
        p=self.project(pk,'cost-to-complete');r=self._input(request,p);self.project(pk,'cost-to-complete');svc.need(self.authz,p,'contract_finance','view');return r
    @idempotent
    def _input(self,request,p):
        class Input(serializers.Serializer):
            wbsId=serializers.UUIDField()
            expectedVersion=serializers.IntegerField(min_value=0)
            uncommitted=serializers.DecimalField(max_digits=18,decimal_places=2,min_value=Decimal(0))
            contingency=serializers.DecimalField(max_digits=18,decimal_places=2,min_value=Decimal(0))
            note=serializers.CharField(max_length=500)
        s=Input(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data;w=WbsNode.objects.filter(pk=d['wbsId'],project=p).first()
        if not w:raise Http404
        i=svc.ctc_input(request.user,self.authz,p,w,d['expectedVersion'],d['uncommitted'],d['contingency'],d['note'])
        return Response({'id':str(i.pk),'version':i.version,'wbsId':str(w.pk)},status=201)
    @transaction.atomic
    def snapshots(self,request,pk=None,kind=None):
        p=self.project(pk,kind)
        if request.method=='GET':
            rows=PublishedReport.objects.filter(project=p,kind=kind).order_by('-created_at')
            return Response({'items':[{'id':str(r.pk),'name':r.name,'asOf':r.as_of,'createdAt':r.created_at,'assumptions':r.assumptions} for r in rows],'nextCursor':None})
        r=self._snapshot(request,p,kind);obj=PublishedReport.objects.get(pk=r.data['id']);svc.published_read(self.authz,obj);return r
    @idempotent
    def _snapshot(self,request,p,kind):
        class Snapshot(Filters):
            name=serializers.CharField(max_length=120)
            assumptions=serializers.CharField(max_length=4000)
        s=Snapshot(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        r=svc.publish(request.user,self.authz,p,kind,d.pop('name'),d.pop('assumptions'),d)
        return Response({'id':str(r.pk),'name':r.name,'asOf':r.as_of},status=201)


class PublishedReportViewSet(viewsets.ViewSet):
    def _get(self,request,pk):
        r=PublishedReport.objects.filter(pk=pk,project__org=request.user.org).select_related('project__entity').first()
        if not r:raise Http404
        data=svc.published_read(Authz(request.user),r)
        return r,data
    def retrieve(self,request,pk=None):
        r,data=self._get(request,pk);return Response({'id':str(r.pk),'name':r.name,'assumptions':r.assumptions,'createdAt':r.created_at,'report':data})
    def export(self,request,pk=None):
        r,data=self._get(request,pk);svc.need(Authz(request.user),r.project,svc.KINDS[r.kind],'export');return csv_report(data)
