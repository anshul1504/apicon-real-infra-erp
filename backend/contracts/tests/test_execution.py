"""WK-02/03 acceptance: reconciled deployment snapshots and immutable scope-checked measurements."""
from decimal import Decimal
from datetime import timedelta
import pytest
from core.models import Project
from core.services import business_date
from contracts.models import Measurement, LabourReport
from .test_work_orders import release, key, go, signed

pytestmark=pytest.mark.django_db


def attach(c,d,owner):
    import io,uuid
    from PIL import Image
    from django.core.files.uploadedfile import SimpleUploadedFile
    b=io.BytesIO();Image.new('RGB',(20,20),'white').save(b,format='PNG')
    r=c.post('/api/v1/files/uploads',{'entityId':d['entityId'],'ownerType':owner,'ownerId':d['id'],'docType':'photo','operationId':str(uuid.uuid4()),'file':SimpleUploadedFile('site.png',b.getvalue(),content_type='image/png')},format='multipart')
    assert r.status_code==201,r.data
    f=r.data;assert c.post(f"/api/v1/files/{f['id']}/complete",{'expectedVersion':f['version'],'checksum':f['checksum']},format='json').status_code==200


def worker(c,wo,card='CARD001'):
    r=c.post('/api/v1/contract-workers',{'projectId':wo['projectId'],'vendorId':wo['vendorId'],'name':'Demo fitter','trade':'fitter','card':card},format='json',**key())
    assert r.status_code==201,r.data
    return r.data


def test_individual_and_aggregate_reconcile_without_double_count(seeded,client_for):
    _,wo=release(client_for);c=client_for('labour.sky');pm=client_for('pm.sky');w=worker(c,wo)
    a=c.post('/api/v1/worker-attendance',{'workerId':w['id'],'date':str(business_date()),'shift':'day','hours':'8'},format='json',**key())
    assert a.status_code==201,a.data
    a=a.data
    assert c.post(f"/api/v1/worker-attendance/{a['id']}/approve",{'expectedVersion':1},format='json').status_code==403
    assert pm.post(f"/api/v1/worker-attendance/{a['id']}/approve",{'expectedVersion':1},format='json').status_code==200
    body={'woId':wo['id'],'date':str(business_date()),'shift':'day','workArea':'Pier P1',
          'lines':[{'trade':'fitter','basis':'aggregate','approvedCount':1,'claimedCount':1,'manHours':'8','exception':'Manual claim'}]}
    assert c.post('/api/v1/labour-reports',body,format='json',**key()).data['code']=='DOUBLE_COUNT'
    body['lines'][0]['basis']='roster';body['lines'][0]['approvedCount']=2
    assert c.post('/api/v1/labour-reports',body,format='json',**key()).data['code']=='ATTENDANCE_MISMATCH'
    body['lines'][0]['approvedCount']=1;body['lines'][0]['claimedCount']=2;body['lines'][0]['exception']=''
    assert c.post('/api/v1/labour-reports',body,format='json',**key()).status_code==422
    body['lines'][0]['exception']='One additional name was not present'
    r=c.post('/api/v1/labour-reports',body,format='json',**key());assert r.status_code==201,r.data
    d=r.data;assert go(c,d,'submit','/api/v1/labour-reports').status_code==200
    w2=worker(c,wo,'CARD002')
    assert c.post('/api/v1/worker-attendance',{'workerId':w2['id'],'date':str(business_date()),'shift':'day','hours':'8'},format='json',**key()).data['code']=='DEPLOYMENT_FROZEN'
    r=go(pm,d,'approve','/api/v1/labour-reports');assert r.status_code==200,r.data
    assert r.data['headcount']==1 and r.data['manHours']=='8' and r.data['snapshot']['attendanceIds']==[a['id']]
    from projects.tests.test_dpr import plan
    p,site=plan(client_for)
    pre=client_for('eng.sky').get(f'/api/v1/project-dprs/{p.pk}/prefill?site={site.pk}&date={business_date()}&shift=day')
    assert pre.status_code==200,pre.data
    assert pre.data['labourDeployments'][0]['id']==d['id']
    assert pre.data['labourDeployments'][0]['snapshot']['lines'][0]['approvedCount']==1
    assert c.patch('/api/v1/labour-reports/'+d['id'],{'expectedVersion':r.data['version'],'lines':body['lines']},format='json').status_code==409
    assert client_for('pm.met').get('/api/v1/labour-reports/'+d['id']).status_code==404


