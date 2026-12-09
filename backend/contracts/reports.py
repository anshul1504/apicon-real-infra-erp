"""WK-07–10: reconciled project cash, cost-to-complete, schedule variance and contracts MIS.

Operational AP, work cost and cleared cash are distinct bases. Forecast edits only supersede assumptions; they never
alter cash postings. Every source queryset is scoped by the same resolver as its owning API.
"""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo
from uuid import UUID

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from core.models import Project
from core.services import DomainError, audit, business_date, check_version, emit
from procurement.models import Commitment, ConsumptionEvent, MaterialBill, PurchaseOrder, ProcurementApEvent
from projects.models import Budget, Dpr, ProgressEvent, Schedule, WbsNode
from .common import Z, r2, open_project, deny
from .models import (BillAllocation, CashExpectation, CashMovement, ContractorBill, CtcInput, LabourReport,
                     Measurement, PublishedReport, WoLedgerEntry, WorkOrder, WorkOrderVariation)

KINDS={'cash-flow':'cash_flow','cost-to-complete':'cost_to_complete','schedule-vs-actual':'contract_schedule','mis':'contracts_mis'}
DIRECTIONS=('in','out')
CATEGORIES=('contractor','supplier','client_receipt','advance','overhead','other')
IST=ZoneInfo('Asia/Kolkata')


def plain(v):
    if isinstance(v,UUID):return str(v)
    if isinstance(v,Decimal):return f'{v.normalize():f}'
    if isinstance(v,(date,datetime)):return v.isoformat()
    if isinstance(v,dict):return {k:plain(x) for k,x in v.items()}
    if isinstance(v,(list,tuple)):return [plain(x) for x in v]
    return v


def cutoff(on):return datetime.combine(on+timedelta(days=1),time.min,IST)


def can(authz,p,resource,action='view'):
    return authz.check(resource,action,entity_id=p.entity_id,project_id=p.pk).allowed


def need(authz,p,resource,action='view'):
    if not can(authz,p,resource,action):deny()


def financial(authz,p,resource=None):return can(authz,p,'contract_finance','view')


def scoped(model,authz,p,resource=None):
    return model.objects.filter(project=p).filter(authz.scope_q(resource or model.RESOURCE,'view'))


def source_scope(authz,p,resources):
    missing=[res for res in resources if not can(authz,p,res)]
    return {'partial':bool(missing),'missingResources':missing,'basis':'Only currently authorised source records are included; missing source grants make this a partial view.' if missing else 'All listed source classes are authorised; record/site scope still applies.'}


def dates(as_of=None,period_from=None,period_to=None):
    on=as_of or business_date()
    if on>business_date():raise DomainError('Report cutoff cannot be in the future',field_errors={'asOf':['Future date']})
    start=period_from or date(on.year,on.month,1);end=period_to or on
    if start>end or end>on:raise DomainError('Period must end on/before the report cutoff',field_errors={'periodTo':['Invalid range']})
    return on,start,end


def project_meta(p):
    e=p.entity
    return {'id':str(p.pk),'code':p.code,'name':p.name,'entityId':str(e.pk),'entity':e.name,
            'company':{'name':e.name,'address':e.address,'city':e.city,'state':e.state,'pincode':e.pincode,'gstin':e.gstin,'pan':e.pan}}


def scope_nodes(p,wbs_id=None):
    nodes=list(WbsNode.objects.filter(project=p))
    if not wbs_id:return {n.pk for n in nodes}
    target=next((n for n in nodes if str(n.pk)==str(wbs_id)),None)
    if not target:raise DomainError('WBS does not belong to this project',field_errors={'wbs':['Invalid']})
    keep={target.pk}
    while True:
        new={n.pk for n in nodes if n.parent_id in keep}
        if new<=keep:break
        keep|=new
    return keep


def _source(authz,p,source_type,source_id):
    registry={'contractor_bill':(ContractorBill,'contractor_bill','/contracts/invoices/'),
              'material_bill':(MaterialBill,'material_bill','/procurement/billing/'),
              'work_order':(WorkOrder,'work_order','/contracts/work-orders/')}
    if source_type not in registry:raise DomainError('Unknown forecast source')
    model,resource,path=registry[source_type]
    obj=scoped(model,authz,p,resource).filter(pk=source_id).first()
    if not obj:deny('Forecast source is outside your current scope')
    return obj,path+str(obj.pk)


