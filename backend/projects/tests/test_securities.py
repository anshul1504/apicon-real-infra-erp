"""EMD / BG / security deposit acceptance: independent confirmations, capped immutable exposure and idempotent alerts."""
import uuid
from datetime import timedelta
from decimal import Decimal
import pytest
from django.db import transaction,DatabaseError
from core.services import business_date
from core.models import OutboxEvent
from iam.models import User,RoleAssignment
from projects.models import ContractSecurity,SecurityAction,SecurityEvent,SecurityAlert
from projects.securities import held,generate_alerts
from projects.tests.test_tenders import create as tender_create,won,agreement,attach as tender_attach,act as tender_act

pytestmark=pytest.mark.django_db


def create(client_for,tender=None,**extra):
    t=tender or tender_create(client_for('planner.sky')).data
    today=business_date()
    body={'tenderId':t['id'],'kind':'emd','form':'bank_guarantee','instrumentNo':'BG/001','bank':'Demo Bank Corporate Branch','issueDate':str(today),
        'amount':'100000','expiryDate':str(today+timedelta(days=5)),'claimDeadline':str(today+timedelta(days=35)),'custodian':'Corporate treasury safe'}
    body.update(extra)
    return client_for('accounts').post('/api/v1/contract-securities',body,format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))


def attach(c,d,change=False):
    import io
    from PIL import Image
    from django.core.files.uploadedfile import SimpleUploadedFile
    b=io.BytesIO();Image.new('RGB',(20,20),'white').save(b,format='PNG')
    r=c.post('/api/v1/files/uploads',{'entityId':d['entityId'],'ownerType':'projects.securityaction' if change else 'projects.contractsecurity','ownerId':d['id'],
        'docType':'contract','operationId':str(uuid.uuid4()),'file':SimpleUploadedFile('bank-confirmation.png',b.getvalue(),content_type='image/png')},format='multipart')
    assert r.status_code==201,r.data;f=r.data
    r=c.post(f"/api/v1/files/{f['id']}/complete",{'expectedVersion':f['version'],'checksum':f['checksum']},format='json');assert r.status_code==200,r.data


def act(c,d,action,change=False,note=''):
    base='security-actions' if change else 'contract-securities';now=c.get(f"/api/v1/{base}/{d['id']}").data
    return c.post(f"/api/v1/{base}/{d['id']}/transitions",{'expectedVersion':now['version'],'action':action,'note':note},format='json')


def active(client_for,**extra):
    r=create(client_for,**extra);assert r.status_code==201,r.data;d=r.data;maker=client_for('accounts')
    assert d['heldAmount']=='0'  # Draft does not fabricate confirmed exposure.
    attach(maker,d);assert act(maker,d,'submit').status_code==200
    r=act(client_for('finance.checker'),d,'approve');assert r.status_code==200,r.data
    return r.data


def change(client_for,d,kind='release',**extra):
    c=client_for('accounts');d=c.get(f"/api/v1/contract-securities/{d['id']}").data
    body={'expectedVersion':d['version'],'kind':kind,'reference':str(uuid.uuid4()),'actionDate':str(business_date()),'amount':'25000' if kind!='renew' else '0','reason':'Bank / beneficiary confirmation reviewed'}
    body.update(extra)
    return c.post(f"/api/v1/contract-securities/{d['id']}/changes",body,format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))


def post_change(client_for,r):
    assert r.status_code==201,r.data;d=r.data;attach(client_for('accounts'),d,True)
    assert act(client_for('accounts'),d,'submit',True).status_code==200
    r=act(client_for('finance.checker'),d,'approve',True,'Original bank / beneficiary confirmation checked');assert r.status_code==200,r.data
    return r.data


def test_partial_release_invocation_and_immutable_exposure_reconcile(seeded,client_for):
    d=active(client_for);obj=ContractSecurity.objects.get(pk=d['id'])
    assert held(obj)==100000 and sum(SecurityEvent.objects.values_list('delta',flat=True))==100000
    r=change(client_for,d);post_change(client_for,r);obj.refresh_from_db()
    assert (held(obj),obj.released_amount,obj.invoked_amount)==(75000,25000,0)
    assert change(client_for,d,'invoke',amount='75001').data['code']=='EXCESS_SECURITY_MOVEMENT'
    post_change(client_for,change(client_for,d,'invoke',amount='75000'));obj.refresh_from_db()
    assert held(obj)==0 and obj.status=='closed'
    assert sum(SecurityEvent.objects.values_list('delta',flat=True))==0
    assert change(client_for,d).data['code']=='SECURITY_NOT_ACTIVE'
    assert len(SecurityEvent.objects.all())==3
    with pytest.raises(DatabaseError),transaction.atomic():SecurityEvent.objects.all().update(delta=Decimal('999'))
    with pytest.raises(DatabaseError),transaction.atomic():SecurityEvent.objects.all().delete()
    assert not OutboxEvent.objects.filter(topic='procurement.ap_obligation').exists()


