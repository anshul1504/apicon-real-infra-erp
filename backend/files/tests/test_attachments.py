import uuid
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from core.models import Project
from procurement.models import MaterialRequest
from iam.models import User
from files.models import FileObject

pytestmark=pytest.mark.django_db

@pytest.fixture(autouse=True)
def media(settings,tmp_path):
    from django.core.signals import request_finished
    from django.db import close_old_connections
    request_finished.disconnect(close_old_connections)
    settings.MEDIA_ROOT=tmp_path
    settings.STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage'}}
    yield
    request_finished.connect(close_old_connections)

def doc(project,username):
    p=Project.objects.get(code=project);u=User.objects.get(username=username)
    return MaterialRequest.objects.create(org=p.org,entity=p.entity,project=p,created_by=u,updated_by=u,need_by=timezone.localdate(),effective_date=timezone.localdate())

def payload(d,operation):return {'file':SimpleUploadedFile('evidence.pdf',b'%PDF-1.4\n%%EOF','application/pdf'),'entityId':str(d.entity_id),'ownerType':'procurement.materialrequest','ownerId':str(d.pk),'operationId':str(operation)}

def test_evidence_upload_complete_list_scope_and_remove(client_for):
    c=client_for('eng.sky');d=doc('SKY','eng.sky');operation=uuid.uuid4()
    uploaded=c.post('/api/v1/files/uploads',payload(d,operation),format='multipart')
    assert uploaded.status_code==201,uploaded.data
    f=uploaded.data
    assert c.post('/api/v1/files/uploads',payload(d,operation),format='multipart').data['id']==f['id']
    assert c.get(f"/api/v1/files/{f['id']}/download").status_code==404
    complete=f"/api/v1/files/{f['id']}/complete"
    assert c.post(complete,{'checksum':'bad','expectedVersion':1},format='json').status_code==422
    done=c.post(complete,{'checksum':f['checksum'],'expectedVersion':1},format='json')
    assert done.status_code==200 and done.data['version']==2
    assert c.post(complete,{'checksum':f['checksum'],'expectedVersion':1},format='json').status_code==200
    listed=c.get(f'/api/v1/files?ownerType=procurement.materialrequest&ownerId={d.pk}')
    assert len(listed.data['items'])==1
    response=c.get(f"/api/v1/files/{f['id']}/download")
    assert response.status_code==200 and response['Cache-Control']=='private, no-store'
    assert b''.join(response.streaming_content).startswith(b'%PDF-')
    assert client_for('eng.met').get(f"/api/v1/files/{f['id']}/download").status_code==404
    assert c.delete(f"/api/v1/files/{f['id']}",{'expectedVersion':1,'reason':'Wrong file'},format='json').status_code==409
    assert c.delete(f"/api/v1/files/{f['id']}",{'expectedVersion':2,'reason':'Wrong file'},format='json').status_code==200
    assert c.get(f"/api/v1/files/{f['id']}/download").status_code==404
    assert FileObject.objects.get(pk=f['id']).is_removed


def test_attachment_cannot_be_linked_to_foreign_or_approved_record(client_for):
    c=client_for('eng.sky');d=doc('MET','eng.met')
    assert c.post('/api/v1/files/uploads',payload(d,uuid.uuid4()),format='multipart').status_code==404
    own=doc('SKY','eng.sky');own.status='approved';own.save()
    assert c.post('/api/v1/files/uploads',payload(own,uuid.uuid4()),format='multipart').status_code==404
    p=payload(d,uuid.uuid4());p['ownerType']='iam.user'
    assert c.post('/api/v1/files/uploads',p,format='multipart').status_code==422
