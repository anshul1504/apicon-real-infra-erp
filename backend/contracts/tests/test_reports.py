"""WK-07–10 acceptance: forecast/cash separation, accrued residuals, date variance and scoped reconciliation."""
from datetime import date,timedelta
from decimal import Decimal
import uuid
import pytest
from django.utils import timezone
from core.models import Project
from core.services import business_date
from contracts.models import (CashMovement,CashExpectation,ContractorBill,ContractorSettlement,BillAllocation,CtcInput,PublishedReport,
                             WorkOrder,WoLedgerEntry)
from iam.models import User,RoleGrant
from projects.models import ProgressEvent
from .test_work_orders import release,key
from .test_execution import verified

pytestmark=pytest.mark.django_db


def url(p,kind):return f'/api/v1/projects/{p.pk}/contracts-reports/{kind}'


def posted_bill(wo,measurement,number=1,gross='10000',net='9500'):
    user=wo.created_by
    b=ContractorBill.objects.create(org=wo.org,entity=wo.entity,project=wo.project,wo=wo,vendor=wo.vendor,kind='ra',ra_no=number,
        invoice_no=f'RA/{number}',invoice_key=f'RA{number}',bill_date=business_date(),due_date=business_date()-timedelta(days=2),gross=Decimal(gross),net_payable=Decimal(net),
        status='posted',posted_at=timezone.now(),created_by=user,updated_by=user)
    BillAllocation.objects.create(bill=b,measurement=measurement,qty=measurement.qty,rate=measurement.rate,amount=Decimal(gross))
    return b


def test_moving_expected_receipt_never_changes_cleared_cash_or_snapshot(seeded,client_for):
    p=Project.objects.get(code='SKY');c=client_for('contracts.sky');today=business_date()
    CashMovement.objects.create(org=p.org,entity=p.entity,project=p,direction='in',category='client_receipt',amount=5000,value_date=today,
                                reference='CLEARED/001',party='Client',source_type='verified_import',operation_id=str(uuid.uuid4()),actor=User.objects.get(username='finance.checker'))
    body={'direction':'in','category':'client_receipt','description':'Expected RA receipt','amount':'10000','expectedDate':str(today),'note':'Client likely payment date, not cash'}
    k=key();r=c.post(f'/api/v1/projects/{p.pk}/cash-expectations',body,format='json',**k);assert r.status_code==201,r.data
    e=r.data;assert c.post(f'/api/v1/projects/{p.pk}/cash-expectations',body,format='json',**k).data['id']==e['id']
    before=c.get(url(p,'cash-flow')+f'?periodFrom={today}&periodTo={today}').data
    assert before['totals']['actualIn']=='5000' and before['totals']['projectedIn']=='10000'
    snap=c.post(url(p,'cash-flow')+'/snapshots',{'name':'Before revised receipt','assumptions':'Expected receipt remains uncertain','periodFrom':str(today),'periodTo':str(today)},format='json',**key())
    assert snap.status_code==201,snap.data
    revised=c.patch(f"/api/v1/projects/{p.pk}/cash-expectations/{e['id']}",{'expectedVersion':e['version'],'amount':'10000','expectedDate':str(today+timedelta(days=5)),'note':'Client deferred expected date'},format='json')
    assert revised.status_code==200,revised.data
    after=c.get(url(p,'cash-flow')+f'?periodFrom={today}&periodTo={today}').data
    assert after['totals']['projectedIn']=='0' and after['totals']['actualIn']=='5000'
    assert CashMovement.objects.count()==1 and CashExpectation.objects.count()==2
    assert c.get('/api/v1/contracts-report-snapshots/'+snap.data['id']).data['report']['totals']['projectedIn']=='10000'
    stale=c.patch(f"/api/v1/projects/{p.pk}/cash-expectations/{e['id']}",{'expectedVersion':e['version'],'amount':'100','expectedDate':str(today),'note':'old'},format='json')
    assert stale.status_code==409


def test_accrued_and_paid_work_are_excluded_from_residual_commitment(seeded,client_for):
    _,d=release(client_for);p=Project.objects.get(code='SKY');wo=WorkOrder.objects.get(pk=d['id']);m=verified(client_for,d,'10')
    from contracts.models import Measurement
    b=posted_bill(wo,Measurement.objects.get(pk=m['id']))
    settlement=ContractorSettlement.objects.create(org=wo.org,entity=wo.entity,project=p,wo=wo,bill=b,kind='payment',amount=5000,on=business_date(),reference='PAY/001',
                 status='posted',posted_at=timezone.now(),created_by=wo.created_by,updated_by=wo.created_by)
    CashMovement.objects.create(org=wo.org,entity=wo.entity,project=p,direction='out',category='contractor',amount=5000,value_date=business_date(),reference='PAY/001',
                               source_type='contracts.contractorsettlement',source_id=settlement.pk,operation_id=str(uuid.uuid4()),actor=wo.created_by)
    c=client_for('contracts.sky');ctc=c.get(url(p,'cost-to-complete'));assert ctc.status_code==200,ctc.data
    assert ctc.data['totals']['actual']=='10000' and ctc.data['totals']['openCommitted']=='90000' and ctc.data['totals']['eac']=='100000'
    line=wo.lines.get();r=c.post(f'/api/v1/projects/{p.pk}/ctc-inputs',{'wbsId':str(line.wbs_id),'expectedVersion':0,'uncommitted':'2000','contingency':'500','note':'Residual scope outside the signed WO'},format='json',**key())
    assert r.status_code==201,r.data
    ctc=c.get(url(p,'cost-to-complete')).data
    assert ctc['totals']['etc']=='92500' and ctc['totals']['eac']=='102500'
    assert c.post(f'/api/v1/projects/{p.pk}/ctc-inputs',{'wbsId':str(line.wbs_id),'expectedVersion':0,'uncommitted':'0','contingency':'0','note':'stale'},format='json',**key()).status_code==409
    cash=c.get(url(p,'cash-flow')).data
    assert cash['totals']['actualOut']=='5000' and cash['totals']['projectedOut']=='4500'