def test_manual_aggregate_requires_reason_and_independent_review(seeded,client_for):
    _,wo=release(client_for);c=client_for('eng.sky')
    body={'woId':wo['id'],'date':str(business_date()),'shift':'night','lines':[{'trade':'helper','basis':'aggregate','approvedCount':4,'claimedCount':4,'manHours':'32'}]}
    assert c.post('/api/v1/labour-reports',body,format='json',**key()).status_code==422
    body['lines'][0]['exception']='Contractor supervisor signed count; individual roster unavailable'
    k=key();r=c.post('/api/v1/labour-reports',body,format='json',**k);assert r.status_code==201,r.data
    assert c.post('/api/v1/labour-reports',body,format='json',**k).data['id']==r.data['id']
    assert c.post('/api/v1/labour-reports',body,format='json',**key()).data['code']=='DUPLICATE_DEPLOYMENT'
    assert go(c,r.data,'submit','/api/v1/labour-reports').status_code==200
    assert go(c,r.data,'approve','/api/v1/labour-reports').status_code==403


def measurement_body(wo,qty='10'):
    return {'woId':wo['id'],'lineId':wo['lines'][0]['id'],'measuredOn':str(business_date()),'location':'Pier P1','rows':[{'formula':'direct','description':'Jointly measured installed pile length','qty':qty}]}


def verified(client_for,wo,qty='10'):
    c=client_for('eng.sky');r=c.post('/api/v1/measurements',measurement_body(wo,qty),format='json',**key());assert r.status_code==201,r.data
    d=r.data;assert go(c,d,'submit','/api/v1/measurements').data['code']=='PROOF_REQUIRED'
    attach(c,d,'contracts.measurement');assert go(c,d,'submit','/api/v1/measurements').status_code==200
    assert go(c,d,'approve','/api/v1/measurements').status_code==403
    r=go(client_for('measurement.sky'),d,'approve','/api/v1/measurements');assert r.status_code==200,r.data
    return r.data


def test_measurement_formula_scope_freeze_and_adjustment(seeded,client_for):
    _,wo=release(client_for);c=client_for('eng.sky')
    b=measurement_body(wo);b['rows']=[{'formula':'volume','nos':'2','length':'5','breadth':'2','depth':'0.5'}]
    r=c.post('/api/v1/measurements',b,format='json',**key());assert r.status_code==201,r.data
    assert r.data['qty']=='10' and r.data['amount']=='10000'
    d=verified(client_for,wo,'90')
    assert c.post('/api/v1/measurements',measurement_body(wo,'11'),format='json',**key()).data['code']=='VARIATION_REQUIRED'
    assert c.patch('/api/v1/measurements/'+d['id'],{'expectedVersion':d['version'],'rows':b['rows']},format='json').data['code']=='USE_ADJUSTMENT'
    a=measurement_body(wo,'5');a.update(adjustsId=d['id'],adjustmentSign=-1,adjustmentReason='Joint remeasurement found excess')
    r=c.post('/api/v1/measurements',a,format='json',**key());assert r.status_code==201,r.data
    a=r.data;assert a['qty']=='-5' and a['rate']=='1000'
    attach(c,a,'contracts.measurement');assert go(c,a,'submit','/api/v1/measurements').status_code==200
    r=go(client_for('measurement.sky'),a,'approve','/api/v1/measurements');assert r.status_code==200,r.data
    assert r.data['priorCumulative']=='90' and r.data['cumulative']=='85'
    assert c.get('/api/v1/work-orders/'+wo['id']).data['lines'][0]['remaining']=='15'
    assert client_for('pm.met').get('/api/v1/measurements/'+d['id']).status_code==404


