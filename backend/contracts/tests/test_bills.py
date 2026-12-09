"""WK-06 acceptance: exact certified MB allocation, independent AP posting and real settlement separation."""
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
import pytest
from django.db import close_old_connections
from core.services import business_date
from contracts.models import ContractorBill,BillAllocation,ContractorApEvent,CashMovement,WorkOrder,WoLedgerEntry
from .test_work_orders import release,key,go
from .test_execution import verified,attach,measurement_body

pytestmark=pytest.mark.django_db
BASE='/api/v1/contractor-bills'


def body(wo,mb,invoice='WO/INV/001',claimed=None):
    return {'woId':wo['id'],'kind':'ra','invoiceNo':invoice,'billDate':str(business_date()),'allocations':[{'measurementId':mb['id'],'claimedQty':claimed or mb['qty']}]}


def draft(client_for,wo,mb,invoice='WO/INV/001',**extra):
    c=client_for('accounts');r=c.post(BASE,{**body(wo,mb,invoice),**extra},format='json',**key());assert r.status_code==201,r.data
    return r.data


def post(client_for,wo,mb,invoice='WO/INV/001',**extra):
    c=client_for('accounts');d=draft(client_for,wo,mb,invoice,**extra);attach(c,d,'contracts.contractorbill')
    assert go(c,d,'submit',BASE).data['status']=='in_review'
    first=go(client_for('billing.sky'),d,'approve',BASE,note='Measurements reconciled');assert first.status_code==200,first.data
    assert first.data['status']=='in_review'
    r=go(client_for('finance.checker'),d,'approve',BASE,note='Financial basis verified');assert r.status_code==200,r.data
    return r.data


def test_posting_uses_verified_rate_claimed_reconciliation_and_retention(seeded,client_for):
    _,wo=release(client_for);mb=verified(client_for,wo,'10');accounts=client_for('accounts')
    b=body(wo,mb,claimed='12')
    assert accounts.post(BASE,b,format='json',**key()).status_code==422
    d=post(client_for,wo,mb,reconciliationReason='Only 10 measured against contractor claim of 12',allocations=[{'measurementId':mb['id'],'claimedQty':'12'}])
    assert d['gross']=='10000' and d['claimedAmount']=='12000' and d['retentionAmount']=='500' and d['netPayable']=='9500'
    assert d['allocations'][0]['rate']=='1000' and d['allocations'][0]['certifiedQty']=='10'
    e=ContractorApEvent.objects.get(bill_id=d['id'],kind='bill');assert e.debit_total==e.credit_total==Decimal('10000')
    assert WoLedgerEntry.objects.get(bill_id=d['id'],kind='retention_held').amount==Decimal('500')
    assert CashMovement.objects.count()==0
    assert go(client_for('finance.checker'),d,'approve',BASE,note='retry').status_code==409
    assert ContractorApEvent.objects.filter(bill_id=d['id'],kind='bill').count()==1
    assert accounts.patch(BASE+'/'+d['id'],{'expectedVersion':d['version'],'remarks':'silent rewrite'},format='json').status_code==409


def test_allocation_reservation_duplicates_scope_and_replay_revocation(seeded,client_for):
    from iam.models import RoleAssignment
    _,wo=release(client_for);mb=verified(client_for,wo,'10');c=client_for('accounts');b=body(wo,mb);k=key()
    r=c.post(BASE,b,format='json',**k);assert r.status_code==201,r.data
    d=r.data;assert c.post(BASE,b,format='json',**k).data['id']==d['id']
    assert c.post(BASE,{**b,'invoiceNo':'changed'},format='json',**k).status_code==409
    assert c.post(BASE,{**b,'invoiceNo':'NEW'},format='json',**key()).data['code']=='MEASUREMENT_ALREADY_BILLED'
    assert c.post(BASE,{**b,'invoiceNo':'wo inv 001'},format='json',**key()).data['code']=='DUPLICATE_INVOICE'
    assert client_for('pm.met').get(BASE+'/'+d['id']).status_code==404
    assert c.patch(BASE+'/'+d['id'],{'expectedVersion':999,'remarks':'stale'},format='json').status_code==409
    assert go(c,d,'cancel',BASE,note='Duplicate draft cancelled').data['status']=='cancelled'
    assert not BillAllocation.objects.get(bill_id=d['id']).active
    assert c.post(BASE,{**b,'invoiceNo':'NEW'},format='json',**key()).status_code==201
    RoleAssignment.objects.filter(user__username='accounts').delete()
    assert c.post(BASE,b,format='json',**k).status_code==404


