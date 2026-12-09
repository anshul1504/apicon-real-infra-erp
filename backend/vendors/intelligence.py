"""VN-02/06 evidence-backed supplier history and comparable KPI denominators.

Delivery cohort uses schedule due date; receipt event = physical gate challan date, quantity from posted GRN only.
Lead time uses PO release to that same physical receipt event. Rates never mix UOMs or re-rate old releases.
"""
from collections import defaultdict
from datetime import date,datetime
from decimal import Decimal
from django.db.models import Q
from django.utils import timezone
from core.services import business_date
from workflow.engine import record_link
from procurement import models as m
from .models import Vendor

Z=Decimal(0)
def q(v):return None if v is None else f'{Decimal(v).normalize():f}'
def day(v):return timezone.localtime(v).date() if isinstance(v,datetime) else v
def inside(v,start,end):return v is not None and (not start or day(v)>=start) and (not end or day(v)<=end)
def metric(n,d,mult=1):return {'value':q(Decimal(n)/Decimal(d)*mult) if d else None,'numerator':q(n),'denominator':q(d),'available':bool(d)}


def scoped(authz,model,entity,project=None,resource=None,**filters):
    qs=model.objects.filter(entity=entity,**filters).filter(authz.scope_q(resource or model.RESOURCE,'view'))
    return qs.filter(project=project) if project else qs


def vendor_choices(authz,entity,category=None,vendor_type=None):
    qs=Vendor.objects.filter(entity=entity).filter(authz.scope_q('vendor','view'))
    if category:qs=qs.filter(categories__id=category)
    if vendor_type:qs=qs.filter(vendor_type=vendor_type)
    return qs.distinct()


