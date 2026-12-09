"""WK-06 scoped contractor billing, financial masking and separate settlement authority."""
from decimal import Decimal
from django.db import transaction
from django.http import Http404,HttpResponse
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from core.services import Forbidden
from procurement.purchase_return_api import page
from workflow import engine
from . import billing as svc
from .common import EDITABLE,transitions
from .models import WorkOrder,Measurement,ContractorBill,ContractorSettlement
from .wo_api import q


class AllocationIn(serializers.Serializer):
    measurementId=serializers.UUIDField()
    claimedQty=serializers.DecimalField(max_digits=18,decimal_places=3)


class DeductionIn(serializers.Serializer):
    reason=serializers.CharField(max_length=500)
    amount=serializers.DecimalField(max_digits=18,decimal_places=2,min_value=Decimal('.01'))


class BillIn(serializers.Serializer):
    woId=serializers.UUIDField()
    kind=serializers.ChoiceField(choices=['ra','final','credit'],default='ra')
    invoiceNo=serializers.CharField(source='invoice_no',max_length=100)
    billDate=serializers.DateField(source='bill_date')
    periodFrom=serializers.DateField(source='period_from',required=False,allow_null=True)
    periodTo=serializers.DateField(source='period_to',required=False,allow_null=True)
    allocations=AllocationIn(many=True,allow_empty=False)
    reconciliationReason=serializers.CharField(source='reconciliation_reason',max_length=2000,required=False,allow_blank=True)
    otherDeductions=DeductionIn(source='other_deductions',many=True,required=False)
    remarks=serializers.CharField(max_length=4000,required=False,allow_blank=True)
    expectedVersion=serializers.IntegerField(min_value=1,required=False)


class SettlementIn(serializers.Serializer):
    woId=serializers.UUIDField()
    billId=serializers.UUIDField(source='bill_id',required=False,allow_null=True)
    kind=serializers.ChoiceField(choices=['payment','advance','retention_release'])
    amount=serializers.DecimalField(max_digits=18,decimal_places=2,min_value=Decimal('.01'))
    on=serializers.DateField()
    reference=serializers.CharField(max_length=200)
    remarks=serializers.CharField(max_length=4000,required=False,allow_blank=True)


class Decision(serializers.Serializer):
    expectedVersion=serializers.IntegerField(min_value=1)
    action=serializers.ChoiceField(choices=['submit','approve','return','reject','cancel'])
    note=serializers.CharField(max_length=2000,required=False,allow_blank=True,default='')


def financial(view,obj):return view.authz.can('contract_finance','view',obj).allowed