def _expected_rows(authz,p,on):
    """Latest assumption per source or manual family as known at the cutoff; future superseders don't erase history."""
    end=cutoff(on)
    qs=CashExpectation.objects.filter(project=p,at__lt=end).filter(Q(superseded_by__isnull=True)|Q(superseded_by__at__gte=end)).select_related('superseded_by')
    rows=[];overrides=set()
    for e in qs.order_by('expected_date','at'):
        link=None
        if e.source_type:
            try:_,link=_source(authz,p,e.source_type,e.source_id)
            except Exception as exc:
                from rest_framework.exceptions import PermissionDenied
                if isinstance(exc,(PermissionDenied,DomainError)):continue
                raise
            overrides.add((e.source_type,str(e.source_id)))
        rows.append({'id':str(e.pk),'description':e.description,'direction':e.direction,'category':e.category,'amount':e.amount,
                     'expectedDate':e.expected_date,'sourceType':e.source_type or 'manual_assumption','sourceId':str(e.source_id) if e.source_id else None,
                     'sourceLink':link,'basis':'Reviewed forecast assumption' if e.note else 'Manual forecast assumption','note':e.note,
                     'version':e.version,'overdue':e.expected_date<on,'at':e.at})
    # Operational AP dates are projected cash, never cleared cash. A forecast override only changes likely timing.
    for bill in scoped(ContractorBill,authz,p).filter(posted_at__lt=end):
        key=('contractor_bill',str(bill.pk))
        if key in overrides:continue
        from .models import ContractorSettlement
        paid=ContractorSettlement.objects.filter(bill=bill,kind='payment',posted_at__lt=end).aggregate(n=Sum('amount'))['n'] or Z
        amount=bill.net_payable-paid
        if not amount:continue
        rows.append({'id':'cb:'+str(bill.pk),'description':bill.document_no+' · '+bill.vendor.legal_name,'direction':'out','category':'contractor','amount':amount,
                     'expectedDate':bill.due_date or bill.bill_date,'sourceType':'contractor_bill','sourceId':str(bill.pk),'sourceLink':'/contracts/invoices/'+str(bill.pk),
                     'basis':'Posted contractor net payable less confirmed payments; signed credit amounts reduce projected outflow','note':'','version':None,'overdue':(bill.due_date or bill.bill_date)<on})
    for bill in scoped(MaterialBill,authz,p).filter(posted_at__lt=end):
        balance=sum((e.debit_total if e.kind=='post' else -e.credit_total for e in bill.ap_events.filter(at__lt=end)),Z)
        if balance<=0:continue
        if ('material_bill',str(bill.pk)) in overrides:continue
        # Supplier settlement is Phase E; show explicit projected AP, without guessing bank payments.
        rows.append({'id':'mb:'+str(bill.pk),'description':bill.document_no+' · '+bill.vendor.legal_name,'direction':'out','category':'supplier','amount':r2(bill.net_payable*balance/bill.gross) if bill.gross else Z,
                     'expectedDate':bill.due_date or bill.invoice_date,'sourceType':'material_bill','sourceId':str(bill.pk),'sourceLink':'/procurement/billing/'+str(bill.pk),
                     'basis':'Posted supplier AP due; supplier payment integration pending Phase E','note':'','version':None,'overdue':(bill.due_date or bill.invoice_date)<on})
    return rows


def cash_flow(authz,p,as_of=None,period_from=None,period_to=None):
    resource='cash_flow';need(authz,p,resource);need(authz,p,'contract_finance','view')
    on,start,end=dates(as_of,period_from,period_to)
    # CashMovement rows can only be produced by approved source settlements; no generic actual-cash write API.
    actual=[]
    for c in CashMovement.objects.filter(project=p,value_date__lte=on,at__lt=cutoff(on)).order_by('value_date','at'):
        if c.source_type=='contracts.contractorsettlement':
            from .models import ContractorSettlement
            settlement=ContractorSettlement.objects.filter(pk=c.source_id).first()
            if not settlement or not authz.can('contractor_settlement','view',settlement).allowed:continue
            link='/contracts/invoices/settlements/'+str(c.source_id)
        else:
            # Historical imports are shown only to explicit cash-finance readers, labeled with their source.
            link=None
        actual.append({'id':str(c.pk),'direction':c.direction,'category':c.category,'amount':c.amount,'date':c.value_date,'reference':c.reference,
                       'party':c.party,'sourceType':c.source_type,'sourceId':str(c.source_id) if c.source_id else None,'sourceLink':link,'basis':'Confirmed cleared cash posting'})
    expected=_expected_rows(authz,p,on)
    buckets=defaultdict(lambda:{'projectedIn':Z,'projectedOut':Z,'actualIn':Z,'actualOut':Z})
    for row in expected:
        if start<=row['expectedDate']<=end:buckets[str(row['expectedDate'])[:7]]['projectedIn' if row['direction']=='in' else 'projectedOut']+=row['amount']
    for row in actual:
        if start<=row['date']<=end:buckets[str(row['date'])[:7]]['actualIn' if row['direction']=='in' else 'actualOut']+=row['amount']
    rows=[{'period':k,**v,'projectedNet':v['projectedIn']-v['projectedOut'],'actualNet':v['actualIn']-v['actualOut']} for k,v in sorted(buckets.items())]
    totals={k:sum((r[k] for r in rows),Z) for k in ['projectedIn','projectedOut','actualIn','actualOut','projectedNet','actualNet']}
    opening=sum((r['amount'] if r['direction']=='in' else -r['amount'] for r in actual if r['date']<start),Z)
    return {'kind':'cash-flow','project':project_meta(p),'asOf':on,'periodFrom':start,'periodTo':end,'rows':rows,'totals':totals,'openingClearedNet':opening,
            'closingClearedNet':opening+totals['actualNet'],'expected':[r for r in expected if start<=r['expectedDate']<=end],
            'overdueAssumptions':[r for r in expected if r['expectedDate']<start or r['overdue']],
            'actual':[r for r in actual if start<=r['date']<=end],
            'sourceScope':source_scope(authz,p,['contractor_bill','material_bill','contractor_settlement']),'rules':['Projected cash is an assumption / AP due date, never bank-cleared cash.','Moving a forecast keeps cleared postings and published snapshots unchanged. Posted credit notes are signed negative outflows and reduce projected AP, never invented cash receipts.',
                     'Supplier settlement and client certified receivables integrate with Phase E / Sales; manual inflow assumptions remain explicitly labeled.'],
            'permissions':{'edit':can(authz,p,resource,'edit_draft'),'publish':can(authz,p,resource,'publish'),'export':can(authz,p,resource,'export')}}


