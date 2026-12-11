"""WK-06 certified contractor bills and independently confirmed cash settlements.

All writers lock project → WO → measurements/bill → ledgers. Bill allocations reserve entire signed MB rows;
posted work is an AP accrual, while cleared cash is a separately approved settlement. No draft creates cash or cost.
"""
from calendar import monthrange
from datetime import timedelta
from decimal import Decimal
import re
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from core.services import DomainError, audit, business_date, check_version, emit, next_document_no
from files.models import FileObject
from workflow import engine
from .common import EDITABLE, Z, need, open_project, r2, stamp, decide
from .models import ContractorBill, BillAllocation, ContractorApEvent, WoLedgerEntry, CashMovement, WorkOrder, Measurement

POSTED=('posted','paid')


def normalized(value): return re.sub(r'[^A-Z0-9]','',str(value).upper())


def lock_wo(wo):
    open_project(wo.project)
    return WorkOrder.objects.select_for_update(of=('self',)).select_related('vendor','project').get(pk=wo.pk)


def ledger_balances(wo):
    sums={r['kind']:r['amount'] or Z for r in wo.ledger.values('kind').annotate(amount=Sum('amount'))}
    return {'advancePaid':sums.get('advance_paid',Z),'advanceRecovered':sums.get('advance_recovered',Z)-sums.get('recovery_reversed',Z),
            'advanceOutstanding':sums.get('advance_paid',Z)-sums.get('advance_recovered',Z)+sums.get('recovery_reversed',Z),
            'retentionHeld':sums.get('retention_held',Z)-sums.get('retention_reversed',Z),
            'retentionReleased':sums.get('retention_released',Z),
            'retentionOutstanding':sums.get('retention_held',Z)-sums.get('retention_reversed',Z)-sums.get('retention_released',Z)}


def _proof(obj):
    if not FileObject.objects.filter(owner_type=obj._meta.label_lower,owner_id=obj.pk,status='complete',is_removed=False,is_current=True).exists():
        raise DomainError('Upload invoice / settlement proof before submission',code='PROOF_REQUIRED',status=409)


def _allocate(bill, lines):
    if not lines: raise DomainError('Select verified unbilled measurements',field_errors={'allocations':['Required']})
    ids=[str(d['measurementId']) for d in lines]
    if len(ids)!=len(set(ids)):raise DomainError('Measurement is repeated',code='DUPLICATE_ALLOCATION',status=409)
    measurements={str(m.pk):m for m in Measurement.objects.select_for_update().filter(pk__in=ids,wo=bill.wo,status='approved').order_by('pk')}
    if len(measurements)!=len(ids):raise DomainError('Every allocation must be an approved measurement of this work order',code='MEASUREMENT_NOT_VERIFIED',status=409)
    if BillAllocation.objects.filter(measurement_id__in=ids,active=True).exclude(bill=bill).exists():
        raise DomainError('A measurement is already reserved or billed',code='MEASUREMENT_ALREADY_BILLED',status=409)
    bill.allocations.all().delete()
    for d in lines:
        m=measurements[str(d['measurementId'])];claimed=Decimal(str(d['claimedQty']))
        if not claimed.is_finite() or claimed==0 or (claimed>0)!=(m.qty>0):raise DomainError('Claimed quantity must have the same direction as certified quantity')
        if bill.kind=='credit' and m.qty>=0 or bill.kind!='credit' and m.qty<=0:
            raise DomainError('Negative adjustment measurements belong on a credit bill; positive measurements belong on RA/final bills',code='BILL_DIRECTION_MISMATCH',status=409)
        if m.kind=='adjustment' and m.qty<0:
            if not m.adjusts_id or not BillAllocation.objects.filter(measurement_id=m.adjusts_id,active=True,bill__status__in=POSTED).exists():
                raise DomainError('Bill the original verified measurement before its negative adjustment credit',code='ORIGINAL_NOT_BILLED',status=409)
        BillAllocation.objects.create(bill=bill,measurement=m,qty=m.qty,claimed_qty=claimed,rate=m.rate,amount=m.amount,active=True)