def bill_out(b,view,detail=False):
    finance=financial(view,b)
    out={'id':str(b.pk),'documentNo':b.document_no,'entityId':str(b.entity_id),'projectId':str(b.project_id),'woId':str(b.wo_id),'workOrder':b.wo.document_no,
         'contractor':b.vendor.legal_name,'vendorId':str(b.vendor_id),'invoiceNo':b.invoice_no,'kind':b.kind,'raNo':b.ra_no,'billDate':b.bill_date,
         'dueDate':b.due_date,'status':b.status,'version':b.version,'postedAt':b.posted_at,'financialVisible':finance,
         'permissions':{'edit':b.status in EDITABLE and view.authz.can(b.RESOURCE,'edit_draft',b).allowed,'export':view.authz.can(b.RESOURCE,'export',b).allowed,'financial':finance}}
    if finance:out.update({k:q(getattr(b,f)) for k,f in [('gross','gross'),('claimedAmount','claimed_amount'),('gstAmount','gst_amount'),('tdsAmount','tds_amount'),('retentionAmount','retention_amount'),('advanceRecovery','advance_recovery'),('otherTotal','other_total'),('netPayable','net_payable'),('paidAmount','paid_amount')]})
    if detail:
        out.update({'periodFrom':b.period_from,'periodTo':b.period_to,'remarks':b.remarks,'reconciliationReason':b.reconciliation_reason,
                    'permittedTransitions':transitions(b,view.authz,view.request.user),'approvals':engine.history(b),
                    'allocations':[{'measurementId':str(a.measurement_id),'documentNo':a.measurement.document_no,'measuredOn':a.measurement.measured_on,
                                     'description':a.measurement.line.description,'uom':a.measurement.line.uom,'lineRevision':a.measurement.line_revision.revision_no,
                                     'certifiedQty':q(a.qty),'claimedQty':q(a.claimed_qty),'active':a.active,**({'rate':q(a.rate),'amount':q(a.amount)} if finance else {})}
                                   for a in b.allocations.select_related('measurement__line','measurement__line_revision').order_by('measurement__document_no')]})
        if finance:
            out.update({'terms':b.terms_snapshot,'otherDeductions':b.other_deductions,'ledger':{k:q(v) for k,v in svc.ledger_balances(b.wo).items()},
                        'apEvents':[{'id':str(e.pk),'kind':e.kind,'sourceKey':e.source_key,'entries':e.entries,'debitTotal':q(e.debit_total),'creditTotal':q(e.credit_total),'at':e.at} for e in b.ap_events.all()],
                        'settlements':[{'id':str(s.pk),'documentNo':s.document_no,'kind':s.kind,'amount':q(s.amount),'on':s.on,'status':s.status} for s in b.settlements.all()]})
    return out


def settlement_out(s,view,detail=False):
    # Settlement amounts never leave the dedicated finance scope, including cached create replay.
    if not financial(view,s):raise Http404
    out={'id':str(s.pk),'documentNo':s.document_no,'entityId':str(s.entity_id),'projectId':str(s.project_id),'woId':str(s.wo_id),'workOrder':s.wo.document_no,
         'contractor':s.wo.vendor.legal_name,'billId':str(s.bill_id) if s.bill_id else None,'invoice':s.bill.document_no if s.bill_id else None,
         'kind':s.kind,'amount':q(s.amount),'on':s.on,'reference':s.reference,'remarks':s.remarks,'status':s.status,'version':s.version,'postedAt':s.posted_at,'permissions':{'edit':s.status in EDITABLE and view.authz.can(s.RESOURCE,'edit_draft',s).allowed}}
    if detail:out.update({'permittedTransitions':transitions(s,view.authz,view.request.user),'approvals':engine.history(s),'ledger':{k:q(v) for k,v in svc.ledger_balances(s.wo).items()}})
    return out