@transaction.atomic
def expectation_create(user,authz,p,data):
    p=open_project(p);need(authz,p,'cash_flow','edit_draft');need(authz,p,'contract_finance','view')
    if data['direction'] not in DIRECTIONS or data['category'] not in CATEGORIES or data['amount']<=0:raise DomainError('Positive amount, direction and category required')
    if not data['description'].strip() or not data['note'].strip():raise DomainError('Describe the forecast and its date / amount assumption')
    if bool(data.get('source_type'))!=bool(data.get('source_id')):raise DomainError('Choose both source type and source record')
    if data.get('source_type'):
        obj,_=_source(authz,p,data['source_type'],data['source_id'])
        if CashExpectation.objects.filter(project=p,source_type=data['source_type'],source_id=data['source_id'],is_active=True).exists():raise DomainError('Revise the current source assumption instead',code='FORECAST_EXISTS',status=409)
        if data['source_type'] in ('contractor_bill','material_bill'):
            if data['direction']!='out':raise DomainError('Payables are projected outflows')
            if obj.posted_at is None:raise DomainError('Use a posted payable as a forecast source')
            if data['amount']>max(obj.net_payable-getattr(obj,'paid_amount',Z),Z):raise DomainError('Expected disbursement exceeds the current outstanding payable',code='FORECAST_EXCEEDS_PAYABLE',status=409)
    e=CashExpectation.objects.create(project=p,created_by=user,**data)
    audit('cash_expectation.create',None,actor=user,org_id=p.org_id,object_type='contracts.cashexpectation',object_id=str(e.pk),data=plain(data))
    emit('cash_expectation.created',f'cash-forecast:{e.pk}',{'projectId':str(p.pk),'id':str(e.pk)})
    return e


@transaction.atomic
def expectation_revise(user,authz,e,version,data):
    p=open_project(e.project);need(authz,p,'cash_flow','edit_draft');need(authz,p,'contract_finance','view')
    e=CashExpectation.objects.select_for_update().get(pk=e.pk);check_version(e,version)
    if not e.is_active:raise DomainError('This forecast assumption is superseded',code='FORECAST_SUPERSEDED',status=409)
    if e.source_type:
        obj,_=_source(authz,p,e.source_type,e.source_id)
        if e.source_type in ('contractor_bill','material_bill') and data['amount']>max(obj.net_payable-getattr(obj,'paid_amount',Z),Z):raise DomainError('Expected disbursement exceeds the outstanding payable',code='FORECAST_EXCEEDS_PAYABLE',status=409)
    if not data['note'].strip() or data['amount']<=0:raise DomainError('Revision needs a positive amount and assumption reason')
    new=CashExpectation.objects.create(project=p,direction=e.direction,category=e.category,description=e.description,source_type=e.source_type,source_id=e.source_id,
                                       amount=data['amount'],expected_date=data['expected_date'],note=data['note'],created_by=user,version=e.version+1)
    e.is_active=False;e.superseded_by=new;e.version+=1;e.save(update_fields=['is_active','superseded_by','version'])
    audit('cash_expectation.revise',None,actor=user,org_id=p.org_id,object_type='contracts.cashexpectation',object_id=str(e.pk),reason=data['note'],data={'newId':str(new.pk),'fromDate':str(e.expected_date),'toDate':str(new.expected_date)})
    emit('cash_expectation.revised',f'cash-forecast:{new.pk}',{'projectId':str(p.pk),'id':str(new.pk)})
    return new


