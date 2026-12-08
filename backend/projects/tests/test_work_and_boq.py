"""PL-02 and government BOQ/SOR acceptance: archive-safe project snapshots and frozen agreed rates."""
import uuid
from decimal import Decimal
from datetime import timedelta
import pytest
from django.db import DatabaseError,transaction
from core.models import Project,LegalEntity
from core.services import business_date
from masters.models import Uom
from projects.models import WorkItem,WbsWorkBinding,ScheduleOfRates,SorLine,BillOfQuantities,BoqLine
from projects.tests.test_tenders import won,agreement,attach as attach_contract,act as act_contract

pytestmark=pytest.mark.django_db


def category(client_for,code='BRIDGE'):
    return client_for('planner.sky').post('/api/v1/work-categories',{'entityId':str(Project.objects.get(code='SKY').entity_id),'code':code,'name':'Bridge structural works'},format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))


def work(client_for,code='WORK-01',parent=None,cat=None):
    cat=cat or category(client_for).data
    data={'entityId':cat['entityId'],'code':code,'description':'Concrete for bridge substructure','uomId':str(Uom.objects.get(code='MT').pk),'categoryId':cat['id']}
    if parent:data['parentId']=parent['id']
    return client_for('planner.sky').post('/api/v1/work-catalogue',data,format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))


def act(client_for,d,action,resource='work-catalogue',actor='planner.sky',note=''):
    c=client_for(actor);now=c.get(f"/api/v1/{resource}/{d['id']}").data
    return c.post(f"/api/v1/{resource}/{d['id']}/transitions",{'expectedVersion':now['version'],'action':action,'note':note},format='json')


def approved_work(client_for):
    r=work(client_for);assert r.status_code==201,r.data;w=r.data
    assert act(client_for,w,'submit').status_code==200
    r=act(client_for,w,'approve',actor='pm.sky');assert r.status_code==200,r.data
    return r.data


def copy(client_for,w,code='LIB-WBS-01',project='SKY'):
    c=client_for('planner.sky');w=c.get(f"/api/v1/work-catalogue/{w['id']}").data
    return c.post(f"/api/v1/work-catalogue/{w['id']}/copy-to-wbs",{'expectedVersion':w['version'],'projectId':str(Project.objects.get(code=project).pk),'code':code,'quantity':'10'},format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))


def approved_agreement(client_for):
    t=won(client_for);r=agreement(client_for('planner.sky'),t);assert r.status_code==201,r.data;a=r.data
    attach_contract(client_for('planner.sky'),a,True);act_contract(client_for('planner.sky'),a,'submit');r=act_contract(client_for('pm.sky'),a,'approve');assert r.status_code==200,r.data
    return r.data


def proof(client_for,d,owner):
    import io
    from PIL import Image
    from django.core.files.uploadedfile import SimpleUploadedFile
    c=client_for('planner.sky');buf=io.BytesIO();Image.new('RGB',(20,20),'white').save(buf,format='PNG')
    r=c.post('/api/v1/files/uploads',{'entityId':d['entityId'],'ownerType':owner,'ownerId':d['id'],'operationId':str(uuid.uuid4()),'file':SimpleUploadedFile('published-schedule.png',buf.getvalue(),content_type='image/png')},format='multipart')
    assert r.status_code==201,r.data;f=r.data
    assert c.post(f"/api/v1/files/{f['id']}/complete",{'expectedVersion':f['version'],'checksum':f['checksum']},format='json').status_code==200


def sor(client_for,w,rate='49000'):
    return client_for('planner.sky').post('/api/v1/rate-schedules',{'entityId':w['entityId'],'editionCode':'PWD-SOR-2026','publisher':'Demo PWD','region':'Rajasthan',
        'effectiveFrom':str(business_date()),'publicationRef':'Circular-01','lines':[{'workId':w['id'],'rate':rate,'rateBasis':'Published INR per MT, excluding tax'}]},format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))


def approve_sor(client_for,w):
    r=sor(client_for,w);assert r.status_code==201,r.data;s=r.data;proof(client_for,s,'projects.scheduleofrates')
    act(client_for,s,'submit','rate-schedules');r=act(client_for,s,'approve','rate-schedules','pm.sky');assert r.status_code==200,r.data;return r.data


def boq(client_for,w,a,s,**extra):
    data={'agreementId':a['id'],'expectedVersion':a['version'],'effectiveDate':str(business_date()),'valueBasis':'Agreed civil works before tax',
        'lines':[{'code':'1.01','description':'Client-agreed structural concrete item','workId':w['id'],'sorLineId':s['lines'][0]['id'],'qty':'10','rate':'49000','rateBasis':'Signed BOQ adopts the published SOR unit rate'}]}
    data.update(extra);return client_for('planner.sky').post('/api/v1/client-boqs',data,format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))