def calculate(bill):
    wo=bill.wo;balances=ledger_balances(wo);rows=list(bill.allocations.select_related('measurement'))
    if not rows:raise DomainError('Add verified measurement allocations')
    gross=sum((r.amount for r in rows),Z)
    if any(abs(r.claimed_qty*r.rate)>=Decimal('10000000000000000') for r in rows):raise DomainError('Claimed value exceeds supported monetary precision')
    claimed=sum((r2(r.claimed_qty*r.rate) for r in rows),Z)
    if any(abs(v)>=Decimal('10000000000000000') for v in [gross,claimed]):raise DomainError('Bill value exceeds supported monetary precision')
    if (bill.kind=='credit' and gross>=0) or (bill.kind!='credit' and gross<=0):raise DomainError('Certified bill value has an invalid direction')
    terms=bill.terms_snapshot
    bill.gross=r2(gross);bill.claimed_amount=r2(claimed)
    bill.gst_amount=r2(gross*Decimal(terms['gstPct'])/100);bill.tds_amount=r2(gross*Decimal(terms['tdsPct'])/100)
    bill.retention_amount=r2(gross*Decimal(terms['retentionPct'])/100)
    recovery=r2(abs(gross)*Decimal(terms['advanceRecoveryPct'])/100)
    if gross>0:bill.advance_recovery=min(recovery,max(balances['advanceOutstanding'],Z))
    else:
        # A credit restores only recovery/retention actually held on the original bills, never an invented balance.
        source_bills={}
        for allocation in rows:
            original=BillAllocation.objects.filter(measurement_id=allocation.measurement.adjusts_id,active=True,bill__status__in=POSTED).select_related('bill').first()
            if original and original.bill.gross>0:
                source,credit_value=source_bills.get(str(original.bill_id),(original.bill,Z))
                source_bills[str(original.bill_id)]=(source,credit_value+abs(allocation.amount))
        prior_credits=list(wo.bills.filter(kind='credit',status__in=POSTED).exclude(pk=bill.pk))
        restoration={}
        for source_id,(source,value) in source_bills.items():
            already=sum((Decimal(c.terms_snapshot.get('creditRecoveryByBill',{}).get(source_id,'0')) for c in prior_credits),Z)
            restoration[source_id]=min(r2(source.advance_recovery*value/source.gross),max(source.advance_recovery-already,Z))
        bill.terms_snapshot['creditRecoveryByBill']={k:f'{v.normalize():f}' for k,v in restoration.items()}
        bill.advance_recovery=-min(sum(restoration.values(),Z),max(balances['advanceRecovered'],Z))
        if -bill.retention_amount>balances['retentionOutstanding']:
            raise DomainError('Credit retention exceeds unreleased retention; reconcile the released amount first',code='RETENTION_EXCESS',status=409)
    deductions=[];total=Z
    for d in bill.other_deductions:
        amount=r2(d['amount']);reason=str(d.get('reason','')).strip()
        if amount<=0 or not reason:raise DomainError('Every deduction requires a positive amount and reason')
        total+=amount;deductions.append({'reason':reason[:500],'amount':f'{amount.normalize():f}'})
    if gross<0 and deductions:raise DomainError('A credit bill cannot add cash deductions; enter a separate reasoned correction')
    bill.other_deductions=deductions;bill.other_total=r2(total)
    bill.net_payable=r2(gross+bill.gst_amount-bill.retention_amount-bill.tds_amount-bill.advance_recovery-total)
    if gross>0 and bill.net_payable<0:raise DomainError('Deductions exceed certified payable',code='DEDUCTION_EXCESS',status=409)
    if any(r.claimed_qty!=r.qty for r in rows) and not bill.reconciliation_reason.strip():
        raise DomainError('Explain contractor claimed versus certified quantity differences',field_errors={'reconciliationReason':['Required']})
    if any(abs(getattr(bill,f))>=Decimal('10000000000000000') for f in ['gross','claimed_amount','gst_amount','tds_amount','retention_amount','advance_recovery','other_total','net_payable']):raise DomainError('Bill amount exceeds supported monetary precision')
    bill.due_date=bill.bill_date+timedelta(days=int(terms['paymentTermsDays']))
    return bill


