"""Govt tender foundation acceptance: independent authority, evidence-backed bid/result and frozen agreement."""
import io
import uuid
from datetime import timedelta
from decimal import Decimal
import pytest
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from core.models import Project,OutboxEvent
from core.services import business_date
from iam.models import User,RoleAssignment
from projects.models import Tender,ClientAgreement

pytestmark=pytest.mark.django_db


def create(c,**extra):
    d={'projectId':str(Project.objects.get(code='SKY').pk),'nitNo':'NIT/2026/001','authority':'NHAI Division I','title':'Bridge foundations and superstructure',
       'publicationDate':str(business_date()),'submissionDeadline':(timezone.now()+timedelta(days=2)).isoformat(),
       'estimatedValue':'500000','bidValue':'490000','completionDays':365}
    d.update(extra);return c.post('/api/v1/tenders',d,format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))


def act(c,obj,action,**extra):
    endpoint='client-agreements' if obj.get('agreementNo') else 'tenders'
    d=c.get(f"/api/v1/{endpoint}/{obj['id']}").data
    return c.post(f"/api/v1/{endpoint}/{obj['id']}/transitions",{'expectedVersion':d['version'],'action':action,**extra},format='json')


def attach(c,obj,agreement=False):
    b=io.BytesIO();Image.new('RGB',(20,20),'white').save(b,format='PNG')
    r=c.post('/api/v1/files/uploads',{'entityId':obj['entityId'],'ownerType':'projects.clientagreement' if agreement else 'projects.tender','ownerId':obj['id'],
        'docType':'contract','operationId':str(uuid.uuid4()),'file':SimpleUploadedFile('support.png',b.getvalue(),content_type='image/png')},format='multipart')
    assert r.status_code==201,r.data;f=r.data
    d=c.post(f"/api/v1/files/{f['id']}/complete",{'expectedVersion':f['version'],'checksum':f['checksum']},format='json')
    assert d.status_code==200,d.data
    return d.data


def won(client_for):
    c=client_for('planner.sky');r=create(c);assert r.status_code==201,r.data;d=r.data;f=attach(c,d)
    assert act(c,d,'submit').status_code==200
    approved=act(client_for('pm.sky'),d,'approve');assert approved.status_code==200,approved.data
    r=act(c,d,'record_bid',bidReference='PORTAL-ACK-01',bidSubmittedAt=timezone.now().isoformat(),proofFileId=f['id']);assert r.status_code==200,r.data
    result=act(c,d,'won',resultDate=str(business_date()),proofFileId=f['id'],note='Client award result verified');assert result.status_code==200,result.data
    return result.data


def agreement(c,t,**extra):
    date=business_date();d={'expectedVersion':t['version'],'loaNo':'LOA-001','loaDate':str(date),'agreementNo':'AG/001',
        'agreementDate':str(date),'contractValue':'490000','commencementDate':str(date),'completionDate':str(date+timedelta(days=365))}
    d.update(extra);return c.post(f"/api/v1/tenders/{t['id']}/agreement",d,format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))


def test_tender_to_signed_agreement_is_independent_and_frozen(seeded,client_for):
    c=client_for('planner.sky');t=won(client_for);r=agreement(c,t);assert r.status_code==201,r.data;a=r.data
    assert act(c,a,'submit').data['code']=='PROOF_REQUIRED';f=attach(c,a,True)
    assert act(c,a,'submit').data['status']=='in_review'
    assert act(c,a,'approve').status_code==403
    r=act(client_for('pm.sky'),a,'approve');assert r.status_code==200,r.data;assert r.data['status']=='approved'
    assert ClientAgreement.objects.get().contract_value==Decimal('490000')
    patch=c.patch(f"/api/v1/client-agreements/{a['id']}",{'expectedVersion':r.data['version'],'contractValue':'1'},format='json')
    assert patch.status_code==409 and patch.data['code']=='NOT_EDITABLE'
    assert ClientAgreement.objects.get().contract_value==490000
    assert OutboxEvent.objects.filter(topic='client_agreement.approve').count()==1
    assert act(client_for('pm.sky'),a,'approve').status_code==409
    # Evidence remains accessible but cannot be withdrawn after approval.
    assert c.get(f"/api/v1/files/{f['id']}/download").status_code==200
    assert not r.data['permissions']['attachments']


def test_duplicate_nit_scope_stale_and_closed_project(seeded,client_for):
    c=client_for('planner.sky');d=create(c).data
    assert create(c,nitNo=' nit - 2026 /001 ',authority='NHAI Division-I').data['code']=='DUPLICATE_NIT'
    assert client_for('eng.met').get(f"/api/v1/tenders/{d['id']}").status_code==404
    assert client_for('vendor.western').get('/api/v1/tenders').data['items']==[]
    assert c.patch(f"/api/v1/tenders/{d['id']}",{'expectedVersion':999,'title':'stale'},format='json').data['code']=='STALE_VERSION'
    assert create(client_for('eng.met'),nitNo='NIT-OTHER').status_code==403
    Project.objects.filter(code='SKY').update(status='closed')
    assert create(c,nitNo='NIT-CLOSED').data['code']=='PROJECT_CLOSED'