class BillViewSet(ScopedViewSetMixin,viewsets.ViewSet):
    resource='contractor_bill'
    def qs(self):return ContractorBill.objects.filter(org=self.request.user.org).select_related('wo','vendor')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):
        qs=self.scope_filter(self.qs())
        if request.query_params.get('wo'):qs=qs.filter(wo_id=request.query_params['wo'])
        if request.query_params.get('status'):qs=qs.filter(status=request.query_params['status'])
        return page(qs,request,lambda b:bill_out(b,self))
    def retrieve(self,request,pk=None):return Response(bill_out(self._get(pk),self,True))
    @action(detail=False,methods=['get'])
    def choices(self,request):
        class Query(serializers.Serializer):
            project=serializers.UUIDField()
            wo=serializers.UUIDField(required=False)
            settlements=serializers.BooleanField(required=False,default=False)
        s=Query(data=request.query_params);s.is_valid(raise_exception=True);data=s.validated_data
        from core.models import Project
        p=Project.objects.filter(pk=data['project'],org=request.user.org).first()
        if not p or not self.authz.check(self.resource,'view',entity_id=p.entity_id,project_id=p.pk).allowed:raise Http404
        wos=WorkOrder.objects.filter(project=p,status__in=['released','closed'] if data.get('settlements') else ['released']).filter(self.authz.scope_q('work_order','view')).select_related('vendor')
        out={'workOrders':[{'id':str(w.pk),'documentNo':w.document_no,'contractor':w.vendor.legal_name,'vendorId':str(w.vendor_id)} for w in wos],
             'permissions':{k:self.authz.check(r,a,entity_id=p.entity_id,project_id=p.pk).allowed for k,r,a in [('create',self.resource,'create_draft'),('export',self.resource,'export'),('financial','contract_finance','view'),('settlement','contractor_settlement','create_draft')]}}
        if data.get('wo'):
            wo=wos.filter(pk=data['wo']).first()
            if not wo:raise Http404
            fin=financial(self,wo)
            ms=wo.measurements.filter(status='approved').exclude(allocations__active=True).filter(self.authz.scope_q('measurement','view')).select_related('line','line_revision')
            out['measurements']=[{'id':str(m.pk),'documentNo':m.document_no,'description':m.line.description,'uom':m.line.uom,'qty':q(m.qty),'measuredOn':m.measured_on,'kind':m.kind,'lineRevision':m.line_revision.revision_no,**({'rate':q(m.rate),'amount':q(m.amount)} if fin else {})} for m in ms.order_by('document_no')]
            if fin:out['ledger']={k:q(v) for k,v in svc.ledger_balances(wo).items()}
        return Response(out)
    @transaction.atomic
    def create(self,request):
        r=self._create(request);return Response(bill_out(self._get(r.data['id']),self,True),status=r.status_code)
    @idempotent
    def _create(self,request):
        s=BillIn(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        wo=self._wo(d.pop('woId'));b=svc.create(request.user,self.authz,wo,d,d.pop('allocations'))
        return Response({'id':str(b.pk)},status=201)
    def _wo(self,pk):
        wo=WorkOrder.objects.filter(pk=pk,org=self.request.user.org).filter(self.authz.scope_q('work_order','view')).first()
        if not wo:raise Http404
        return wo
    def partial_update(self,request,pk=None):
        s=BillIn(data=request.data,partial=True);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        if any(k in d for k in ['woId','kind','invoice_no']):raise serializers.ValidationError({'invoiceNo':['Work order, kind and invoice number are fixed; cancel an incorrect draft']})
        ver=d.pop('expectedVersion',None)
        if ver is None:raise serializers.ValidationError({'expectedVersion':['Required']})
        b=svc.update(request.user,self.authz,self._get(pk),ver,d,d.pop('allocations',None));return Response(bill_out(b,self,True))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        b=svc.transition(request.user,self.authz,self._get(pk),d['expectedVersion'],d['action'],d['note']);return Response(bill_out(b,self,True))
    @action(detail=False,methods=['get'],url_path='export')
    def export_register(self,request):return export(self)
    @action(detail=True,methods=['get'],url_path='export')
    def export_record(self,request,pk=None):return export(self,pk)


class SettlementViewSet(ScopedViewSetMixin,viewsets.ViewSet):
    resource='contractor_settlement'
    @action(detail=False,methods=['get'],url_path='export')
    def export_register(self,request):return settlement_export(self)
    @action(detail=True,methods=['get'],url_path='export')
    def export_record(self,request,pk=None):return settlement_export(self,pk)

    def qs(self):return ContractorSettlement.objects.filter(org=self.request.user.org).select_related('wo__vendor','bill')
    def _get(self,pk):
        obj=self.get_object_or_404(self.qs(),pk)
        if not financial(self,obj):raise Http404
        return obj
    def list(self,request):
        qs=self.scope_filter(self.qs()).filter(self.authz.scope_q('contract_finance','view'))
        return page(qs,request,lambda s:settlement_out(s,self))
    def retrieve(self,request,pk=None):return Response(settlement_out(self._get(pk),self,True))
    @transaction.atomic
    def create(self,request):
        r=self._create(request);return Response(settlement_out(self._get(r.data['id']),self,True),status=r.status_code)
    @idempotent
    def _create(self,request):
        s=SettlementIn(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        wo=WorkOrder.objects.filter(pk=d.pop('woId'),org=request.user.org).filter(self.authz.scope_q('work_order','view')).first()
        if not wo or not financial(self,wo):raise Http404
        obj=svc.settlement_create(request.user,self.authz,wo,d);return Response({'id':str(obj.pk)},status=201)
    def partial_update(self,request,pk=None):
        class Edit(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            amount=serializers.DecimalField(max_digits=18,decimal_places=2,min_value=Decimal('.01'),required=False)
            on=serializers.DateField(required=False)
            reference=serializers.CharField(max_length=200,required=False)
            remarks=serializers.CharField(max_length=4000,required=False,allow_blank=True)
        s=Edit(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        obj=svc.settlement_update(request.user,self.authz,self._get(pk),d.pop('expectedVersion'),d);return Response(settlement_out(obj,self,True))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        obj=svc.settlement_transition(request.user,self.authz,self._get(pk),d['expectedVersion'],d['action'],d['note']);return Response(settlement_out(obj,self,True))


def export(view,pk=None):
    import csv,json
    if not any(r==view.resource and a=='export' for _,r,a in view.authz.grants):raise Forbidden('Not permitted to export contractor bills')
    rows=[view._get(pk)] if pk else view.scope_filter(view.qs()).filter(view.authz.scope_q(view.resource,'export')).order_by('document_no')
    if not pk:
        if view.request.query_params.get('wo'):rows=rows.filter(wo_id=view.request.query_params['wo'])
        if view.request.query_params.get('status'):rows=rows.filter(status=view.request.query_params['status'])
    response=HttpResponse(content_type='text/csv; charset=utf-8');response['Content-Disposition']='attachment; filename="contractor-bills.csv"';response.write('\ufeff');writer=csv.writer(response)
    keys=['documentNo','workOrder','contractor','invoiceNo','kind','billDate','dueDate','status','measurement','description','uom','claimedQty','certifiedQty','rate','amount','gross','gstAmount','tdsAmount','retentionAmount','advanceRecovery','netPayable','paidAmount']
    writer.writerow(keys);term=view.request.query_params.get('search','').strip().lower()
    for b in rows:
        if not view.authz.can(view.resource,'export',b).allowed:raise Forbidden('Not permitted to export this bill')
        summary=bill_out(b,view)
        if term and term not in json.dumps(summary,default=str).lower():continue
        row=bill_out(b,view,True)
        for alloc in row['allocations']:
            d={**row,**alloc,'documentNo':b.document_no,'measurement':alloc['documentNo']};values=[]
            for k in keys:
                v=str(d.get(k,''));values.append("'"+v if v.lstrip().startswith(('=','+','-','@','\t','\r')) else v)
            writer.writerow(values)
    return response


def settlement_export(view,pk=None):
    import csv
    if not any(r==view.resource and a=='export' for _,r,a in view.authz.grants):raise Forbidden('Not permitted to export settlement authority')
    rows=[view._get(pk)] if pk else view.scope_filter(view.qs()).filter(view.authz.scope_q('contract_finance','view')).filter(view.authz.scope_q(view.resource,'export')).order_by('document_no')
    response=HttpResponse(content_type='text/csv; charset=utf-8');response['Content-Disposition']='attachment; filename="contractor-settlements.csv"';response.write('\ufeff');writer=csv.writer(response)
    keys=['documentNo','workOrder','contractor','invoice','kind','on','reference','amount','status','postedAt'];writer.writerow(keys)
    for s in rows:
        if not view.authz.can(view.resource,'export',s).allowed:raise Forbidden('Not permitted to export settlement')
        d=settlement_out(s,view);values=[]
        for key in keys:
            v=str(d.get(key,''));values.append("'"+v if v.lstrip().startswith(('=','+','-','@','\t','\r')) else v)
        writer.writerow(values)
    return response