def check(bill):
    if bill.wo.status!='released':raise DomainError('Bill only an open released work order',code='WO_NOT_RELEASED',status=409)
    if bill.bill_date>business_date() or bill.bill_date<bill.wo.start_date:raise DomainError('Invoice date must be within the elapsed work period')
    if bill.period_from and bill.period_to and bill.period_from>bill.period_to:raise DomainError('Billing period ends before it starts')
    if bill.period_to and bill.period_to>bill.bill_date:raise DomainError('Billing period cannot end after invoice date')
    if bill.allocations.filter(measurement__measured_on__gt=bill.bill_date).exists():raise DomainError('Invoice predates its verified work')
    if bill.allocations.exclude(measurement__status='approved').exists():raise DomainError('Every measurement must remain verified')
    if bill.kind=='final':
        if not bill.wo.certificates.filter(kind='final',status='approved').exists():raise DomainError('Final bill needs signed final completion certification',code='NO_FINAL_WCC',status=409)
        selected=bill.allocations.values_list('measurement_id',flat=True)
        if bill.wo.measurements.filter(status='approved').exclude(pk__in=selected).exclude(allocations__active=True,allocations__bill__status__in=POSTED).exists():
            raise DomainError('Final bill must reconcile all remaining verified measurements',code='UNBILLED_MEASUREMENTS',status=409)
    calculate(bill)


@transaction.atomic
def create(user,authz,wo,data,lines):
    wo=lock_wo(wo)
    if wo.status!='released':raise DomainError('Bill only released work orders',code='WO_NOT_RELEASED',status=409)
    invoice=str(data['invoice_no']).strip();key=normalized(invoice)
    if not key:raise DomainError('Enter a valid contractor invoice reference')
    # Entity/vendor lock serializes normalized references across WOs and projects.
    from vendors.models import Vendor
    Vendor.objects.select_for_update().get(pk=wo.vendor_id)
    if ContractorBill.objects.filter(entity=wo.entity,vendor=wo.vendor,invoice_key=key).exists():raise DomainError('Contractor invoice number already exists',code='DUPLICATE_INVOICE',status=409)
    b=ContractorBill(org=wo.org,entity=wo.entity,project=wo.project,wo=wo,vendor=wo.vendor,created_by=user,updated_by=user,
                     kind=data.get('kind','ra'),invoice_no=invoice,invoice_key=key,bill_date=data['bill_date'],period_from=data.get('period_from'),period_to=data.get('period_to'),
                     remarks=data.get('remarks',''),reconciliation_reason=data.get('reconciliation_reason',''),other_deductions=data.get('other_deductions',[]),
                     ra_no=(wo.bills.order_by('-ra_no').values_list('ra_no',flat=True).first() or 0)+1,
                     terms_snapshot={k:f'{Decimal(getattr(wo,f)).normalize():f}' for k,f in [('gstPct','gst_pct'),('tdsPct','tds_pct'),('retentionPct','retention_pct'),('advanceRecoveryPct','advance_recovery_pct')]})
    b.terms_snapshot.update({'paymentTermsDays':wo.payment_terms_days,'woRevision':wo.revision,'rateBasis':'Verified measurement line revision','taxBasis':'Agreed WO percentages on certified pre-tax gross'})
    need(authz,b,'create_draft');b.document_no=next_document_no(wo.entity,'CB');b.save();_allocate(b,lines);check(b);b.save()
    audit('contractor_bill.create',b,actor=user);emit('contractor_bill.created',f'cb:{b.pk}:created',{'id':str(b.pk)})
    return b


@transaction.atomic
def update(user,authz,b,version,data,lines):
    lock_wo(b.wo);b=ContractorBill.objects.select_for_update().get(pk=b.pk);check_version(b,version);need(authz,b,'edit_draft')
    if b.status not in EDITABLE:raise DomainError('Submitted or posted bills are frozen',code='NOT_EDITABLE',status=409)
    for k in ['bill_date','period_from','period_to','remarks','reconciliation_reason','other_deductions']:
        if k in data:setattr(b,k,data[k])
    if lines is not None:_allocate(b,lines)
    check(b);stamp(b,user,'update');return b