def test_payables_masked_without_finance_scope_and_exports_scoped(seeded,client_for):
    _,wo=release(client_for);mb=verified(client_for,wo,'10');d=draft(client_for,wo,mb)
    engineer=client_for('eng.sky').get(BASE+'/'+d['id']);assert engineer.status_code==200,engineer.data
    assert engineer.data['financialVisible'] is False and 'netPayable' not in engineer.data and 'rate' not in engineer.data['allocations'][0]
    csv=client_for('eng.sky').get(BASE+'/'+d['id']+'/export');assert csv.status_code==200
    assert ',1000,' not in csv.content.decode('utf-8-sig') and ',9500,' not in csv.content.decode('utf-8-sig')
    assert client_for('pm.met').get(BASE+'/'+d['id']+'/export').status_code==404
    assert client_for('accounts').get(BASE+'/'+d['id']+'/export').status_code==200
    assert go(client_for('accounts'),d,'submit',BASE).data['code']=='PROOF_REQUIRED'
    attach(client_for('accounts'),d,'contracts.contractorbill');go(client_for('accounts'),d,'submit',BASE)
    assert go(client_for('accounts'),d,'approve',BASE).status_code==403


def settlement(client_for,wo,kind,amount,reference,bill=None):
    c=client_for('accounts');data={'woId':wo['id'],'kind':kind,'amount':amount,'on':str(business_date()),'reference':reference}
    if bill:data['billId']=bill['id']
    r=c.post('/api/v1/contractor-settlements',data,format='json',**key());assert r.status_code==201,r.data
    s=r.data;attach(c,s,'contracts.contractorsettlement');assert go(c,s,'submit','/api/v1/contractor-settlements').status_code==200
    out=go(client_for('finance.checker'),s,'approve','/api/v1/contractor-settlements');assert out.status_code==200,out.data
    return out.data


def test_separate_advance_recovery_payment_and_retention_schedule(seeded,client_for):
    _,wo=release(client_for);order=WorkOrder.objects.get(pk=wo['id']);order.advance_pct=10;order.advance_recovery_pct=20;order.save(update_fields=['advance_pct','advance_recovery_pct'])
    s=settlement(client_for,wo,'advance','10000','BANK/ADV/001');assert s['status']=='posted'
    assert CashMovement.objects.get(source_id=s['id']).amount==10000
    mb=verified(client_for,wo,'10');d=post(client_for,wo,mb)
    assert d['advanceRecovery']=='2000' and d['netPayable']=='7500'
    assert d['ledger']['advanceOutstanding']=='8000' and d['ledger']['retentionOutstanding']=='500'
    s=settlement(client_for,wo,'payment','7500','BANK/PAY/001',d);assert s['status']=='posted'
    bill=ContractorBill.objects.get(pk=d['id']);assert bill.status=='paid' and bill.paid_amount==7500
    assert CashMovement.objects.count()==2
    assert client_for('accounts').post('/api/v1/contractor-settlements',{'woId':wo['id'],'billId':d['id'],'kind':'payment','amount':'1','on':str(business_date()),'reference':'OVER'},format='json',**key()).data['code']=='PAYMENT_EXCESS'
    assert client_for('accounts').post('/api/v1/contractor-settlements',{'woId':wo['id'],'kind':'retention_release','amount':'500','on':str(business_date()),'reference':'RET'},format='json',**key()).data['code']=='RETENTION_NOT_DUE'
    assert client_for('eng.sky').get('/api/v1/contractor-settlements/'+s['id']).status_code==404