def test_archiving_master_preserves_existing_project_and_blocks_new_selection(seeded,client_for):
    w=approved_work(client_for);r=copy(client_for,w);assert r.status_code==201,r.data;binding=r.data
    archived=act(client_for,w,'archive',note='Replaced standard detail');assert archived.status_code==200,archived.data
    assert copy(client_for,w,'NEW-COPY').data['code']=='WORK_NOT_SELECTABLE'
    old=WbsWorkBinding.objects.get(pk=binding['id']);assert old.snapshot['code']=='WORK-01' and old.wbs.name=='Concrete for bridge substructure'
    assert old.snapshot['revision']==0
    detail=client_for('planner.sky').get(f"/api/v1/work-catalogue/{w['id']}").data
    assert detail['projectCopies'][0]['snapshot']==binding['snapshot']
    assert client_for('pm.met').get(f"/api/v1/work-catalogue/{w['id']}").data['projectCopies']==[]
    with pytest.raises(DatabaseError),transaction.atomic():WbsWorkBinding.objects.filter(pk=old.pk).update(snapshot={})


def test_catalogue_cycles_scope_and_project_copy_authority(seeded,client_for):
    cat=category(client_for).data;a=work(client_for,code='A',cat=cat).data;b=work(client_for,code='B',parent=a,cat=cat).data;c=client_for('planner.sky')
    r=c.patch(f"/api/v1/work-catalogue/{a['id']}",{'expectedVersion':a['version'],'parentId':b['id']},format='json');assert r.data['code']=='WORK_CYCLE'
    assert work(client_for,code=' a ',cat=cat).data['code']=='DUPLICATE_WORK_CODE'
    assert act(client_for,b,'submit').data['code']=='WORK_PARENT_NOT_APPROVED'
    act(client_for,a,'submit');assert act(client_for,a,'approve',actor='pm.sky').status_code==200
    assert copy(client_for,a,project='MET').status_code==403
    assert c.patch(f"/api/v1/work-catalogue/{b['id']}",{'expectedVersion':999,'description':'stale'},format='json').data['code']=='STALE_VERSION'
    assert client_for('vendor.western').get('/api/v1/work-catalogue').data['items']==[]
    foreign=LegalEntity.objects.exclude(pk=cat['entityId']).first()
    foreign_cat=__import__('projects.models',fromlist=['WorkCategory']).WorkCategory.objects.create(org=foreign.org,entity=foreign,code='FOREIGN',code_key='FOREIGN',name='Other company',status='active',created_by_id=WorkItem.objects.get(pk=a['id']).created_by_id,updated_by_id=WorkItem.objects.get(pk=a['id']).created_by_id)
    assert c.patch(f"/api/v1/work-catalogue/{b['id']}",{'expectedVersion':b['version'],'categoryId':str(foreign_cat.pk)},format='json').data['code']=='WORK_CATEGORY_INACTIVE'