def _entries(items):
    rows=[]
    for account,debit in items:
        debit=r2(debit)
        if debit:rows.append({'account':account,'debit':f'{max(debit,Z).normalize():f}','credit':f'{max(-debit,Z).normalize():f}'})
    return rows


def _event(user,wo,bill,key,kind,items):
    rows=_entries(items);debit=sum((Decimal(r['debit']) for r in rows),Z);credit=sum((Decimal(r['credit']) for r in rows),Z)
    if debit!=credit:raise DomainError('AP event does not balance',code='UNBALANCED_AP',status=409)
    e=ContractorApEvent.objects.create(wo=wo,bill=bill,source_key=key,kind=kind,entries=rows,debit_total=debit,credit_total=credit,actor=user)
    emit('contracts.ap_event',key,{'id':str(e.pk),'workOrderId':str(wo.pk),'billId':str(bill.pk) if bill else None,'entries':rows})
    return e


def _ledger(user,b,kind,amount):
    if amount>0:WoLedgerEntry.objects.create(wo=b.wo,bill=b,kind=kind,amount=amount,on=b.bill_date,reference=b.document_no,actor=user)


def post(user,b):
    check(b)
    if not b.allocations.filter(active=True).exists():raise DomainError('Allocations were released; revise and resubmit',code='ALLOCATION_RELEASED',status=409)
    _event(user,b.wo,b,f'contractor-bill:{b.pk}:posted','credit' if b.kind=='credit' else 'bill',[
        ('CONTRACT_WORK_COST',b.gross),('INPUT_GST',b.gst_amount),('CONTRACTOR_PAYABLE',-b.net_payable),('RETENTION_PAYABLE',-b.retention_amount),
        ('TDS_PAYABLE',-b.tds_amount),('CONTRACTOR_ADVANCE',-b.advance_recovery),('CONTRACT_RECOVERIES',-b.other_total)])
    _ledger(user,b,'retention_held' if b.retention_amount>=0 else 'retention_reversed',abs(b.retention_amount))
    _ledger(user,b,'advance_recovered' if b.advance_recovery>=0 else 'recovery_reversed',abs(b.advance_recovery))
    b.posted_at=timezone.now()


def _qc_hold(bill):
    """Non-conforming work is not paid: a measured WBS with an unwaived blocking (failed mandatory) QC inspection holds the bill."""
    from quality.gates import scoped
    wbs=set(Measurement.objects.filter(allocations__bill=bill,allocations__active=True,allocations__amount__gt=0).values_list('line__wbs_id',flat=True))
    from django.db.models import Q as _Q
    for i in scoped(bill.project,wo=bill.wo).filter(blocking=True).filter(_Q(wbs_id__in=wbs)|_Q(wbs__isnull=True,wo=bill.wo)):
        if not i.waivers.filter(inspection_revision=i.revision,status='approved').exists():
            raise DomainError(f'{i.document_no}: failed mandatory QC on billed work — pass the reinspection or get an approved waiver before billing',code='QC_BILLING_HOLD',status=409,
                              field_errors={'inspectionId':[str(i.pk)]})


