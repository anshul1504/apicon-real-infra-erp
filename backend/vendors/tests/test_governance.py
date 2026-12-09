"""VN-02/03/05/06: scoped lifecycle, immutable scoring, qualification revisions and award restrictions."""
from datetime import timedelta
from decimal import Decimal
import io,uuid
import pytest
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from core.models import Project,OutboxEvent
from core.services import business_date,DomainError
from iam.models import User,RoleGrant,RoleAssignment
from iam.authz import Authz
from vendors.models import Vendor,VendorComplianceDocument,VendorAssessment,VendorDocumentPolicy,VendorAssessmentTemplate
from vendors.eligibility import require_award_eligible,blockers
from vendors.governance import generate_alerts

pytestmark=pytest.mark.django_db

def key():return {'HTTP_IDEMPOTENCY_KEY':str(uuid.uuid4())}
def vendor():return Vendor.objects.get(legal_name='Western Crane & Launcher Hire')
def ctx():return Project.objects.get(code='SKY')
def create(c,path,body):
 r=c.post('/api/v1/'+path,body,format='json',**key());assert r.status_code==201,r.data;return r.data

def act(c,path,d,action,note=''):
 now=c.get(f'/api/v1/{path}/{d["id"]}');assert now.status_code==200,now.data
 return c.post(f'/api/v1/{path}/{d["id"]}/transitions',{'expectedVersion':now.data['version'],'action':action,'note':note},format='json')
def attach(c,d,owner):
 b=io.BytesIO();Image.new('RGB',(20,20),'white').save(b,format='PNG')
 r=c.post('/api/v1/files/uploads',{'entityId':d['entityId'],'ownerType':owner,'ownerId':d['id'],'docType':'other','operationId':str(uuid.uuid4()),'file':SimpleUploadedFile('authority.png',b.getvalue(),content_type='image/png')},format='multipart');assert r.status_code==201,r.data
 f=r.data;r=c.post(f'/api/v1/files/{f["id"]}/complete',{'expectedVersion':f['version'],'checksum':f['checksum']},format='json');assert r.status_code==200,r.data
 return f

def approve(client_for,path,d,owner=None,checker='proc.approver',maker='vendor.admin'):
 c=client_for(maker)
 if owner:attach(c,d,owner)
 r=act(c,path,d,'submit');assert r.status_code==200,r.data
 r=act(client_for(checker),path,d,'approve');assert r.status_code==200,r.data
 return r.data

def policy(client_for,types=['equipment']):
 d=create(client_for('vendor.admin'),'vendor-document-policies',{'entityId':str(ctx().entity_id),'title':'Insurance qualification','rules':[{'documentType':'insurance','vendorTypes':types,'expiryRequired':True}]})
 return approve(client_for,'vendor-document-policies',d)

def certificate(client_for,expires=None,prior=None):
 today=business_date();d={'vendorId':str(vendor().pk),'documentType':'insurance','reference':'INS/'+uuid.uuid4().hex[:8],'validFrom':str(today-timedelta(days=30)),'expiresOn':str(expires or today+timedelta(days=7))}
 if prior:d.update(supersedesId=prior['id'],revisionReason='Renewal confirmed by insurer')
 r=create(client_for('vendor.admin'),'vendor-documents',d)
 return approve(client_for,'vendor-documents',r,'vendors.vendorcompliancedocument')


def test_required_certificate_revision_freezes_evidence_and_blocks_expired_award(seeded,client_for):
 v=vendor();assert v.award_eligible
 from freezegun import freeze_time
 from django.utils import timezone
 from procurement.tests.test_award import _opened,_cmp,_offer,_award,_t
 from procurement.tests.test_rfq import _act
 _,rfq,_,_,_=_opened(client_for,'qualification-hold')
 buyer=client_for('buyer')
 with freeze_time(timezone.now()+timedelta(days=4)):
  assert _act(buyer,rfq['id'],'open').status_code==200
  offer=_offer(_cmp(buyer,rfq['id']).data,v)
  award=_award(buyer,rfq['id'],[{'quoteLineId':offer['quoteLineId'],'qty':'100'}]).data
  assert _t(buyer,award['id'],'submit').status_code==200
 policy(client_for);assert not v.award_eligible
 with pytest.raises(DomainError) as exc:require_award_eligible(v)
 assert exc.value.code=='VENDOR_DOCUMENT_INVALID' and 'Insurance' in str(exc.value)

 # A certificate policy introduced after submission still blocks actual award approval with its exact type.
 blocked=_t(client_for('proc.approver'),award['id'],'approve')
 assert blocked.status_code==409 and blocked.data['code']=='VENDOR_NOT_ELIGIBLE'
 assert 'Insurance' in str(blocked.data['fieldErrors'])

 old=certificate(client_for);v.refresh_from_db();assert v.award_eligible
 original=old['file'];new=certificate(client_for,expires=business_date()+timedelta(days=365),prior=old)
 assert new['revision']==1 and new['file']['id']!=original['id']
 old_db=VendorComplianceDocument.objects.get(pk=old['id']);assert old_db.status=='superseded' and old_db.file_snapshot==original
 assert client_for('vendor.admin').patch('/api/v1/vendor-documents/'+new['id'],{'expectedVersion':new['version'],'reference':'silent'},format='json').status_code==409
 approved=VendorComplianceDocument.objects.get(pk=new['id']);approved.expires_on=business_date()-timedelta(days=1);approved.save(update_fields=['expires_on'])
 assert not v.award_eligible
 assert generate_alerts()==1 and generate_alerts()==0
 assert OutboxEvent.objects.filter(topic='vendor_document.expiry_alert').count()==1