def test_negative_verified_adjustment_posts_credit_without_rewriting_original(seeded,client_for):
    _,wo=release(client_for);mb=verified(client_for,wo,'10');original=post(client_for,wo,mb)
    c=client_for('eng.sky');b=measurement_body(wo,'2');b.update(adjustsId=mb['id'],adjustmentSign=-1,adjustmentReason='Joint corrected excess length')
    r=c.post('/api/v1/measurements',b,format='json',**key());assert r.status_code==201,r.data
    adjustment=r.data;attach(c,adjustment,'contracts.measurement');go(c,adjustment,'submit','/api/v1/measurements');go(client_for('measurement.sky'),adjustment,'approve','/api/v1/measurements')
    credit=post(client_for,wo,adjustment,'CN/001',kind='credit')
    assert credit['gross']=='-2000' and credit['retentionAmount']=='-100' and credit['netPayable']=='-1900'
    assert credit['ledger']['retentionOutstanding']=='400'
    assert ContractorBill.objects.get(pk=original['id']).gross==10000
    assert BillAllocation.objects.filter(measurement_id=mb['id'],active=True).count()==1
    assert CashMovement.objects.count()==0


@pytest.mark.django_db(transaction=True)
def test_concurrent_submissions_cannot_allocate_the_same_measurement(seeded,client_for):
    from rest_framework.test import APIClient
    from iam.models import User
    _,wo=release(client_for);mb=verified(client_for,wo,'10')
    def writer(n):
        close_old_connections()
        try:
            c=APIClient();c.force_authenticate(User.objects.get(username='accounts'))
            r=c.post(BASE,body(wo,mb,f'PARALLEL/{n}'),format='json',**key());return r.status_code,r.data.get('code')
        finally:close_old_connections()
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(writer,[1,2]))
    assert sorted(r[0] for r in results)==[201,409],results
    assert next(r[1] for r in results if r[0]==409)=='MEASUREMENT_ALREADY_BILLED'
    assert BillAllocation.objects.filter(measurement_id=mb['id'],active=True).count()==1


def test_settlement_versions_references_proof_and_independent_authority(seeded,client_for):
    from iam.models import RoleAssignment
    _,wo=release(client_for);mb=verified(client_for,wo,'10');d=post(client_for,wo,mb);c=client_for('accounts')
    b={'woId':wo['id'],'billId':d['id'],'kind':'payment','amount':'1000','on':str(business_date()),'reference':'BANK/001'}
    s=c.post('/api/v1/contractor-settlements',b,format='json',**key());assert s.status_code==201,s.data
    s=s.data
    assert c.post('/api/v1/contractor-settlements',{**b,'reference':'bank 001'},format='json',**key()).data['code']=='DUPLICATE_SETTLEMENT'
    assert c.patch('/api/v1/contractor-settlements/'+s['id'],{'expectedVersion':999,'amount':'500'},format='json').status_code==409
    assert go(c,s,'submit','/api/v1/contractor-settlements').data['code']=='PROOF_REQUIRED'
    attach(c,s,'contracts.contractorsettlement');assert go(c,s,'submit','/api/v1/contractor-settlements').status_code==200
    assert go(c,s,'approve','/api/v1/contractor-settlements').status_code==403
    RoleAssignment.objects.filter(user__username='finance.checker').update(amount_ceiling=Decimal('100'))
    assert go(client_for('finance.checker'),s,'approve','/api/v1/contractor-settlements').status_code==403
    assert CashMovement.objects.count()==0


def test_credit_restores_only_the_recovery_on_its_original_bill(seeded,client_for):
    _,wo=release(client_for);order=WorkOrder.objects.get(pk=wo['id']);order.advance_pct=10;order.advance_recovery_pct=20;order.save(update_fields=['advance_pct','advance_recovery_pct'])
    # Original was billed with no funded advance and therefore recovered zero.
    mb=verified(client_for,wo,'10');original=post(client_for,wo,mb)
    assert original['advanceRecovery']=='0'
    settlement(client_for,wo,'advance','10000','BANK/LATER/ADV')
    second=verified(client_for,wo,'10');post(client_for,wo,second,'WO/INV/002')
    c=client_for('eng.sky');b=measurement_body(wo,'2');b.update(adjustsId=mb['id'],adjustmentSign=-1,adjustmentReason='Correct original unrecovered work')
    r=c.post('/api/v1/measurements',b,format='json',**key());a=r.data;attach(c,a,'contracts.measurement');go(c,a,'submit','/api/v1/measurements');go(client_for('measurement.sky'),a,'approve','/api/v1/measurements')
    credit=post(client_for,wo,a,'CN/UNRECOVERED',kind='credit')
    assert credit['advanceRecovery']=='0' and credit['ledger']['advanceRecovered']=='2000'