def test_schedule_finish_variance_uses_calendar_days_and_incomplete_projection(seeded,client_for):
    from projects.tests.test_schedule import setup,add
    c,p,s=setup(client_for)
    s=add(c,s,key='A1',name='Ten day scope',duration=6)
    s=add(c,s,key='A2',name='Unfinished scope',duration=6)
    def act(actor,d,action):return actor.post(f"/api/v1/schedules/{d['id']}/transitions",{'expectedVersion':d['version'],'action':action},format='json')
    s=act(c,s,'submit').data;s=act(client_for('pm.sky'),s,'approve').data
    # Monday Jan5 + five working dates => Jan10; actual Jan12 = +2 calendar days.
    ProgressEvent.objects.create(project=p,activity_key='A1',actual_start=date(2026,1,5),actual_finish=date(2026,1,12),percent_complete=100,source='manual',source_key=str(uuid.uuid4()),actor=User.objects.get(username='pm.sky'))
    r=c.get(url(p,'schedule-vs-actual'));assert r.status_code==200,r.data
    a=next(x for x in r.data['rows'] if x['key']=='A1');unfinished=next(x for x in r.data['rows'] if x['key']=='A2')
    assert a['baselineFinish']=='2026-01-10' and a['actualFinish']=='2026-01-12' and a['varianceDays']==2
    assert unfinished['actualFinish'] is None and unfinished['varianceDays'] is None and unfinished['projectedVarianceDays'] is not None
    assert unfinished['varianceBasis']=='projected calendar days'


def test_mis_quantities_and_payables_reconcile_and_finance_is_masked(seeded,client_for):
    _,d=release(client_for);wo=WorkOrder.objects.get(pk=d['id']);p=wo.project;m=verified(client_for,d,'10')
    from contracts.models import Measurement
    bill=posted_bill(wo,Measurement.objects.get(pk=m['id']))
    WoLedgerEntry.objects.create(wo=wo,bill=bill,kind='retention_held',amount=500,on=business_date(),actor=wo.created_by)
    finance=client_for('contracts.sky').get(url(p,'mis'));assert finance.status_code==200,finance.data
    assert finance.data['totals']['financial']['accruedGross']=='10000' and finance.data['totals']['financial']['outstandingPayable']=='9500'
    assert finance.data['totals']['financial']['retentionHeld']=='500'
    assert finance.data['totals']['quantities']==[{'uom':'M','qty':'10'}]
    eng=client_for('eng.sky');r=eng.get(url(p,'mis'));assert r.status_code==200,r.data
    assert r.data['financeVisible'] is False and r.data['totals']['financial'] is None and all(x['financial'] is None for x in r.data['rows'])
    export=eng.get(url(p,'mis')+'/export');assert export.status_code==200
    assert '9500' not in export.content.decode() and '10000' not in export.content.decode()
    assert client_for('pm.met').get(url(p,'mis')).status_code==404
    assert eng.get(url(p,'cash-flow')).status_code in (403,404)


def test_partial_source_scope_and_snapshot_permission_revocation(seeded,client_for):
    p=Project.objects.get(code='SKY');c=client_for('contracts.sky')
    RoleGrant.objects.filter(role_id='CONTRACTS_MAKER',resource='material_bill',action='view').delete()
    r=c.get(url(p,'cost-to-complete'));assert r.status_code==200,r.data
    assert r.data['sourceScope']['partial'] and 'material_bill' in r.data['sourceScope']['missingResources']
    snapshot=c.post(url(p,'cost-to-complete')+'/snapshots',{'name':'Scoped financial exposure','assumptions':'Only sources currently permitted'},format='json',**key());assert snapshot.status_code==201,snapshot.data
    RoleGrant.objects.filter(role_id='CONTRACTS_MAKER',resource='contract_finance',action='view').delete()
    assert c.get('/api/v1/contracts-report-snapshots/'+snapshot.data['id']).status_code==403


def test_csv_formula_safety_filters_and_forecast_errors(seeded,client_for):
    p=Project.objects.get(code='SKY');c=client_for('contracts.sky');today=business_date()
    body={'direction':'in','category':'client_receipt','description':'=UNTRUSTED()','amount':'100','expectedDate':str(today),'note':'Manual forecast assumption'}
    r=c.post(f'/api/v1/projects/{p.pk}/cash-expectations',body,format='json',**key());assert r.status_code==201,r.data
    exported=c.get(url(p,'cash-flow')+'/export');assert exported.status_code==200
    assert "'=UNTRUSTED()" in exported.content.decode('utf-8-sig')
    assert c.get(url(p,'cash-flow')+f'?periodFrom={today}&periodTo={today-timedelta(days=1)}').status_code==422
    assert c.post(f'/api/v1/projects/{p.pk}/cash-expectations',{**body,'amount':'0'},format='json',**key()).status_code==422
    assert c.post(f'/api/v1/projects/{p.pk}/cash-expectations',{**body,'note':''},format='json',**key()).status_code==422
    assert client_for('pm.met').post(f'/api/v1/projects/{p.pk}/cash-expectations',body,format='json',**key()).status_code==404