def _cost_rows(authz,p,on,wbs_id=None):
    end=cutoff(on);nodes={n.pk:n for n in WbsNode.objects.filter(project=p)};keep=scope_nodes(p,wbs_id);by={}
    def row(pk,code=None,name=None):
        return by.setdefault(pk,{'wbsId':str(pk) if pk else None,'wbs':nodes[pk].code if pk in nodes else code or 'Unallocated','name':nodes[pk].name if pk in nodes else name or 'Unallocated source code',
                                  'contractorActual':Z,'materialActual':Z,'actual':Z,'contractorCommitted':Z,'materialCommitted':Z,'openCommitted':Z,'uncommitted':Z,'contingency':Z,'etc':Z,'eac':Z,'sources':[]})
    code_map={}
    for n in nodes.values():
        code_map[n.code.upper()]=n.pk
        if n.cost_code:code_map.setdefault(n.cost_code.upper(),n.pk)
    work_ids=set(scoped(WorkOrder,authz,p).values_list('pk',flat=True));po_ids=set(scoped(PurchaseOrder,authz,p).values_list('pk',flat=True))
    commit_by_source=defaultdict(lambda:Z)
    for c in Commitment.objects.filter(project=p,at__lt=end):
        if c.source_type=='contracts.workorder' and c.source_id not in work_ids:continue
        if c.source_type=='procurement.purchaseorder' and c.source_id not in po_ids:continue
        if c.source_type not in ('contracts.workorder','procurement.purchaseorder'):continue
        pk=code_map.get(c.budget_code.upper())
        if wbs_id and pk not in keep:continue
        r=row(pk);key='contractorCommitted' if c.source_type=='contracts.workorder' else 'materialCommitted';r[key]+=c.amount
        commit_by_source[(c.source_type,c.source_id,pk)]+=c.amount
        r['sources'].append({'type':'commitment_'+c.reason,'documentNo':c.document_no,'amount':c.amount,'link':('/contracts/work-orders/' if c.source_type=='contracts.workorder' else '/procurement/purchase-orders/')+str(c.source_id)})
    # Contractor work becomes actual once certified allocations are posted, independent of payment timing.
    actual_by_source=defaultdict(lambda:Z)
    for a in BillAllocation.objects.filter(bill__project=p,bill__posted_at__lt=end,active=True).filter(bill_id__in=scoped(ContractorBill,authz,p).values('pk')).select_related('measurement__line__wbs','bill'):
        pk=a.measurement.line.wbs_id
        if wbs_id and pk not in keep:continue
        r=row(pk);r['contractorActual']+=a.amount;actual_by_source[('contracts.workorder',a.bill.wo_id,pk)]+=a.amount;r['sources'].append({'type':'contractor_bill','documentNo':a.bill.document_no,'amount':a.amount,'link':'/contracts/invoices/'+str(a.bill_id)})
    # Use the operational AP event ledger, including signed reversals, on the same landed basis as PO commitments.
    for event in ProcurementApEvent.objects.filter(bill__project=p,at__lt=end).filter(bill_id__in=scoped(MaterialBill,authz,p).values('pk')).select_related('bill'):
        sign=Decimal(1) if event.kind=='post' else Decimal(-1);allocated=Z
        for line in event.bill.lines.select_related('receipt_line__receipt__gate__po'):
            po=line.receipt_line.receipt.gate.po
            value=sign*(line.amount+line.freight+line.cgst+line.sgst+line.igst);allocated+=value
            if po.pk not in po_ids:continue
            source=po.lines.select_related('award_line__rfq_line__indent_line__indent').first()
            code=source.award_line.rfq_line.indent_line.indent.budget_code if source else ''
            pk=code_map.get(code.upper())
            if wbs_id and pk not in keep:continue
            r=row(pk);r['materialActual']+=value;actual_by_source[('procurement.purchaseorder',po.pk,pk)]+=value
            r['sources'].append({'type':'supplier_ap_'+event.kind,'documentNo':event.bill.document_no,'amount':value,'link':'/procurement/billing/'+str(event.bill_id)})
        charge=sign*(event.debit_total if event.kind=='post' else event.credit_total)-allocated
        if charge and not wbs_id:
            r=row(None);r['materialActual']+=charge;r['sources'].append({'type':'supplier_ap_charges','documentNo':event.bill.document_no,'amount':charge,'link':'/procurement/billing/'+str(event.bill_id)})
    # Latest append-only project-control input as known at the cutoff.
    inputs={}
    for i in CtcInput.objects.filter(project=p,at__lt=end).order_by('wbs_id','-version','-at'):
        inputs.setdefault(i.wbs_id,i)
    for pk,i in inputs.items():
        if wbs_id and pk not in keep:continue
        r=row(pk);r['uncommitted']=i.uncommitted;r['contingency']=i.contingency;r['inputVersion']=i.version;r['inputNote']=i.note
    for r in by.values():
        r['actual']=r['contractorActual']+r['materialActual']
        # Separate bases prevent contractor AP or payment from being counted again as residual commitment.
        r['contractorOpen']=sum((max(v-actual_by_source[k],Z) for k,v in commit_by_source.items() if k[0]=='contracts.workorder' and str(k[2])==str(r['wbsId'])),Z)
        r['materialOpen']=sum((max(v-actual_by_source[k],Z) for k,v in commit_by_source.items() if k[0]=='procurement.purchaseorder' and str(k[2])==str(r['wbsId'])),Z)
        r['openCommitted']=r['contractorOpen']+r['materialOpen'];r['etc']=r['openCommitted']+r['uncommitted']+r['contingency'];r['eac']=r['actual']+r['etc']
    return sorted(by.values(),key=lambda x:(x['wbsId'] is None,x['wbs']))