def test_renewal_retains_original_terms_and_alerts_are_idempotent(seeded,client_for):
    d=active(client_for);obj=ContractSecurity.objects.get(pk=d['id']);old=obj.expiry_date
    assert generate_alerts()==2;assert generate_alerts()==0
    assert SecurityAlert.objects.count()==2
    r=change(client_for,d,'renew',expiryDate=str(old+timedelta(days=60)),claimDeadline=str(old+timedelta(days=90)))
    post_change(client_for,r);obj.refresh_from_db()
    assert obj.expiry_date==old+timedelta(days=60) and held(obj)==100000
    ev=SecurityEvent.objects.get(kind='renew')
    assert ev.snapshot['before']['expiryDate']==str(old) and ev.snapshot['after']['expiryDate']==str(obj.expiry_date)
    assert SecurityEvent.objects.get(kind='activate').snapshot['after']['expiryDate']==str(old)
    assert generate_alerts()==1 and generate_alerts()==0
    today=business_date();assert generate_alerts(as_of=old+timedelta(days=61))>=1
    assert generate_alerts(as_of=old+timedelta(days=61))==0
    alert=SecurityAlert.objects.first()
    with pytest.raises(DatabaseError),transaction.atomic():SecurityAlert.objects.filter(pk=alert.pk).delete()
    r=client_for('auditor').get('/api/v1/contract-securities/alerts');assert r.status_code==200,r.data
    assert client_for('pm.met').get('/api/v1/contract-securities/alerts').data['items']==[]
    assert OutboxEvent.objects.filter(topic='contract_security.expiry_alert').count()==SecurityAlert.objects.count()


def test_renewal_invalid_dates_pending_request_and_stale_guard(seeded,client_for):
    d=active(client_for);obj=ContractSecurity.objects.get(pk=d['id'])
    assert change(client_for,d,'renew',expiryDate=str(obj.expiry_date)).data['code']=='INVALID_RENEWAL'
    assert change(client_for,d,'renew',expiryDate=str(obj.expiry_date+timedelta(days=100))).data['code']=='INVALID_DATES' # claim cover would be shortened
    r=change(client_for,d);assert r.status_code==201,r.data
    assert change(client_for,d).data['code']=='OPEN_SECURITY_ACTION'
    c=client_for('accounts');assert c.patch(f"/api/v1/security-actions/{r.data['id']}",{'expectedVersion':999,'reason':'stale'},format='json').data['code']=='STALE_VERSION'
    assert act(c,r.data,'submit',True).data['code']=='PROOF_REQUIRED'
    assert act(c,r.data,'cancel',True,'Not yet confirmed').status_code==200
    assert held(obj)==100000
    p=c.patch(f"/api/v1/contract-securities/{d['id']}",{'expectedVersion':c.get(f"/api/v1/contract-securities/{d['id']}").data['version'],'amount':'1'},format='json')
    assert p.data['code']=='NOT_EDITABLE'


def test_security_scope_duplicate_reference_and_finance_sod(seeded,client_for):
    r=create(client_for);assert r.status_code==201,r.data;d=r.data
    t={'id':str(ContractSecurity.objects.get(pk=d['id']).tender_id)}
    assert create(client_for,t,bank='demo-bank corporate branch',instrumentNo='bg - 001').data['code']=='DUPLICATE_SECURITY'
    assert client_for('pm.met').get(f"/api/v1/contract-securities/{d['id']}").status_code==404
    assert client_for('vendor.western').get('/api/v1/contract-securities').data['items']==[]
    assert act(client_for('accounts'),d,'submit').data['code']=='PROOF_REQUIRED'
    attach(client_for('accounts'),d);act(client_for('accounts'),d,'submit')
    a=RoleAssignment.objects.get(user__username='finance.checker',role_id='FINANCE_CHECKER');a.pk=None;a.user=User.objects.get(username='accounts');a.save()
    assert act(client_for('accounts'),d,'approve').data['code']=='SELF_APPROVAL'
    finance=RoleAssignment.objects.get(user__username='finance.checker',role_id='FINANCE_CHECKER');finance.amount_ceiling=500;finance.save()
    assert act(client_for('finance.checker'),d,'approve').status_code==403


def test_performance_security_requires_approved_agreement_and_correct_form(seeded,client_for):
    t=won(client_for);a=agreement(client_for('planner.sky'),t).data
    assert create(client_for,t,kind='performance_bg',agreementId=a['id']).data['code']=='APPROVED_AGREEMENT_REQUIRED'
    assert create(client_for,t,claimDeadline=None).data['code']=='CLAIM_DEADLINE_REQUIRED'
    tender_attach(client_for('planner.sky'),a,True);tender_act(client_for('planner.sky'),a,'submit');tender_act(client_for('pm.sky'),a,'approve')
    assert create(client_for,t,kind='performance_bg',agreementId=a['id'],form='cash').data['code']=='INVALID_SECURITY_FORM'
    r=create(client_for,t,kind='performance_bg',agreementId=a['id']);assert r.status_code==201,r.data
    # Cash security deposits carry a contractual expected-return date rather than a fabricated BG expiry.
    cash=create(client_for,t,kind='security_deposit',agreementId=a['id'],instrumentNo='CASH-REMIT-01',form='cash',expiryDate=None,claimDeadline=None,returnDueDate=str(business_date()+timedelta(days=400)))
    assert cash.status_code==201,cash.data
    assert cash.data['expiryDate'] is None and cash.data['returnDueDate']


@pytest.mark.django_db(transaction=True)
def test_parallel_security_changes_cannot_overbook_exposure(seeded,client_for):
    from concurrent.futures import ThreadPoolExecutor
    from django.db import close_old_connections
    from rest_framework.test import APIClient
    d=active(client_for);user=User.objects.get(username='accounts')
    def attempt(i):
        close_old_connections()
        try:
            c=APIClient();c.force_authenticate(user)
            r=c.post(f"/api/v1/contract-securities/{d['id']}/changes",{'expectedVersion':d['version'],'kind':'release','reference':f'REL-{i}',
                'actionDate':str(business_date()),'amount':'80000','reason':'Beneficiary confirms part release'},format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
            return r.status_code
        finally:close_old_connections()
    with ThreadPoolExecutor(max_workers=2) as p:results=list(p.map(attempt,range(2)))
    assert sorted(results)==[201,409],results
    assert SecurityAction.objects.filter(status='draft').count()==1
    assert held(ContractSecurity.objects.get(pk=d['id']))==100000
