import uuid
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from core.models import Organisation
from files.models import OrganisationDocument

pytestmark = pytest.mark.django_db
BASE = '/api/v1/settings/organisation/documents'

@pytest.fixture(autouse=True)
def private_media(settings, tmp_path):
    from django.core.signals import request_finished
    from django.db import close_old_connections
    request_finished.disconnect(close_old_connections)
    settings.MEDIA_ROOT = tmp_path
    settings.STORAGES = {'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'}}
    yield
    request_finished.connect(close_old_connections)

def payload(operation=None, **extra):
    return {'title': 'Company registration', 'category': 'registration',
            'operationId': str(operation or uuid.uuid4()),
            'file': SimpleUploadedFile('registration.pdf', b'%PDF-1.4\nexample\n%%EOF', 'application/pdf'), **extra}

def test_upload_replay_download_and_scope(client_for):
    c = client_for('superadmin')
    operation = uuid.uuid4()
    r = c.post(BASE, payload(operation), format='multipart')
    assert r.status_code == 201, r.data
    doc = r.data
    replay = c.post(BASE, payload(operation), format='multipart')
    assert replay.status_code == 201 and replay.data['id'] == doc['id']
    assert c.post(BASE, payload(operation, title='Different'), format='multipart').status_code == 409
    listed = c.get(BASE)
    assert len(listed.data['items']) == 1
    response = c.get(f"{BASE}/{doc['id']}/download")
    assert response.status_code == 200 and response['Cache-Control'] == 'private, no-store'
    assert b''.join(response.streaming_content).startswith(b'%PDF-')
    assert client_for('eng.sky').get(BASE).status_code == 403
    foreign = Organisation.objects.create(code='OTHER', name='Other company')
    OrganisationDocument.objects.filter(pk=doc['id']).update(org=foreign)
    assert c.get(f"{BASE}/{doc['id']}/download").status_code == 404

def test_revision_metadata_removal_and_stale_protection(client_for):
    c = client_for('superadmin')
    first = c.post(BASE, payload(), format='multipart').data
    url = f"{BASE}/{first['id']}"
    assert c.post(url+'/revisions', payload(), format='multipart').status_code == 422
    second = c.post(url+'/revisions', payload(expectedVersion=1), format='multipart')
    assert second.status_code == 201, second.data
    assert second.data['revision'] == 2 and second.data['supersedes'] == first['id']
    assert not c.get(url).data['is_current']
    assert c.patch(url, {'title':'Old', 'expectedVersion':2}, format='json').status_code == 409
    current = f"{BASE}/{second.data['id']}"
    edited = c.patch(current, {'title':'Latest certificate', 'category':'certificate', 'expectedVersion':1}, format='json')
    assert edited.status_code == 200 and edited.data['version'] == 2
    assert c.delete(current, {'reason':'Outdated', 'expectedVersion':1}, format='json').status_code == 409
    assert c.delete(current, {'expectedVersion':2}, format='json').status_code == 422
    assert c.delete(current, {'reason':'Outdated', 'expectedVersion':2}, format='json').status_code == 200
    assert c.get(current+'/download').status_code == 404
    assert OrganisationDocument.objects.count() == 2

def test_invalid_upload_rejected(client_for):
    c = client_for('superadmin')
    bad = payload()
    bad['file'] = SimpleUploadedFile('malware.exe', b'not a document', 'application/pdf')
    assert c.post(BASE, bad, format='multipart').status_code == 422
    assert OrganisationDocument.objects.count() == 0