def test_measurement_revalidates_cumulative_at_checker_approval(seeded,client_for):
    _,wo=release(client_for);c=client_for('eng.sky');checker=client_for('measurement.sky');drafts=[]
    for _ in range(2):
        r=c.post('/api/v1/measurements',measurement_body(wo,'60'),format='json',**key());assert r.status_code==201,r.data
        d=r.data;attach(c,d,'contracts.measurement');assert go(c,d,'submit','/api/v1/measurements').status_code==200;drafts.append(d)
    assert go(checker,drafts[0],'approve','/api/v1/measurements').status_code==200
    assert go(checker,drafts[1],'approve','/api/v1/measurements').data['code']=='VARIATION_REQUIRED'
    assert Measurement.objects.filter(wo_id=wo['id'],status='approved').count()==1


def test_live_catalogue_sync_restores_access_without_resetting_users_or_routes(seeded,client_for):
    from django.core.management import call_command
    from iam.models import RoleGrant,User
    from workflow.models import ApprovalTemplate
    p=Project.objects.get(code='SKY');c=client_for('superadmin');u=User.objects.get(username='superadmin');password_hash=u.password
    tpl=ApprovalTemplate.objects.get(doc_type='DLR',version=1);tpl.name='Configured local labour route';tpl.save(update_fields=['name'])
    RoleGrant.objects.filter(resource='labour_report').delete()
    assert c.get(f'/api/v1/labour-reports/choices?project={p.pk}').status_code==404
    call_command('sync_contracts_access')
    assert c.get(f'/api/v1/labour-reports/choices?project={p.pk}').status_code==200
    u.refresh_from_db();tpl.refresh_from_db();assert u.password==password_hash and tpl.name=='Configured local labour route'


def test_billed_measurement_stays_immutable_and_allocation_is_unique(seeded,client_for):
    from django.db import IntegrityError,transaction
    from contracts.models import WorkOrder,ContractorBill,BillAllocation
    from assistant.tools import run
    from iam.models import User
    _,wo=release(client_for);d=verified(client_for,wo,'10');m=Measurement.objects.get(pk=d['id']);order=WorkOrder.objects.get(pk=wo['id'])
    bill=ContractorBill.objects.create(org=order.org,entity=order.entity,project=order.project,wo=order,vendor=order.vendor,ra_no=1,invoice_no='TEST/RA/001',invoice_key='TESTRA001',bill_date=business_date(),status='posted',created_by=order.created_by,updated_by=order.created_by)
    BillAllocation.objects.create(bill=bill,measurement=m,qty=m.qty,rate=m.rate,amount=m.amount)
    with pytest.raises(IntegrityError),transaction.atomic():
        BillAllocation.objects.create(bill=bill,measurement=m,qty=m.qty,rate=m.rate,amount=m.amount)
    c=client_for('eng.sky');out=c.get('/api/v1/measurements/'+d['id']);assert out.data['allocated']
    assert c.patch('/api/v1/measurements/'+d['id'],{'expectedVersion':d['version'],'rows':measurement_body(wo)['rows']},format='json').data['code']=='USE_ADJUSTMENT'
    visible=run(User.objects.get(username='eng.sky'),'search_contract_execution',{'kind':'measurement','projectCode':'SKY'})
    hidden=run(User.objects.get(username='pm.met'),'search_contract_execution',{'kind':'measurement','projectCode':'SKY'})
    assert len(visible)==1 and hidden==[]
    # A project-wide WO/MB remains visible under a selected site in the workspace summary.
    from core.models import Site
    site=Site.objects.filter(project=order.project).first()
    summary=c.get(f'/api/v1/workspace/overview?entity={order.entity_id}&project={order.project_id}&site={site.pk}')
    assert next(r for r in summary.data['registers'] if r['resource']=='measurement')['total']==1