def test_document_scope_idempotency_self_approval_and_invalid_dates(seeded,client_for):
 c=client_for('vendor.admin');v=vendor();today=business_date();body={'vendorId':str(v.pk),'documentType':'insurance','reference':'INS/SCOPE','validFrom':str(today),'expiresOn':str(today+timedelta(days=10))};k=key()
 r=c.post('/api/v1/vendor-documents',body,format='json',**k);assert r.status_code==201,r.data;d=r.data
 assert c.post('/api/v1/vendor-documents',body,format='json',**k).data['id']==d['id']
 assert c.post('/api/v1/vendor-documents',{**body,'reference':'changed'},format='json',**k).status_code==409
 assert c.patch('/api/v1/vendor-documents/'+d['id'],{'expectedVersion':999,'reference':'stale'},format='json').status_code==409
 assert act(c,'vendor-documents',d,'submit').data['code']=='PROOF_REQUIRED'
 f=attach(c,d,'vendors.vendorcompliancedocument');assert act(c,'vendor-documents',d,'submit').status_code==200
 assert act(c,'vendor-documents',d,'approve').status_code==403
 assert client_for('vendor.western').get('/api/v1/vendor-documents/'+d['id']).status_code==404
 assert client_for('proc.approver').get(f'/api/v1/files/{f["id"]}/download').status_code==200
 assert c.post('/api/v1/vendor-documents',{**body,'documentType':'msme','expiresOn':str(today-timedelta(days=1))},format='json',**key()).status_code==422


def test_government_debarment_and_independent_revocation_preserve_prior_records(seeded,client_for):
 c=client_for('vendor.admin');v=vendor();d=create(c,'vendor-debarments',{'vendorId':str(v.pk),'authority':'NHAI','reference':'NHAI/DB/001','reason':'Authority notified restriction','startsOn':str(business_date())})
 assert v.award_eligible
 d=approve(client_for,'vendor-debarments',d,'vendors.vendordebarment');assert not v.award_eligible
 assert blockers(v)[0]['code']=='VENDOR_DEBARRED'
 assert client_for('buyer').get('/api/v1/vendors/'+str(v.pk)).status_code==200
 r=create(c,'vendor-debarment-revocations',{'debarmentId':d['id'],'reference':'NHAI/REV/001','reason':'Restriction formally rescinded'})
 r=approve(client_for,'vendor-debarment-revocations',r,'vendors.vendordebarmentrevocation');assert v.award_eligible
 d=client_for('buyer').get('/api/v1/vendor-debarments/'+d['id']).data;assert d['revokedAt'] and d['revocationRef']=='NHAI/REV/001'


def template(client_for,prior=None,weight='100'):
 body={'entityId':str(ctx().entity_id),'title':'Responsiveness scorecard','criteria':[{'key':'service','label':'Service response','basis':'manual','weight':weight}],'reassessAfterDays':60}
 if prior:body['supersedesId']=prior['id']
 d=create(client_for('vendor.admin'),'vendor-assessment-templates',body)
 return approve(client_for,'vendor-assessment-templates',d,checker='qa.lead')


def assessment(client_for,t):
 return create(client_for('buyer'),'vendor-assessments',{'projectId':str(ctx().pk),'vendorId':str(vendor().pk),'templateId':t['id'],'periodFrom':str(business_date()-timedelta(days=30)),'periodTo':str(business_date()),'scores':[{'key':'service','score':'82','comment':'Response log and site coordination checked'}],'comments':'Reassess in 60 days'})


def test_template_revisions_leave_approved_scores_and_denominators_intact(seeded,client_for):
 t=template(client_for);d=assessment(client_for,t);d=approve(client_for,'vendor-assessments',d,checker='qa.lead',maker='buyer')
 assert d['weightedScore']=='82' and str(d['reassessmentDue'])==str(business_date()+timedelta(days=60))
 frozen=d['template'];evidence=d['evidence'];new=template(client_for,t)
 old=client_for('buyer').get('/api/v1/vendor-assessments/'+d['id']).data
 assert old['template']==frozen and old['evidence']==evidence and old['weightedScore']=='82' and new['revision']==1
 assert client_for('buyer').patch('/api/v1/vendor-assessments/'+d['id'],{'expectedVersion':old['version'],'scores':[{'key':'service','score':'1','comment':'overwrite'}]},format='json').status_code==409
 assert client_for('pm.met').get('/api/v1/vendor-assessments/'+d['id']).status_code==404