def test_no_unauthorised_bid_or_false_submission_result_and_evidence_lock(seeded,client_for):
    c=client_for('planner.sky');d=create(c).data
    assert act(c,d,'record_bid',bidReference='X',bidSubmittedAt=timezone.now().isoformat()).status_code==409
    assert act(c,d,'submit').data['code']=='PROOF_REQUIRED'
    f=attach(c,d);act(c,d,'submit');act(client_for('pm.sky'),d,'approve')
    assert act(c,d,'record_bid',bidReference='X',bidSubmittedAt=(timezone.now()+timedelta(minutes=1)).isoformat(),proofFileId=f['id']).data['code']=='INVALID_BID_SUBMISSION'
    assert act(c,d,'record_bid',bidReference='X',bidSubmittedAt=timezone.now().isoformat()).data['code']=='PROOF_REQUIRED'
    f=attach(c,d)  # A post-authority acknowledgement is retained separately from approval-time evidence.
    r=act(c,d,'record_bid',bidReference='X',bidSubmittedAt=timezone.now().isoformat(),proofFileId=f['id']);assert r.status_code==200,r.data
    from files.models import FileObject
    assert not FileObject.objects.get(pk=f['id']).approval_links.exists()
    retained=c.get(f"/api/v1/files?ownerType=projects.tender&ownerId={d['id']}").data['items']
    assert next(x for x in retained if x['id']==f['id'])['retainedFor']=='tender_bid_result'
    assert c.delete(f"/api/v1/files/{f['id']}",{'expectedVersion':f['version'],'reason':'Must stay retained'},format='json').data['code']=='EVIDENCE_LOCKED'
    assert act(c,d,'won',resultDate=str(business_date()),proofFileId=f['id']).data['code']=='INVALID_RESULT'
    r=act(c,d,'lost',resultDate=str(business_date()),proofFileId=f['id'],note='Client result verified');assert r.data['status']=='lost'
    assert agreement(c,r.data).data['code']=='TENDER_NOT_WON'
    assert Tender.objects.get().evidence_snapshot['bid']['checksum']==f['checksum']


def test_approval_sod_ceiling_and_deadline(seeded,client_for):
    c=client_for('planner.sky');d=create(c).data;attach(c,d);act(c,d,'submit')
    pm=RoleAssignment.objects.get(user__username='pm.sky',role_id='PROJECT_MANAGER')
    original=pm.amount_ceiling;pm.amount_ceiling=100;pm.save()
    assert act(client_for('pm.sky'),d,'approve').status_code==403
    pm.amount_ceiling=original;pm.save()
    pm.pk=None;pm.user=User.objects.get(username='planner.sky');pm.save();pm.projects.set([Project.objects.get(code='SKY')])
    assert act(c,d,'approve').data['code']=='SELF_APPROVAL'
    Tender.objects.filter(pk=d['id']).update(submission_deadline=timezone.now()-timedelta(seconds=1))
    assert act(client_for('pm.sky'),d,'approve').data['code']=='BID_DEADLINE_PASSED'
    assert act(client_for('pm.sky'),d,'return',note='Deadline must be extended by authority').status_code==200


def test_agreement_value_variance_dates_duplicate_case_and_idempotency(seeded,client_for):
    c=client_for('planner.sky');t=won(client_for)
    assert agreement(c,t,contractValue='500000').data['code']=='CONTRACT_VALUE_VARIANCE'
    assert agreement(c,t,completionDate=str(business_date()-timedelta(days=1))).data['code']=='INVALID_DATES'
    a=agreement(c,t,contractValue='500000',variationReason='Negotiated scope addition confirmed by client').data
    attach(c,a,True);act(c,a,'submit')
    assert act(client_for('pm.sky'),a,'approve').data['code']=='CONTRACT_VALUE_VARIANCE'
    assert act(client_for('pm.sky'),a,'approve',note='Negotiated value checked against signed agreement').data['status']=='approved'
    t=c.get(f"/api/v1/tenders/{t['id']}").data
    assert agreement(c,t).data['code']=='AGREEMENT_EXISTS'
    payload={'projectId':t['projectId'],'nitNo':'NIT/IDEMPOTENT','authority':'NHAI','title':'Another tender','publicationDate':str(business_date()),
        'submissionDeadline':(timezone.now()+timedelta(days=1)).isoformat(),'estimatedValue':'1','bidValue':'1','completionDays':1}
    key=str(uuid.uuid4());first=c.post('/api/v1/tenders',payload,format='json',HTTP_IDEMPOTENCY_KEY=key)
    replay=c.post('/api/v1/tenders',payload,format='json',HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code==201 and first.json()==replay.json()
    payload['title']='Changed payload';assert c.post('/api/v1/tenders',payload,format='json',HTTP_IDEMPOTENCY_KEY=key).status_code==409
    payload['title']='Another tender'
    RoleAssignment.objects.filter(user__username='planner.sky',role_id='PMO_PLANNER').delete()
    assert c.post('/api/v1/tenders',payload,format='json',HTTP_IDEMPOTENCY_KEY=key).status_code==404