@transaction.atomic
def transition(user,authz,b,version,action,note=''):
    lock_wo(b.wo);b=ContractorBill.objects.select_for_update(of=('self',)).select_related('wo').get(pk=b.pk);check_version(b,version)
    def submit(o):
        ids=list(o.allocations.values_list('measurement_id',flat=True))
        list(Measurement.objects.select_for_update().filter(pk__in=ids).order_by('pk').values_list('pk',flat=True))
        if BillAllocation.objects.filter(measurement_id__in=ids,active=True).exclude(bill=o).exists():raise DomainError('Measurement is already allocated',code='MEASUREMENT_ALREADY_BILLED',status=409)
        o.allocations.update(active=True);check(o);_proof(o);_qc_hold(o)
        history=list(o.terms_snapshot.get('reviewHistory',[]))
        history.append({'version':o.version,'submittedAt':timezone.now().isoformat(),'gross':f'{o.gross.normalize():f}','netPayable':f'{o.net_payable.normalize():f}',
                        'advanceRecovery':f'{o.advance_recovery.normalize():f}','retentionAmount':f'{o.retention_amount.normalize():f}',
                        'allocations':[{'measurementId':str(a.measurement_id),'qty':f'{a.qty.normalize():f}','claimedQty':f'{a.claimed_qty.normalize():f}',
                                        'rate':f'{a.rate.normalize():f}','amount':f'{a.amount.normalize():f}'} for a in o.allocations.order_by('measurement_id')],
                        'reconciliationReason':o.reconciliation_reason,'otherDeductions':o.other_deductions})
        o.terms_snapshot={**o.terms_snapshot,'reviewHistory':history}
    def approve(o):
        before=(o.advance_recovery,o.net_payable)
        check(o)
        if before!=(o.advance_recovery,o.net_payable):raise DomainError('Advance balance changed during review; return and resubmit',code='FINANCIAL_BASIS_CHANGED',status=409)
        if o.reconciliation_reason and not note.strip():raise DomainError('Confirm the claimed/certified reconciliation in the approval note',field_errors={'note':['Required']})
        post(user,o)
    decide(user,authz,b,action,note,on_submit=submit,on_approve=approve,amount=abs(b.gross+b.gst_amount),final_status='posted')
    if b.status in ['rejected','cancelled']:b.allocations.update(active=False)
    return b


def add_months(on,months):
    n=on.month-1+months;y=on.year+n//12;m=n%12+1
    return on.replace(year=y,month=m,day=min(on.day,monthrange(y,m)[1]))


def check_settlement(s):
    wo=s.wo;balances=ledger_balances(wo)
    if wo.status not in ['released','closed']:raise DomainError('Settlement needs a released or closed work order')
    if s.on>business_date() or s.on<wo.start_date:raise DomainError('Settlement date must be within elapsed work period')
    if s.amount<=0:raise DomainError('Settlement amount must be positive')
    if s.kind=='payment':
        if not s.bill_id or s.bill.wo_id!=wo.pk or s.bill.status not in POSTED or s.bill.net_payable<=0:raise DomainError('Choose a posted positive contractor bill')
        if s.on<s.bill.bill_date:raise DomainError('Payment cannot predate the invoice')
        # Confirmed adjustment credits reduce the vendor amount payable, rather than permitting an overpayment.
        outstanding=wo.bills.filter(status__in=POSTED).aggregate(n=Sum('net_payable'),p=Sum('paid_amount'))
        vendor_open=(outstanding['n'] or Z)-(outstanding['p'] or Z)
        # AC-04 vendor payments already approved / released for this bill (not yet confirmed paid) hold the same payable.
        from accounting.payments import _reserved
        held=_reserved('contractor_bill',s.bill_id)
        if s.amount>min(s.bill.net_payable-s.bill.paid_amount-held,max(vendor_open-held,Z)):raise DomainError('Payment exceeds the bill/vendor outstanding payable'+(f' (₹{held} is already in an Accounts vendor payment)' if held else ''),code='PAYMENT_EXCESS',status=409)
    elif s.kind=='advance':
        if s.bill_id:raise DomainError('Advances belong to the work order, not a bill')
        if balances['advancePaid']+s.amount>r2(wo.total*wo.advance_pct/100):raise DomainError('Advance exceeds the signed work order limit',code='ADVANCE_EXCESS',status=409)
    elif s.kind=='retention_release':
        if s.bill_id:raise DomainError('Retention release is against the separate work-order schedule')
        cert=wo.certificates.filter(kind='final',status='approved').first()
        if not cert or s.on<add_months(cert.certified_on,wo.dlp_months):raise DomainError('Retention release needs final certification and completion of the agreed defect liability period',code='RETENTION_NOT_DUE',status=409)
        if wo.snags.filter(blocking=True,status='open').exists():raise DomainError('Blocking snag prevents retention release',code='BLOCKING_SNAG',status=409)
        if s.amount>balances['retentionOutstanding']:raise DomainError('Release exceeds held unreleased retention',code='RETENTION_EXCESS',status=409)
    else:raise DomainError('Unknown settlement kind')


