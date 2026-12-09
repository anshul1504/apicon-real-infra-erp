"""WK05 acceptance: published evidence keeps exact revisions and own contractor release is enforced everywhere."""
import pytest
from iam.models import User,RoleAssignment
from contracts.models import ContractDocument
from .test_work_orders import release,key,go
from .test_execution import attach

pytestmark=pytest.mark.django_db
BASE='/api/v1/contract-documents'


def portal(client_for,wo):
    from core.models import Project
    p=Project.objects.get(pk=wo['projectId'])
    u=User.objects.create_user(username='contractor.test',org=p.org,party_type='contractor',party_id=wo['vendorId'])
    a=RoleAssignment.objects.create(org=p.org,user=u,role_id='CONTRACTOR_EXTERNAL',entity=p.entity)
    a.projects.add(p)
    return client_for('contractor.test')


def act(c,d,action,**extra):
    current=c.get(BASE+'/'+d['id']).data
    return c.post(BASE+'/'+d['id']+'/transitions',{'expectedVersion':current['version'],'action':action,**extra},format='json')


def test_published_document_revisions_and_external_file_privacy(seeded,client_for):
    c,wo=release(client_for);external=portal(client_for,wo)
    d=c.post(BASE,{'woId':wo['id'],'stage':'contract','title':'Signed work instructions'},format='json',**key())
    assert d.status_code==201,d.data
    d=d.data;attach(c,d,'contracts.contractdocument')
    assert external.get(BASE+'/'+d['id']).status_code==404
    assert act(c,d,'publish').data['status']=='published'
    assert external.get(BASE+'/'+d['id']).status_code==404
    published=act(c,d,'release',releaseToContractor=True);assert published.status_code==200,published.data
    visible=external.get(BASE+'/'+d['id']);assert visible.status_code==200,visible.data
    fid=visible.data['publishedFiles'][0]['fileId'];checksum=visible.data['publishedFiles'][0]['checksum']
    assert external.get(f'/api/v1/files?ownerType=contracts.contractdocument&ownerId={d["id"]}').data['items'][0]['id']==fid
    assert external.get('/api/v1/files/'+fid+'/download').status_code==200
    exported=c.get(BASE+'/'+d['id']+'/export');assert exported.status_code==200
    assert checksum in exported.content.decode('utf-8-sig')
    assert external.get(BASE+'/export').status_code==403
    assert client_for('pm.met').get(BASE+'/'+d['id']+'/export').status_code==404
    assert external.get('/api/v1/work-orders/'+wo['id']).data['approvals']==[]
    assert act(c,d,'revise',note='New issued instruction revision').data['status']=='draft'
    assert external.get(BASE+'/'+d['id']).status_code==404
    assert external.get('/api/v1/files/'+fid+'/download').status_code==404
    old=c.get(BASE+'/'+d['id']).data
    assert old['history'][0]['files'][0]['checksum']==checksum
    attach(c,old,'contracts.contractdocument')
    files=c.get(f'/api/v1/files?ownerType=contracts.contractdocument&ownerId={d["id"]}').data['items']
    previous=next(f for f in files if f['id']==fid)
    assert c.delete('/api/v1/files/'+fid,{'expectedVersion':previous['version'],'reason':'Remove previous signoff'},format='json').data['code']=='EVIDENCE_LOCKED'
    assert act(c,d,'publish',releaseToContractor=True).status_code==200
    assert external.get(BASE+'/'+d['id']).data['history']==[]
    assert external.post(BASE,{'woId':wo['id'],'stage':'contract','title':'hack'},format='json',**key()).status_code in (403,404)
    assert external.get('/api/v1/wo-variations').status_code in (403,404,405)


def test_document_scope_versions_replay_and_other_contractor(seeded,client_for):
    c,wo=release(client_for);external=portal(client_for,wo);body={'woId':wo['id'],'stage':'drawing','title':'Contract drawing'};k=key()
    d=c.post(BASE,body,format='json',**k);assert d.status_code==201,d.data
    assert c.post(BASE,body,format='json',**k).data['id']==d.data['id']
    assert c.patch(BASE+'/'+d.data['id'],{'expectedVersion':999,'title':'bad'},format='json').status_code==409
    assert client_for('pm.met').get(BASE+'/'+d.data['id']).status_code==404
    attach(c,d.data,'contracts.contractdocument');act(c,d.data,'publish',releaseToContractor=True)
    u=User.objects.get(username='contractor.test');u.party_id=__import__('uuid').uuid4();u.save(update_fields=['party_id']);external.force_authenticate(u)
    assert external.get(BASE+'/'+d.data['id']).status_code==404
    assert external.get('/api/v1/work-orders/'+wo['id']).status_code==404
    assert external.get(BASE).data['items']==[]