def cost_to_complete(authz,p,as_of=None,wbs_id=None):
    need(authz,p,'cost_to_complete');need(authz,p,'contract_finance','view');on,_,_=dates(as_of)
    rows=_cost_rows(authz,p,on,wbs_id);keys=['actual','contractorActual','materialActual','contractorCommitted','materialCommitted','openCommitted','uncommitted','contingency','etc','eac']
    return {'kind':'cost-to-complete','project':project_meta(p),'asOf':on,'rows':rows,'totals':{k:sum((r[k] for r in rows),Z) for k in keys},
            'sourceScope':source_scope(authz,p,['work_order','purchase_order','contractor_bill','material_bill']),'rules':['ETC = open committed remaining + uncommitted forecast + contingency. EAC = actual + ETC.',
                     'Contractor actual = posted certified measurement allocations before tax; cleared payment is settlement, not a second cost.',
                     'WO residual = max(net WO commitment − accrued certified work, 0); signed but unbilled measurement is not accrued actual.',
                     'Supplier financial accrued exposure = signed supplier AP events net reversals, landed INR including configured tax/freight. Recoverable GST is included only to reconcile financial commitments; this is not audited accounting cost. Inventory consumption is not added again. PL-07 consumption-cost reports use a different stated basis.',
                     'Future labour/plant costs are uncommitted assumptions until their source ledgers are delivered.'],
            'permissions':{'edit':can(authz,p,'cost_to_complete','edit_draft'),'publish':can(authz,p,'cost_to_complete','publish'),'export':can(authz,p,'cost_to_complete','export')}}


@transaction.atomic
def ctc_input(user,authz,p,wbs,version,uncommitted,contingency,note):
    p=open_project(p);need(authz,p,'cost_to_complete','edit_draft');need(authz,p,'contract_finance','view')
    if wbs.project_id!=p.pk or not wbs.is_active:raise DomainError('Choose active WBS of this project')
    if min(uncommitted,contingency)<0 or not note.strip():raise DomainError('Non-negative forecasts and explicit assumptions required')
    old=CtcInput.objects.filter(project=p,wbs=wbs).order_by('-version','-at').first()
    if version!=(old.version if old else 0):raise DomainError('Forecast input changed; reload it',code='STALE_VERSION',status=409)
    i=CtcInput.objects.create(project=p,wbs=wbs,uncommitted=uncommitted,contingency=contingency,note=note.strip(),created_by=user,version=version+1)
    audit('cost_to_complete.input',None,actor=user,org_id=p.org_id,object_type='contracts.ctcinput',object_id=str(i.pk),reason=note,data={'version':i.version})
    emit('cost_to_complete.input',f'ctc-input:{i.pk}',{'projectId':str(p.pk)});return i