@transaction.atomic
def settlement_create(user,authz,wo,data):
    from .models import ContractorSettlement
    wo=lock_wo(wo)
    if not normalized(data['reference']):raise DomainError('Enter a bank / payment reference')
    if any(normalized(r)==normalized(data['reference']) for r in wo.settlements.exclude(status__in=['cancelled','rejected']).values_list('reference',flat=True)):raise DomainError('Settlement reference already exists',code='DUPLICATE_SETTLEMENT',status=409)
    s=ContractorSettlement(org=wo.org,entity=wo.entity,project=wo.project,wo=wo,created_by=user,updated_by=user,**data)
    need(authz,s,'create_draft');check_settlement(s);s.document_no=next_document_no(wo.entity,'CBS');s.save();audit('contractor_settlement.create',s,actor=user);emit('contractor_settlement.created',f'cbs:{s.pk}',{'id':str(s.pk)})
    return s


@transaction.atomic
def settlement_transition(user,authz,s,version,action,note=''):
    from .models import ContractorSettlement
    lock_wo(s.wo);s=ContractorSettlement.objects.select_for_update(of=('self',)).select_related('wo','bill').get(pk=s.pk);check_version(s,version)
    def submit(o):check_settlement(o);_proof(o)
    def approve(o):
        check_settlement(o)
        if o.bill_id:
            bill=ContractorBill.objects.select_for_update().get(pk=o.bill_id);bill.paid_amount+=o.amount
            if bill.paid_amount==bill.net_payable:bill.status='paid'
            stamp(bill,user,'payment',o.reference,{'settlement':str(o.pk)})
            entries=[('CONTRACTOR_PAYABLE',o.amount),('BANK_CLEARING',-o.amount)]
        elif o.kind=='advance':
            WoLedgerEntry.objects.create(wo=o.wo,kind='advance_paid',amount=o.amount,on=o.on,reference=o.reference,actor=user);entries=[('CONTRACTOR_ADVANCE',o.amount),('BANK_CLEARING',-o.amount)]
        else:
            WoLedgerEntry.objects.create(wo=o.wo,kind='retention_released',amount=o.amount,on=o.on,reference=o.reference,actor=user);entries=[('RETENTION_PAYABLE',o.amount),('BANK_CLEARING',-o.amount)]
        _event(user,o.wo,o.bill,f'contractor-settlement:{o.pk}:posted',o.kind,entries)
        CashMovement.objects.create(org=o.org,entity=o.entity,project=o.project,direction='out',category='advance' if o.kind=='advance' else 'contractor',amount=o.amount,value_date=o.on,mode='bank',reference=o.reference,party=o.wo.vendor.legal_name,source_type='contracts.contractorsettlement',source_id=o.pk,operation_id=f'contract-settlement:{o.pk}',actor=user)
        o.posted_at=timezone.now()
    decide(user,authz,s,action,note,on_submit=submit,on_approve=approve,amount=s.amount,final_status='posted')
    return s


@transaction.atomic
def settlement_update(user,authz,s,version,data):
    from .models import ContractorSettlement
    lock_wo(s.wo);s=ContractorSettlement.objects.select_for_update().get(pk=s.pk);check_version(s,version);need(authz,s,'edit_draft')
    if s.status not in EDITABLE:raise DomainError('Submitted/posted settlement is frozen',code='NOT_EDITABLE',status=409)
    for key in ['amount','on','reference','remarks']:
        if key in data:setattr(s,key,data[key])
    if not normalized(s.reference):raise DomainError('Enter a bank reference')
    if any(normalized(r)==normalized(s.reference) for r in s.wo.settlements.exclude(pk=s.pk).exclude(status__in=['cancelled','rejected']).values_list('reference',flat=True)):
        raise DomainError('Settlement reference already exists',code='DUPLICATE_SETTLEMENT',status=409)
    check_settlement(s);stamp(s,user,'update');return s