def kpis(authz,vendor,project=None,start=None,end=None):
    end=end or business_date();entity=vendor.entity
    pos=scoped(authz,m.PurchaseOrder,entity,project,status__in=['released','amending','closed'],vendor=vendor).select_related('project')
    grns=scoped(authz,m.GoodsReceipt,entity,project,status='posted',gate__po__vendor=vendor).select_related('gate__po__project')
    receipts=defaultdict(list);lead_days=[];receipt_rows=[];exceptions=[]
    for g in grns:
        received_on=g.gate.challan_date
        for ln in g.lines.select_related('schedule__line__po','item','uom'):
            if ln.schedule_id:receipts[ln.schedule_id].append((received_on,ln.qty,g))
            if inside(received_on,start,end):
                released=day(g.gate.po.released_at)
                if released and received_on>=released:
                    days=(received_on-released).days;lead_days.append(days)
                    receipt_rows.append({'id':str(g.pk),'documentNo':g.document_no,'projectId':str(g.project_id),'project':g.project.code,'date':str(received_on),'days':days,'item':ln.item.name,'qty':q(ln.qty),'uom':ln.uom.code,'link':record_link('goods_receipt',g.pk)})
                else:exceptions.append({'type':'invalid_lead_dates','documentNo':g.document_no,'message':'Receipt date precedes PO release or release date unavailable'})
    schedule_rows=[];on_time=0;fill=Z
    for po in pos:
        for line in po.lines.select_related('item','uom'):
            for s in line.schedule.all():
                if not inside(s.due_date,start,end):continue
                rs=[r for r in receipts[s.pk] if r[0]<=end]
                all_qty=sum((x[1] for x in rs),Z);timely=sum((x[1] for x in rs if x[0]<=s.due_date),Z)
                complete=timely>=s.qty;on_time+=int(complete);ratio=min(all_qty/s.qty,Decimal(1));fill+=ratio
                schedule_rows.append({'id':str(s.pk),'documentNo':po.document_no,'projectId':str(po.project_id),'project':po.project.code,'item':line.item.name,'uom':line.uom.code,'dueDate':str(s.due_date),'orderedQty':q(s.qty),'receivedQty':q(all_qty),'onTimeQty':q(timely),'onTime':complete,'fillPct':q(ratio*100),'link':record_link('purchase_order',po.pk)})
                if all_qty>s.qty:exceptions.append({'type':'over_receipt','documentNo':po.document_no,'message':'Fill percentage capped at 100%; excess quantity remains in source drill-down'})
    quality_rows=[];rejection=Z
    qcs=scoped(authz,m.QualityInspection,entity,project,status='posted',source_kind='grn',lot__receipt_line__receipt__gate__po__vendor=vendor).select_related('lot__item','lot__uom','project')
    # Initial and residual QC rounds are distinct decisions; accepted+rejected only, held remains unclassified.
    for qc in qcs:
        if not inside(qc.updated_at,start,end):continue
        classified=qc.accepted_qty+qc.rejected_qty
        if classified<=0:
            exceptions.append({'type':'unclassified_qc','documentNo':qc.document_no,'message':'All inspected quantity remains held; excluded from rejection denominator'});continue
        ratio=qc.rejected_qty/classified;rejection+=ratio
        quality_rows.append({'id':str(qc.pk),'documentNo':qc.document_no,'projectId':str(qc.project_id),'project':qc.project.code,'date':str(day(qc.updated_at)),'item':qc.lot.item.name,'uom':qc.lot.uom.code,'accepted':q(qc.accepted_qty),'rejected':q(qc.rejected_qty),'held':q(qc.held_qty),'classified':q(classified),'rejectionPct':q(ratio*100),'link':record_link('raw_material_qc',qc.pk)})
    price_rows=[];price_variance=Z
    bills=scoped(authz,m.MaterialBill,entity,project,status='posted',vendor=vendor)
    for bill in bills:
        if not inside(bill.invoice_date,start,end):continue
        for line in bill.lines.select_related('receipt_line__schedule__line','receipt_line__item','receipt_line__uom'):
            snap=line.match_snapshot
            # Exact immutable rate basis captured by three-way match; fallback is explicitly flagged, never guessed.
            po_rate=snap.get('poRate') or snap.get('po',{}).get('rate') if isinstance(snap,dict) else None
            if po_rate is None:
                # RateLedger invoiced records store original linked ordered rate, see PR-19.
                exceptions.append({'type':'price_basis_unavailable','documentNo':bill.document_no,'message':'Frozen ordered-rate basis not present in match snapshot; excluded from price variance'});continue
            rate=Decimal(str(po_rate))
            if rate<=0:continue
            variance=(line.rate-rate)/rate*100;price_variance+=variance
            price_rows.append({'id':str(line.pk),'documentNo':bill.document_no,'date':str(bill.invoice_date),'item':line.receipt_line.item.name,'uom':line.receipt_line.uom.code,'orderedRate':q(rate),'invoicedRate':q(line.rate),'variancePct':q(variance),'link':record_link('material_bill',bill.pk)})
    return {'vendorId':str(vendor.pk),'vendor':vendor.legal_name,'vendorType':vendor.vendor_type,'period':{'from':str(start) if start else None,'to':str(end)},
            'metrics':{'leadTimeDays':metric(sum(lead_days),len(lead_days)),'onTimePct':metric(on_time,len(schedule_rows),100),'fulfilmentPct':metric(fill,len(schedule_rows),100),'rejectionPct':metric(rejection,len(quality_rows),100),'priceVariancePct':metric(price_variance,len(price_rows))},
            'samples':{'receipts':receipt_rows,'schedules':schedule_rows,'quality':quality_rows,'prices':price_rows},'exceptions':exceptions,
            'basis':{'receiptEvent':'Physical gate challan date of posted GRN','deliveryCohort':'Schedule due date within selected period, received through cutoff','leadTime':'Calendar days from PO release to physical receipt; mean per posted GRN line',
                     'onTime':'Schedules fully received by due date / due schedules','fulfilment':'Mean schedule received/ordered ratio, capped at 100% per schedule; no mixed-UOM quantity sum',
                     'rejection':'Mean rejected/(accepted+rejected) per posted QC decision; held excluded; no mixed-UOM quantity sum','priceVariance':'Mean (invoice rate − frozen ordered rate)/ordered rate for matched bill lines; missing/zero basis excluded','emptySample':'Unavailable (null), never zero score'}}