def schedule_actual(authz,p,as_of=None,wbs_id=None):
    need(authz,p,'contract_schedule');on,_,_=dates(as_of);end=cutoff(on);keep=scope_nodes(p,wbs_id)
    available=scoped(Schedule,authz,p).filter(approved_at__lt=end).order_by('revision_no')
    base=available.filter(is_baseline=True).first();current=available.last()
    if not base or not current:
        return {'kind':'schedule-vs-actual','project':project_meta(p),'asOf':on,'rows':[],'totals':{'activities':0,'completed':0,'late':0},'hasBaseline':False,
                'rules':['Approve the original schedule before comparison.'],'permissions':{'export':can(authz,p,'contract_schedule','export')}}
    progress={}
    for e in ProgressEvent.objects.filter(project=p,at__lt=end).order_by('activity_key','-at','-pk'):
        progress.setdefault(e.activity_key,e)
    b=base.approved_snapshot;c=current.approved_snapshot
    activities={a.key:a for a in current.activities.select_related('wbs','uom')}
    rows=[]
    for key in sorted(set(b)|set(c)):
        original=b.get(key,{});revised=c.get(key,{});a=activities.get(key);wbs=(revised or original).get('wbs')
        if wbs_id and wbs not in {str(x) for x in keep}:continue
        e=progress.get(key);finish=e.actual_finish if e and e.actual_finish and e.actual_finish<=on else None
        baseline_finish=date.fromisoformat(original['finish']) if original.get('finish') else None
        current_finish=date.fromisoformat(revised['finish']) if revised.get('finish') else None
        # Never invent an actual finish for incomplete activity; projected date is explicitly labeled.
        projected=max(current_finish,on) if current_finish and not finish else None
        variance=(finish-baseline_finish).days if finish and baseline_finish else None
        projected_variance=(projected-baseline_finish).days if projected and baseline_finish else None
        dpr=scoped(Dpr,authz,p).filter(status='approved',approved_at__lt=end,report_date__lte=on,lines__activity_key=key).distinct()
        dpr_qty=sum((l.qty for d in dpr for l in d.lines.filter(activity_key=key)),Z)
        mb=Measurement.objects.filter(project=p,status='approved',verified_at__lt=end,measured_on__lte=on,line__wbs_id=wbs).filter(authz.scope_q('measurement','view')) if wbs else Measurement.objects.none()
        mb_by_uom=defaultdict(lambda:Z)
        for m in mb.select_related('line'):mb_by_uom[m.line.uom]+=m.qty
        rows.append({'key':key,'name':(revised or original).get('name',key),'wbsId':wbs,'wbs':a.wbs.code if a and a.wbs_id else None,
                     'baselineStart':original.get('start'),'baselineFinish':baseline_finish,'currentStart':revised.get('start'),'currentFinish':current_finish,
                     'actualStart':e.actual_start if e and e.actual_start and e.actual_start<=on else None,'actualFinish':finish,'projectedFinish':projected,
                     'varianceDays':variance,'projectedVarianceDays':projected_variance,'varianceBasis':'actual calendar days' if finish else 'projected calendar days',
                     'percentComplete':e.percent_complete if e else Z,'late':(variance or projected_variance or 0)>0,'dprQty':dpr_qty,'dprUom':a.uom.code if a and a.uom_id else '',
                     'verifiedWbsQuantities':[{'uom':u,'qty':v} for u,v in sorted(mb_by_uom.items())],
                     'measurementBasis':'WBS-associated verified quantities, not attributed to individual schedule activities',
                     'sources':[{'documentNo':d.document_no,'link':'/projects/dpr/'+str(d.pk)} for d in dpr],
                     'progressSource':{'source':e.source,'note':e.note,'at':e.at} if e else None})
    return {'kind':'schedule-vs-actual','project':project_meta(p),'asOf':on,'rows':rows,'hasBaseline':True,
            'baseline':{'id':str(base.pk),'documentNo':base.document_no,'revision':base.revision_no},'current':{'id':str(current.pk),'documentNo':current.document_no,'revision':current.revision_no},
            'totals':{'activities':len(rows),'completed':sum(bool(r['actualFinish']) for r in rows),'late':sum(r['late'] for r in rows)},
            'sourceScope':source_scope(authz,p,['schedule','dpr','measurement']),'rules':['Variance uses calendar days: actual finish minus original baseline finish; +2 is two days late.',
                     'Incomplete work has no actual finish variance. Projected finish = later of current approved finish and cutoff, clearly marked as projection.',
                     'Approved DPR progress is activity-linked; MB quantities are grouped by WBS/UOM and are not duplicated into activity completion.'],
            'permissions':{'export':can(authz,p,'contract_schedule','export')}}