def test_work_revision_does_not_rewrite_approved_definition_or_copy(seeded,client_for):
    w=approved_work(client_for);b=copy(client_for,w).data;c=client_for('planner.sky');source=c.get(f"/api/v1/work-catalogue/{w['id']}").data
    rev=c.post(f"/api/v1/work-catalogue/{w['id']}/revise",{'expectedVersion':source['version'],'reason':'Updated standard wording'},format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert rev.status_code==201,rev.data;d=rev.data
    r=c.patch(f"/api/v1/work-catalogue/{d['id']}",{'expectedVersion':d['version'],'description':'Revised structural concrete definition'},format='json');assert r.status_code==200,r.data
    act(client_for,r.data,'submit');assert act(client_for,r.data,'approve',actor='pm.sky').status_code==200
    original=WorkItem.objects.get(pk=w['id']);assert original.status=='superseded' and original.description==w['description']
    assert WbsWorkBinding.objects.get(pk=b['id']).snapshot['description']==w['description']
    with pytest.raises(DatabaseError),transaction.atomic():WorkItem.objects.filter(pk=w['id']).update(description='Tampered')


def test_sor_and_boq_rates_stay_frozen_across_rate_revision(seeded,client_for):
    w=approved_work(client_for);a=approved_agreement(client_for);s=approve_sor(client_for,w);r=boq(client_for,w,a,s);assert r.status_code==201,r.data;b=r.data
    assert b['total']=='490000';proof(client_for,b,'projects.billofquantities');act(client_for,b,'submit','client-boqs');r=act(client_for,b,'approve','client-boqs','pm.sky');assert r.status_code==200,r.data
    c=client_for('planner.sky');rev=c.post(f"/api/v1/rate-schedules/{s['id']}/revise",{'expectedVersion':s['version'],'reason':'Department corrigendum rate increase'},format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert rev.status_code==201,rev.data;v=rev.data
    update=c.patch(f"/api/v1/rate-schedules/{v['id']}",{'expectedVersion':v['version'],'lines':[{'workId':w['id'],'rate':'50000','rateBasis':'Corrigendum per MT, excluding tax'}]},format='json');assert update.status_code==200,update.data
    proof(client_for,update.data,'projects.scheduleofrates');act(client_for,update.data,'submit','rate-schedules');assert act(client_for,update.data,'approve','rate-schedules','pm.sky').status_code==200
    ln=BoqLine.objects.get(boq_id=b['id']);assert ln.rate==49000 and ln.snapshot['sor']['rate']=='49000' and BillOfQuantities.objects.get(pk=b['id']).total==490000
    with pytest.raises(DatabaseError),transaction.atomic():SorLine.objects.filter(pk=s['lines'][0]['id']).update(rate=1)
    with pytest.raises(DatabaseError),transaction.atomic():BoqLine.objects.filter(pk=ln.pk).delete()
    with pytest.raises(DatabaseError),transaction.atomic():BillOfQuantities.objects.filter(pk=b['id']).update(total=1)


def test_boq_variance_duplicate_invalid_units_and_archive_source(seeded,client_for):
    w=approved_work(client_for);a=approved_agreement(client_for);s=approve_sor(client_for,w)
    payload={'lines':[{'code':'1','description':'Client item','workId':w['id'],'sorLineId':s['lines'][0]['id'],'qty':'10','rate':'50000','rateBasis':'Negotiated rate above SOR'}]}
    assert boq(client_for,w,a,s,**payload).data['code']=='BOQ_CONTRACT_VARIANCE'
    r=boq(client_for,w,a,s,**payload,reconciliationNote='Signed negotiated package is higher than original base allocation');assert r.status_code==201,r.data;b=r.data
    proof(client_for,b,'projects.billofquantities');act(client_for,b,'submit','client-boqs')
    assert act(client_for,b,'approve','client-boqs','pm.sky').data['code']=='BOQ_CONTRACT_VARIANCE'
    assert act(client_for,b,'approve','client-boqs','pm.sky','Signed BOQ adjustment checked').status_code==200
    assert client_for('pm.met').get(f"/api/v1/client-boqs/{b['id']}").status_code==404
    assert act(client_for,w,'archive',note='Retired source work').status_code==200
    assert client_for('planner.sky').get(f"/api/v1/client-boqs/{b['id']}").data['total']=='500000'
    # The signed contract remains unchanged by an independently approved BOQ scope/value explanation.
    assert Decimal(client_for('planner.sky').get(f"/api/v1/client-agreements/{a['id']}").data['contractValue'])==490000


def test_catalogue_copy_idempotency_category_archive_and_scope_revocation(seeded,client_for):
    from iam.models import RoleGrant
    w=approved_work(client_for);c=client_for('planner.sky');key=str(uuid.uuid4())
    payload={'expectedVersion':w['version'],'projectId':str(Project.objects.get(code='SKY').pk),'code':'COPY-ONCE','quantity':'10'}
    path=f"/api/v1/work-catalogue/{w['id']}/copy-to-wbs"
    first=c.post(path,payload,format='json',HTTP_IDEMPOTENCY_KEY=key);replay=c.post(path,payload,format='json',HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code==201 and first.json()==replay.json() and WbsWorkBinding.objects.count()==1
    changed={**payload,'code':'CHANGED'};assert c.post(path,changed,format='json',HTTP_IDEMPOTENCY_KEY=key).status_code==409
    cat=client_for('planner.sky').get('/api/v1/work-categories').data['items'][0]
    renamed=c.patch(f"/api/v1/work-categories/{cat['id']}",{'expectedVersion':cat['version'],'name':'Renamed current category','reason':'Corrected title'},format='json');assert renamed.status_code==200,renamed.data
    frozen=WbsWorkBinding.objects.get().snapshot
    assert frozen['category']['name']=='Bridge structural works'
    archived=c.patch(f"/api/v1/work-categories/{cat['id']}",{'expectedVersion':renamed.data['version'],'action':'archive','reason':'No new work from this category'},format='json');assert archived.status_code==200,archived.data
    assert copy(client_for,w,'AFTER-ARCHIVE').data['code']=='WORK_NOT_SELECTABLE'
    current=c.get(f"/api/v1/work-catalogue/{w['id']}").data
    rev=client_for('contracts.sky').post(f"/api/v1/work-catalogue/{w['id']}/revise",{'expectedVersion':current['version'],'reason':'Different maker prepares the next review'},format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert rev.status_code==201,rev.data
    RoleGrant.objects.filter(role_id='PMO_PLANNER',resource='work_catalogue',action='view').update(scope='own')
    assert rev.data['id'] not in [h['id'] for h in c.get(f"/api/v1/work-catalogue/{w['id']}").data['history']]
    assert c.get(f"/api/v1/work-catalogue/{rev.data['id']}").status_code==404
    RoleGrant.objects.filter(role_id='PMO_PLANNER',resource='project_work_binding').delete()
    assert c.post(path,payload,format='json',HTTP_IDEMPOTENCY_KEY=key).status_code==404
    assert WbsWorkBinding.objects.count()==1


def test_boq_invalid_units_overflow_and_master_approval_sod(seeded,client_for):
    from iam.models import RoleAssignment,User
    w=approved_work(client_for);a=approved_agreement(client_for);s=approve_sor(client_for,w);c=client_for('planner.sky')
    huge=[{'code':'BIG','description':'Out of range','workId':w['id'],'qty':'999999999999999','rate':'99999999999999','rateBasis':'Invalid large test value'}]
    assert boq(client_for,w,a,s,lines=huge,reconciliationNote='Test range').data['code']=='AMOUNT_OVERFLOW'
    assert not BillOfQuantities.objects.exists()
    b=boq(client_for,w,a,s).data;proof(client_for,b,'projects.billofquantities');act(client_for,b,'submit','client-boqs')
    pm=RoleAssignment.objects.get(user__username='pm.sky',role_id='PROJECT_MANAGER');pm.pk=None;pm.user=User.objects.get(username='planner.sky');pm.save();pm.projects.set([Project.objects.get(code='SKY')])
    assert act(client_for,b,'approve','client-boqs','planner.sky').data['code']=='SELF_APPROVAL'
    pm=RoleAssignment.objects.get(user__username='pm.sky',role_id='PROJECT_MANAGER');pm.amount_ceiling=1;pm.save()
    assert act(client_for,b,'approve','client-boqs','pm.sky').status_code==403
    pm.amount_ceiling=Decimal('5000000');pm.save()
    returned=act(client_for,b,'return','client-boqs','pm.sky','Review the unit basis before approval');assert returned.status_code==200,returned.data
    wr=c.post(f"/api/v1/work-catalogue/{w['id']}/revise",{'expectedVersion':w['version'],'reason':'Changed work unit requires a new reviewed definition'},format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()));assert wr.status_code==201,wr.data
    newer=c.patch(f"/api/v1/work-catalogue/{wr.data['id']}",{'expectedVersion':wr.data['version'],'uomId':str(Uom.objects.get(code='KG').pk)},format='json');assert newer.status_code==200,newer.data
    act(client_for,newer.data,'submit');approved=act(client_for,newer.data,'approve',actor='pm.sky');assert approved.status_code==200,approved.data
    invalid=[{'code':'1.01','description':'Wrong rate unit','workId':approved.data['id'],'sorLineId':s['lines'][0]['id'],'qty':'10','rate':'49000','rateBasis':'Attempt to apply an MT rate to KG'}]
    bad=c.patch(f"/api/v1/client-boqs/{b['id']}",{'expectedVersion':returned.data['version'],'lines':invalid},format='json');assert bad.data['code']=='SOR_UOM_MISMATCH'


def test_boq_new_revision_retains_original_baseline(seeded,client_for):
    w=approved_work(client_for);a=approved_agreement(client_for);s=approve_sor(client_for,w);c=client_for('planner.sky')
    b=boq(client_for,w,a,s).data;proof(client_for,b,'projects.billofquantities');act(client_for,b,'submit','client-boqs');approved=act(client_for,b,'approve','client-boqs','pm.sky').data
    r=c.post(f"/api/v1/client-boqs/{b['id']}/revise",{'expectedVersion':approved['version'],'reason':'Signed scope increase'},format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()));assert r.status_code==201,r.data
    rev=r.data
    lines=[{'code':'1.01','description':'Client-agreed structural concrete item','workId':w['id'],'sorLineId':s['lines'][0]['id'],'qty':'12','rate':'49000','rateBasis':'Signed increased quantity'}]
    updated=c.patch(f"/api/v1/client-boqs/{rev['id']}",{'expectedVersion':rev['version'],'lines':lines,'effectiveDate':str(business_date()+timedelta(days=10)),'reconciliationNote':'Signed additional scope against contract'},format='json');assert updated.status_code==200,updated.data
    proof(client_for,updated.data,'projects.billofquantities');act(client_for,updated.data,'submit','client-boqs');posted=act(client_for,updated.data,'approve','client-boqs','pm.sky','Signed variation quantity and value checked');assert posted.status_code==200,posted.data
    old=BillOfQuantities.objects.get(pk=b['id']);assert old.status=='superseded' and old.total==490000 and old.lines.get().qty==10
    assert posted.data['total']=='588000'