def test_empty_kpi_samples_are_unavailable_and_manual_template_validation(seeded,client_for):
 from vendors.intelligence import kpis
 v=vendor();r=kpis(Authz(User.objects.get(username='mgmt')),v,ctx(),business_date()-timedelta(days=30),business_date())
 assert all(m['value'] is None and m['denominator']=='0' for m in r['metrics'].values())
 q=client_for('mgmt').get(f'/api/v1/vendor-intelligence/analysis?entity={ctx().entity_id}&vendor={v.pk}');assert q.status_code==200,q.data
 assert q.data['items'][0]['metrics']['onTimePct']['value'] is None
 bad=client_for('vendor.admin').post('/api/v1/vendor-assessment-templates',{'entityId':str(ctx().entity_id),'title':'Bad weight','criteria':[{'key':'a','label':'A','basis':'manual','weight':'90'}]},format='json',**key());assert bad.status_code==422,bad.data


def test_lifecycle_respects_project_and_finance_sources_and_sealed_bids(seeded,client_for):
 from procurement.tests.test_vendor_report import _trail
 lot,bill=_trail(client_for);v=lot.receipt_line.receipt.gate.po.vendor;p=ctx()
 # Give a project-bound reader report navigation, but no finance source grants.
 for res in ['vendor_history','vendor_analysis']:RoleGrant.objects.update_or_create(role_id='SITE_ENGINEER',resource=res,action='view',defaults={'scope':'project'})
 RoleGrant.objects.update_or_create(role_id='SITE_ENGINEER',resource='vendor',action='view',defaults={'scope':'entity'})
 eng=client_for('eng.sky');r=eng.get(f'/api/v1/vendor-intelligence?entity={p.entity_id}&vendor={v.pk}');assert r.status_code==200,r.data
 assert all(x['kind'] not in ['invoice','payment','contractor_invoice'] for x in r.data['items'])
 assert all(x['projectId']==str(p.pk) for x in r.data['items'])
 finance=client_for('finance.checker').get(f'/api/v1/vendor-intelligence?entity={p.entity_id}&vendor={v.pk}');assert finance.status_code==200,finance.data
 assert any(x['kind']=='invoice' for x in finance.data['items'])
 assert 'bankAccount' not in str(finance.data) and not any(x['kind']=='payment' for x in finance.data['items'])
 # A different project reader never receives SKY events even when vendor identity is entity-wide.
 RoleGrant.objects.update_or_create(role_id='PROJECT_MANAGER',resource='vendor_history',action='view',defaults={'scope':'project'})
 other=client_for('pm.met').get(f'/api/v1/vendor-intelligence?entity={p.entity_id}&vendor={v.pk}');assert other.status_code==200,other.data
 assert other.data['items']==[]


def test_delivery_kpis_reconcile_to_source_samples_with_common_event_basis(seeded,client_for):
 from procurement.tests.test_vendor_report import _trail
 from vendors.intelligence import kpis
 lot,bill=_trail(client_for);v=lot.receipt_line.receipt.gate.po.vendor
 d=kpis(Authz(User.objects.get(username='buyer')),v,ctx(),None,business_date())
 for name,section in [('leadTimeDays','receipts'),('onTimePct','schedules'),('fulfilmentPct','schedules'),('rejectionPct','quality'),('priceVariancePct','prices')]:
  assert int(Decimal(d['metrics'][name]['denominator']))==len(d['samples'][section])
 assert d['metrics']['leadTimeDays']['value'] is not None
 assert d['metrics']['rejectionPct']['value'] is not None
 assert d['metrics']['priceVariancePct']['value']=='0'


def test_sync_preserves_accounts_and_configured_routes_and_replay_rechecks_scope(seeded,client_for):
 from workflow.models import ApprovalTemplate
 c=client_for('vendor.admin');t=VendorAssessmentTemplate.objects.count();body={'entityId':str(ctx().entity_id),'title':'Draft policy','rules':[]};k=key()
 d=c.post('/api/v1/vendor-document-policies',body,format='json',**k);assert d.status_code==201,d.data
 RoleAssignment.objects.filter(user__username='vendor.admin').delete()
 assert c.post('/api/v1/vendor-document-policies',body,format='json',**k).status_code==404
 u=User.objects.get(username='superadmin');before=u.password;tpl=ApprovalTemplate.objects.get(doc_type='VDOC',version=1);tpl.name='Custom route title';tpl.save(update_fields=['name'])
 call_command('sync_vendor_access');u.refresh_from_db();tpl.refresh_from_db()
 assert u.password==before and tpl.name=='Custom route title' and VendorAssessmentTemplate.objects.count()==t