def contracts_mis(authz,p,as_of=None,period_from=None,period_to=None,vendor_id=None,wbs_id=None,site_id=None):
    need(authz,p,'contracts_mis');on,start,end=dates(as_of,period_from,period_to);cut=cutoff(on);finance_scope=financial(authz,p,'contracts_mis');finance=finance_scope and can(authz,p,'contractor_bill');keep=scope_nodes(p,wbs_id)
    orders=scoped(WorkOrder,authz,p).filter(released_at__lt=cut)
    if vendor_id:orders=orders.filter(vendor_id=vendor_id)
    if wbs_id:orders=orders.filter(lines__wbs_id__in=keep).distinct()
    if site_id:
        from core.models import Site
        if not Site.objects.filter(pk=site_id,project=p).exists():raise DomainError('Site must belong to this project')
        orders=orders.filter(Q(site_id=site_id)|Q(site__isnull=True))
    rows=[];tot=defaultdict(lambda:Z);qty_tot=defaultdict(lambda:Z);period_measurements=[];period_deployments=[]
    for wo in orders.select_related('vendor').order_by('document_no'):
        lines=wo.lines.filter(wbs_id__in=keep) if wbs_id else wo.lines.all()
        line_ids=list(lines.values_list('pk',flat=True))
        ms=scoped(Measurement,authz,p).filter(wo=wo,line_id__in=line_ids,status='approved',verified_at__lt=cut,measured_on__range=(start,end))
        qty=defaultdict(lambda:Z)
        for m in ms.select_related('line'):
            qty[m.line.uom]+=m.qty;qty_tot[m.line.uom]+=m.qty;period_measurements.append({'documentNo':m.document_no,'qty':m.qty,'uom':m.line.uom,'date':m.measured_on,'link':'/contracts/measurements/'+str(m.pk)})
        # Deployment has contractor/work area, not a line-WBS allocation. Never silently apportion hours to WBS.
        deployments=scoped(LabourReport,authz,p).filter(work_order=wo,status='approved',approved_at__lt=cut,report_date__range=(start,end)) if not wbs_id else LabourReport.objects.none()
        if site_id:deployments=deployments.filter(Q(site_id=site_id)|Q(site__isnull=True))
        hours=sum((l.man_hours for d in deployments for l in d.lines.all()),Z)
        for d in deployments:period_deployments.append({'documentNo':d.document_no,'date':d.report_date,'shift':d.shift,'link':'/contracts/labour-report/'+str(d.pk)})
        row={'id':str(wo.pk),'workOrder':wo.document_no,'contractor':wo.vendor.legal_name,'vendorId':str(wo.vendor_id),'status':wo.status,'statusBasis':'Current lifecycle label; quantities and balances use the stated cutoff',
             'siteBasis':'Project-wide work (no single-site allocation)' if not wo.site_id else str(wo.site_id),
             'quantities':[{'uom':u,'qty':v,'qtyPerManHour':r2(v/hours) if hours else None} for u,v in sorted(qty.items())],
             'manHours':hours if not wbs_id else None,'productivityBasis':'Verified quantities / approved man-hours for same WO and period; not individual crew attribution' if not wbs_id else 'Unavailable under WBS filter: deployment hours have no line-WBS allocation',
             'link':'/contracts/work-orders/'+str(wo.pk),'lateAgainstWo':on>wo.end_date and not wo.certificates.filter(kind='final',status='approved',signed_at__lt=cut).exists()}
        variations=scoped(WorkOrderVariation,authz,p).filter(wo=wo,status='approved',approved_at__lt=cutoff(end),approved_at__gte=datetime.combine(start,time.min,IST),effective_from__lte=on)
        row['approvedVariations']=variations.count();row['variationLinks']=[{'documentNo':v.document_no,'link':'/contracts/variations/'+str(v.pk)} for v in variations]
        if finance:
            bills=scoped(ContractorBill,authz,p).filter(wo=wo,posted_at__lt=cut)
            allocations=BillAllocation.objects.filter(bill__in=bills,active=True,measurement__line_id__in=line_ids).select_related('bill')
            accrued=sum((a.amount for a in allocations),Z);billed_period=sum((a.amount for a in allocations if start<=a.bill.bill_date<=end),Z)
            # Financial balances are cumulative at one cutoff; period-certified value is shown separately.
            ledgers=WoLedgerEntry.objects.filter(wo=wo,on__lte=on,at__lt=cut).filter(Q(bill__in=bills)|Q(bill__isnull=True))
            held=sum((l.amount if l.kind=='retention_held' else -l.amount for l in ledgers if l.kind in ['retention_held','retention_reversed']),Z);released=sum((l.amount for l in ledgers if l.kind=='retention_released'),Z)
            if wbs_id:
                # Retention and cash are whole-bill/WO schedules, never prorated to arbitrary WBS.
                outstanding=retention=None;ageing=[]
            else:
                from .models import ContractorSettlement
                outstanding=Z;ageing=[]
                for bill in bills:
                    paid=ContractorSettlement.objects.filter(bill=bill,kind='payment',posted_at__lt=cut).aggregate(n=Sum('amount'))['n'] or Z
                    balance=bill.net_payable-paid;outstanding+=balance;days=max((on-(bill.due_date or bill.bill_date)).days,0)
                    ageing.append({'documentNo':bill.document_no,'dueDate':bill.due_date or bill.bill_date,'balance':balance,'overdueDays':days,'band':'unapplied credit' if balance<0 else 'current' if not days else '1–30' if days<=30 else '31–60' if days<=60 else '61–90' if days<=90 else '90+','link':'/contracts/invoices/'+str(bill.pk)})
                outstanding=max(outstanding,Z)
                retention=max(held-released,Z)
            row.update({'financial':{'accruedGross':accrued,'certifiedInPeriod':billed_period,'outstandingPayable':outstanding,'retentionHeld':retention,
                                      'variationDeltaInPeriod':sum((v.delta_amount for v in variations),Z),'invoiceAgeing':ageing,
                                      'basis':'Accrued work before tax; net payable/retention cumulative at cutoff; no inferred payment. WBS filter suppresses whole-order balances.'}})
            tot['accruedGross']+=accrued;tot['certifiedInPeriod']+=billed_period
            if outstanding is not None:tot['outstandingPayable']+=outstanding
            if retention is not None:tot['retentionHeld']+=retention
        else:row['financial']=None
        tot['approvedVariations']+=row['approvedVariations'];tot['manHours']+=hours;rows.append(row)
    return {'kind':'mis','project':project_meta(p),'asOf':on,'periodFrom':start,'periodTo':end,'rows':rows,'financeVisible':finance,
            'totals':{'workOrders':len(rows),'lateOrders':sum(r['lateAgainstWo'] for r in rows),'approvedVariations':int(tot['approvedVariations']),
                      'manHours':None if wbs_id else tot['manHours'],'quantities':[{'uom':u,'qty':v} for u,v in sorted(qty_tot.items())],
                      'financial':{k:(None if wbs_id and k in ['outstandingPayable','retentionHeld'] else tot[k]) for k in ['accruedGross','certifiedInPeriod','outstandingPayable','retentionHeld']} if finance else None},
            'sources':{'measurements':period_measurements,'deployments':period_deployments},
            'filters':{'vendorId':vendor_id,'wbsId':wbs_id,'siteId':site_id},
            'sourceScope':source_scope(authz,p,['work_order','measurement','labour_report']+(['contractor_bill'] if finance_scope else [])),'rules':['All cards share the same IST cutoff. Quantity/productivity period differs explicitly from cumulative financial balances.',
                     'Only approved measurements/deployment and posted AP/confirmed settlements contribute. Different UOMs are never added.',
                     'Project-wide WO/deployment records remain labeled when a site is selected; they are not assigned silently to one site.',
                     'Payables, invoice values and retention are masked unless this principal has explicit contract_finance.view authority.'],
            'permissions':{'export':can(authz,p,'contracts_mis','export'),'publish':can(authz,p,'contracts_mis','publish')}}


