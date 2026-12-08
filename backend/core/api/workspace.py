"""Scoped live workspace summaries; counts are database totals, never a truncated register page."""
from django.db.models import Count, Q, Sum
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response
from django.utils import timezone
from iam.authz import Authz
from workflow import engine


@api_view(['GET'])
def overview(request):
    class Context(serializers.Serializer):
        entity=serializers.UUIDField(required=False)
        project=serializers.UUIDField(required=False)
        site=serializers.UUIDField(required=False)
    s=Context(data=request.query_params);s.is_valid(raise_exception=True)
    ctx=s.validated_data;authz=Authz(request.user)
    from procurement.models import (MaterialRequest, Indent, Rfq, Award, PurchaseOrder, GateEntry, GoodsReceipt,
        QualityInspection, StockLot, StockEvent, MaterialIssue, PurchaseReturn, PurchaseReturnCredit,
        MaterialTransfer, TransferReceipt, TransferDiscrepancy, MaterialGatePass, StockStatement)
    from projects.models import Tender,ClientAgreement,ContractSecurity,SecurityAction,WorkItem,ScheduleOfRates,BillOfQuantities
    from contracts.models import WorkOrder, WorkOrderVariation, LabourReport, Measurement
    from vendors.models import Vendor
    specs=[('labour_report','Daily labour reports',LabourReport,'/contracts/labour-report'),('measurement','Measurement book',Measurement,'/contracts/measurements'),('work_order','Work orders',WorkOrder,'/contracts/work-orders'),('wo_variation','Work order variations',WorkOrderVariation,'/contracts/variations'),('work_catalogue','Work / subwork library',WorkItem,'/projects/works'),('schedule_of_rates','Published SOR editions',ScheduleOfRates,'/projects/rate-schedules'),('client_boq','Client BOQs',BillOfQuantities,'/projects/boq'),('contract_security','EMD / BG / deposits',ContractSecurity,'/projects/securities'),('contract_security_action','Security confirmations',SecurityAction,'/projects/securities/actions'),('tender','Tender register',Tender,'/projects/tenders'),('client_agreement','Client agreements',ClientAgreement,'/projects/agreements'),('material_request','Material requests',MaterialRequest,'/procurement/material-requests'),
        ('indent','Indents',Indent,'/procurement/indents'),('rfq','Requests for quotation',Rfq,'/procurement/rfqs'),
        ('award','Comparison & awards',Award,'/procurement/comparison'),('purchase_order','Purchase orders',PurchaseOrder,'/procurement/purchase-orders'),
        ('gate_entry','Gate arrivals',GateEntry,'/procurement/grn/gate'),('goods_receipt','Goods receipts',GoodsReceipt,'/procurement/grn'),
        ('raw_material_qc','Raw material QC',QualityInspection,'/procurement/quality-check'),('stock_lot','Stock batches',StockLot,'/procurement/warehousing/lots'),
        ('material_issue','Material issues',MaterialIssue,'/procurement/issues'),('purchase_return','Supplier returns',PurchaseReturn,'/procurement/returns'),
        ('purchase_return_credit','Vendor credit cases',PurchaseReturnCredit,'/procurement/returns/credits'),
        ('stock_statement','Saved stock statements',StockStatement,'/procurement/stock-statement'),
        ('gate_pass','Gate passes',MaterialGatePass,'/procurement/gate-pass'),
        ('material_transfer','Material transfers',MaterialTransfer,'/procurement/transfers'),('transfer_receipt','Destination receipts',TransferReceipt,'/procurement/transfers/receipts'),
        ('transfer_discrepancy','Transit investigations',TransferDiscrepancy,'/procurement/transfers/discrepancies'),('vendor','Vendors',Vendor,'/vendors/list')]
    def scoped(model,resource):
        qs=model.objects.filter(authz.scope_q(resource,'view'))
        if resource=='stock_statement':
            from procurement.stock_statements import can_read
            qs=qs.filter(pk__in=[o.pk for o in qs.filter(status='posted') if can_read(authz,o)])
        if ctx.get('entity'):qs=qs.filter(entity_id=ctx['entity'])
        if ctx.get('project') and resource not in ('vendor','work_catalogue','schedule_of_rates'):
            match=Q(project_id=ctx['project'])
            if resource in ('material_transfer','transfer_discrepancy'):match|=Q(destination_project_id=ctx['project'])
            if resource=='transfer_receipt':match|=Q(origin_project_id=ctx['project'])
            qs=qs.filter(match)
        if ctx.get('site') and resource not in ('vendor','work_catalogue','schedule_of_rates'):
            match=Q(site_id=ctx['site'])
            if resource in ('work_order','wo_variation','labour_report','measurement'):match|=Q(site_id__isnull=True)
            if resource in ('material_transfer','transfer_discrepancy'):match|=Q(destination_site_id=ctx['site'])
            if resource=='transfer_receipt':match|=Q(origin_site_id=ctx['site'])
            qs=qs.filter(match)
        return qs
    registers=[];recent=[];actions=[];counts={};stock=None
    for resource,label,model,path in specs:
        granted=any(r==resource and a=='view' for _,r,a in authz.grants)
        if not granted:continue
        qs=scoped(model,resource)
        statuses={row['status']:row['n'] for row in qs.values('status').annotate(n=Count('pk'))}
        counts[resource]=statuses
        registers.append({'resource':resource,'label':label,'total':sum(statuses.values()),'statuses':statuses,'link':('/procurement/warehousing' if resource=='stock_lot' else '/procurement/grn' if resource=='gate_entry' else path)})
        if resource=='stock_lot':stock=qs;continue
        for obj in qs.order_by('-updated_at','-pk')[:5]:
            recent.append({'id':str(obj.pk),'resource':resource,'label':label,'documentNo':obj.document_no or 'Draft',
                'status':obj.status,'updatedAt':obj.updated_at.isoformat(),'link':path+'/'+str(obj.pk)})
    # Create shortcuts use the active legal entity/project/site and the same action resolver as services.
    for resource,label,path in [('material_request','New material request','/procurement/material-requests/new'),
        ('indent','New indent','/procurement/indents/new'),('purchase_order','New purchase order','/procurement/purchase-orders/new'),
        ('goods_receipt','Receive goods','/procurement/grn/new'),('stock_adjustment','Opening / stock count','/procurement/warehousing/adjustments/new'),
        ('purchase_return','New supplier return','/procurement/returns/new'),('material_transfer','New material transfer','/procurement/transfers/new'),
        ('gate_pass','New gate pass','/procurement/gate-pass/new'),
        ('vendor','New vendor','/vendors/list/new')]:
        if ctx.get('entity') and authz.check(resource,'create_draft',entity_id=ctx['entity'],project_id=ctx.get('project'),site_id=ctx.get('site')).allowed:
            actions.append({'label':label,'link':path,'resource':resource})
    if ctx.get('entity') and authz.check('stock_statement','generate',entity_id=ctx['entity'],project_id=ctx.get('project'),site_id=ctx.get('site')).allowed:
        actions.append({'label':'Generate stock statement','link':'/procurement/stock-statement/new','resource':'stock_statement'})
    stock_conditions=[]
    if stock is not None:
        for row in StockEvent.objects.filter(lot__in=stock).values('condition','lot__uom__code').annotate(qty=Sum('qty')).order_by('condition','lot__uom__code'):
            if row['qty']:
                stock_conditions.append({'condition':row['condition'],'uom':row['lot__uom__code'],'qty':f"{row['qty'].normalize():f}"})
    task_count=overdue=0
    for task,doc in engine.inbox(request.user):
        if ctx.get('entity') and doc.entity_id!=ctx['entity']:continue
        projects={doc.project_id,getattr(doc,'destination_project_id',None),getattr(doc,'origin_project_id',None)}
        if ctx.get('project') and doc.project_id and ctx['project'] not in projects:continue
        sites={getattr(doc,'site_id',None),getattr(doc,'destination_site_id',None),getattr(doc,'origin_site_id',None)}
        if ctx.get('site') and any(sites) and ctx['site'] not in sites:continue
        task_count+=1;overdue+=bool(task.due_at and task.due_at<timezone.now())
    return Response({'generatedAt':timezone.now().isoformat(),'registers':registers,
        'recent':sorted(recent,key=lambda r:r['updatedAt'],reverse=True)[:10],
        'quickActions':actions,'stockConditions':stock_conditions,'pendingApprovals':task_count,'overdueApprovals':overdue})