def history(authz,vendor,project=None,start=None,end=None,kinds=None):
    rows=[];entity=vendor.entity
    def add(kind,doc,when,description,link=None,**extra):
        if (kinds and kind not in kinds) or not inside(when,start,end):return
        rows.append({'kind':kind,'id':str(doc.pk),'documentNo':getattr(doc,'document_no','') or '—','status':getattr(doc,'status',''),
                     'date':str(day(when)),'projectId':str(doc.project_id) if getattr(doc,'project_id',None) else None,
                     'project':doc.project.code if getattr(doc,'project_id',None) else None,'description':description,'link':link or record_link(doc.RESOURCE,doc.pk),**extra})
    rfqs=scoped(authz,m.Rfq,entity,project)
    for inv in m.RfqInvite.objects.filter(rfq__in=rfqs,vendor=vendor).select_related('rfq__project'):
        add('rfq',inv.rfq,inv.invited_at,f'RFQ invitation · {inv.status}')
    for quote in m.Quotation.objects.filter(rfq__in=rfqs,vendor=vendor).select_related('rfq__project'):
        # Sealed bids expose only submission metadata, no amounts/rates/content before opening.
        add('bid',quote.rfq,quote.submitted_at,f'Quotation revision {quote.revision} · '+('sealed' if not quote.rfq.opened_at else 'opened'),quotationId=str(quote.pk),quoteRevision=quote.revision,sealed=not bool(quote.rfq.opened_at))
    for po in scoped(authz,m.PurchaseOrder,entity,project,vendor=vendor).select_related('project'):
        add('po',po,po.released_at or po.created_at,f'Purchase order revision {po.revision}',amount=q(po.total),currency='INR')
    for g in scoped(authz,m.GoodsReceipt,entity,project,gate__po__vendor=vendor).select_related('gate','project'):
        add('receipt',g,g.updated_at if g.status=='posted' else g.created_at,f'GRN against challan {g.gate.challan_no}')
    for qc in scoped(authz,m.QualityInspection,entity,project,source_kind='grn',lot__receipt_line__receipt__gate__po__vendor=vendor).select_related('lot__item','lot__uom','project'):
        add('qc',qc,qc.updated_at,f'{qc.lot.item.name} · accepted {q(qc.accepted_qty)}, rejected {q(qc.rejected_qty)}, held {q(qc.held_qty)} {qc.lot.uom.code}')
    for ret in scoped(authz,m.PurchaseReturn,entity,project,vendor=vendor).select_related('project'):
        add('return',ret,ret.updated_at,f'Supplier return · {ret.status}')
    for bill in scoped(authz,m.MaterialBill,entity,project,vendor=vendor).select_related('project'):
        add('invoice',bill,bill.invoice_date,f'Supplier invoice {bill.invoice_no}',amount=q(bill.net_payable),currency='INR')
    from contracts.models import WorkOrder,ContractorBill,CashMovement
    for wo in scoped(authz,WorkOrder,entity,project,vendor=vendor).select_related('project'):
        add('work_order',wo,wo.released_at or wo.created_at,wo.title,amount=q(wo.total),currency='INR')
    for bill in scoped(authz,ContractorBill,entity,project,vendor=vendor).select_related('project'):
        add('contractor_invoice',bill,bill.bill_date,f'Contractor invoice {bill.invoice_no}',amount=q(bill.net_payable),currency='INR')
    # Payments exist only when linked to this vendor's authoritative WO/bill or PO/invoice; never infer cash from AP.
    can_cash=any(res=='contract_cash' and act=='view' for _,res,act in authz.grants)
    if can_cash:
        wos=scoped(authz,WorkOrder,entity,project,vendor=vendor)
        cbills=scoped(authz,ContractorBill,entity,project,vendor=vendor)
        cash=CashMovement.objects.filter(entity=entity).filter(authz.scope_q('contract_cash','view')).filter(Q(source_type='contracts.workorder',source_id__in=wos.values('pk'))|Q(source_type='contracts.contractorbill',source_id__in=cbills.values('pk')))
        if project:cash=cash.filter(project=project)
        for c in cash.select_related('project'):
            if not inside(c.value_date,start,end) or kinds and 'payment' not in kinds:continue
            rows.append({'kind':'payment','id':str(c.pk),'documentNo':c.reference,'status':'cleared','date':str(c.value_date),'projectId':str(c.project_id),'project':c.project.code,'description':f'Cleared {c.direction} · {c.category} · payment instrument masked','amount':q(c.amount),'currency':'INR','link':'/contracts/cash-flow'})
    return sorted(rows,key=lambda r:(r['date'],r['id']),reverse=True)