def report(authz,p,kind,**filters):
    if kind=='cash-flow':return cash_flow(authz,p,filters.get('as_of'),filters.get('period_from'),filters.get('period_to'))
    if kind=='cost-to-complete':return cost_to_complete(authz,p,filters.get('as_of'),filters.get('wbs_id'))
    if kind=='schedule-vs-actual':return schedule_actual(authz,p,filters.get('as_of'),filters.get('wbs_id'))
    if kind=='mis':return contracts_mis(authz,p,**filters)
    raise DomainError('Unknown contracts report')


@transaction.atomic
def publish(user,authz,p,kind,name,assumptions,filters):
    p=open_project(p);resource=KINDS.get(kind)
    if not resource:raise DomainError('Unknown report')
    need(authz,p,resource,'publish')
    if not name.strip() or not assumptions.strip():raise DomainError('Name the published report and record its assumptions')
    if PublishedReport.objects.filter(project=p,kind=kind,name__iexact=name.strip()).exists():raise DomainError('Published report name already exists',code='DUPLICATE_REPORT_NAME',status=409)
    data=plain(report(authz,p,kind,**filters));r=PublishedReport.objects.create(project=p,kind=kind,name=name.strip(),as_of=filters.get('as_of') or business_date(),assumptions=assumptions.strip(),data=data,created_by=user)
    audit('contracts_report.publish',None,actor=user,org_id=p.org_id,object_type='contracts.publishedreport',object_id=str(r.pk),data={'kind':kind,'asOf':str(r.as_of)})
    emit('contracts_report.published',f'contracts-report:{r.pk}',{'projectId':str(p.pk),'id':str(r.pk),'kind':kind});return r


def published_read(authz,r):
    resource=KINDS.get(r.kind)
    if not resource:deny()
    need(authz,r.project,resource)
    if r.kind in ('cash-flow','cost-to-complete'):need(authz,r.project,'contract_finance','view')
    data=dict(r.data)
    if r.kind=='mis' and not (financial(authz,r.project,resource) and can(authz,r.project,'contractor_bill')):
        data['financeVisible']=False;data['totals']={**data.get('totals',{}),'financial':None};data['rows']=[{**row,'financial':None} for row in data.get('rows',[])]
    # Recheck linked records rather than trusting the publisher's wider scope or cached URLs.
    from .models import ContractorSettlement
    registry={'/contracts/work-orders/':(WorkOrder,'work_order'),'/contracts/invoices/settlements/':(ContractorSettlement,'contractor_settlement'),
              '/contracts/invoices/':(ContractorBill,'contractor_bill'),'/contracts/measurements/':(Measurement,'measurement'),
              '/contracts/labour-report/':(LabourReport,'labour_report'),'/contracts/variations/':(WorkOrderVariation,'wo_variation'),
              '/procurement/purchase-orders/':(PurchaseOrder,'purchase_order'),'/procurement/billing/':(MaterialBill,'material_bill'),'/procurement/issues/':(__import__('procurement.models',fromlist=['MaterialIssue']).MaterialIssue,'material_issue'),
              '/projects/dpr/':(Dpr,'dpr')}
    def verify(value):
        if isinstance(value,dict):
            for k,v in value.items():
                if k in ('link','sourceLink') and isinstance(v,str):
                    for prefix,(model,res) in registry.items():
                        if v.startswith(prefix):
                            pk=v[len(prefix):].split('/')[0]
                            obj=model.objects.filter(pk=pk).first()
                            if not obj or not authz.can(res,'view',obj).allowed:deny('A report source is no longer in your scope')
                            break
                else:verify(v)
        elif isinstance(value,list):
            for x in value:verify(x)
    verify(data)
    for key in ('baseline','current'):
        if isinstance(data.get(key),dict) and data[key].get('id'):
            obj=Schedule.objects.filter(pk=data[key]['id']).first()
            if not obj or not authz.can('schedule','view',obj).allowed:deny('The schedule source is no longer in your scope')
    return data
