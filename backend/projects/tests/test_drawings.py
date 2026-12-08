"""PL-05 acceptance: one current issued revision, GFC needs client/IE approval, acknowledgements, DPR keeps the exact revision."""
import io
import uuid

import pytest
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile

from core.models import Project, Site
from iam.models import User
from projects.models import DprLine, DrawingRevision, WbsNode
from projects.tests.test_dpr import body, plan

pytestmark = pytest.mark.django_db


def key():
    return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}


def attach(c, rev):
    b = io.BytesIO()
    Image.new('RGB', (20, 20), 'white').save(b, format='PNG')
    r = c.post('/api/v1/files/uploads', {'entityId': rev['entityId'], 'ownerType': 'projects.drawingrevision', 'ownerId': rev['id'], 'docType': 'other',
               'operationId': str(uuid.uuid4()), 'file': SimpleUploadedFile('gad.png', b.getvalue(), content_type='image/png')}, format='multipart')
    assert r.status_code == 201, r.data
    f = r.data
    assert c.post(f"/api/v1/files/{f['id']}/complete", {'expectedVersion': f['version'], 'checksum': f['checksum']}, format='json').status_code == 200


def go(c, rev, action, **extra):
    d = c.get(f"/api/v1/drawing-revisions/{rev['id']}").data
    return c.post(f"/api/v1/drawing-revisions/{rev['id']}/transitions", {'expectedVersion': d['version'], 'action': action, **extra}, format='json')


def issue_rev(c, pm, drawing_id, code, ref='IE/SKY/2026/14', note='', recipients=()):
    rev = c.post(f'/api/v1/drawings/{drawing_id}/revisions', {'revisionCode': code, 'purpose': 'construction', 'changeNote': note, 'clientApprovalRef': ref}, format='json', **key())
    assert rev.status_code == 201, rev.data
    rev = rev.data
    assert go(c, rev, 'submit').data['code'] == 'PROOF_REQUIRED'
    attach(c, rev)
    assert go(c, rev, 'submit').data['status'] == 'in_review'
    assert go(pm, rev, 'approve', note='Checked').data['status'] == 'approved'
    r = go(c, rev, 'issue', recipients=[str(u.pk) for u in recipients])
    assert r.status_code == 200, r.data
    return r.data


def test_issue_supersede_gfc_and_acknowledgement(seeded, client_for):
    c, pm, sky = client_for('planner.sky'), client_for('pm.sky'), Project.objects.get(code='SKY')
    w = WbsNode.objects.get(project=sky, code='1.1')
    d = c.post(f'/api/v1/project-drawings/{sky.pk}/drawings', {'number': 'SKY/GAD/P1-001', 'title': 'Pier P1 pile layout', 'discipline': 'structural',
               'drawingType': 'gad', 'wbsIds': [str(w.pk)]}, format='json', **key())
    assert d.status_code == 201
    assert c.post(f'/api/v1/project-drawings/{sky.pk}/drawings', {'number': 'sky gad p1 001', 'title': 'dup', 'discipline': 'structural', 'drawingType': 'gad'},
                  format='json', **key()).data['code'] == 'DUPLICATE_DRAWING'
    assert client_for('eng.sky').post(f'/api/v1/project-drawings/{sky.pk}/drawings', {'number': 'X', 'title': 'x', 'discipline': 'structural', 'drawingType': 'gad'}, format='json', **key()).status_code == 403
    eng = User.objects.get(username='eng.sky')
    # GFC without client / IE approval reference cannot be issued.
    rev = c.post(f"/api/v1/drawings/{d.data['id']}/revisions", {'revisionCode': 'R0', 'purpose': 'construction'}, format='json', **key()).data
    attach(c, rev)
    go(c, rev, 'submit')
    go(pm, rev, 'approve', note='ok')
    assert go(c, rev, 'issue').data['code'] == 'GFC_APPROVAL_REQUIRED'
    assert go(pm, rev, 'issue').status_code == 403
    rev = c.patch(f"/api/v1/drawing-revisions/{rev['id']}", {'expectedVersion': c.get(f"/api/v1/drawing-revisions/{rev['id']}").data['version'], 'clientApprovalRef': 'x'}, format='json')
    assert rev.status_code == 409  # approved revisions are frozen
    r0 = DrawingRevision.objects.get(drawing_id=d.data['id'], revision_code='R0')
    r0.client_approval_ref = 'IE/SKY/2026/11'
    r0.save(update_fields=['client_approval_ref'])
    r0d = go(c, {'id': str(r0.pk)}, 'issue', recipients=[str(eng.pk)]).data
    assert r0d['status'] == 'issued' and r0d['file']['checksum']
    assert client_for('eng.sky').post(f"/api/v1/drawing-revisions/{r0.pk}/acknowledge", {'note': 'Received at site'}, format='json').data['distribution'][0]['acknowledgedAt']
    assert client_for('qa.sky').post(f"/api/v1/drawing-revisions/{r0.pk}/acknowledge", {}, format='json').data['code'] == 'NOT_RECIPIENT'
    r1 = issue_rev(c, pm, d.data['id'], 'R1', note='Pile spacing revised', recipients=[eng])
    r0.refresh_from_db()
    assert r0.status == 'superseded' and DrawingRevision.objects.filter(drawing_id=d.data['id'], status='issued').count() == 1
    assert client_for('eng.sky').post(f"/api/v1/drawing-revisions/{r0.pk}/acknowledge", {}, format='json').data['code'] == 'NOT_CURRENT'
    assert c.post(f"/api/v1/drawings/{d.data['id']}/revisions", {'revisionCode': 'R2', 'purpose': 'construction'}, format='json', **key()).status_code == 422  # change note
    reg = c.get(f'/api/v1/project-drawings/{sky.pk}').data['items'][0]
    assert reg['current']['revisionCode'] == 'R1' and reg['pendingAcks'] == 1 and r1['revisionCode'] == 'R1'


def test_dpr_keeps_drawing_revision_used_at_capture(seeded, client_for):
    sky, site = plan(client_for)
    c, pm = client_for('planner.sky'), client_for('pm.sky')
    d = c.post(f'/api/v1/project-drawings/{sky.pk}/drawings', {'number': 'SKY/RF/P1-002', 'title': 'Pile reinforcement', 'discipline': 'structural',
               'drawingType': 'reinforcement'}, format='json', **key()).data
    r0 = issue_rev(c, pm, d['id'], 'R0')
    eng = client_for('eng.sky')
    b = body(site, 'drg-1')
    b['lines'][0]['drawingRevisionId'] = r0['id']
    dpr = eng.post(f'/api/v1/project-dprs/{sky.pk}/reports', b, format='json')
    assert dpr.status_code == 201, dpr.data
    issue_rev(c, pm, d['id'], 'R1', note='Lap length change')
    line = DprLine.objects.get(dpr_id=dpr.data['id'])
    assert line.drawing_revision_id == uuid.UUID(r0['id']) and line.drawing_ref == 'SKY/RF/P1-002 R0'
    assert eng.get(f"/api/v1/dprs/{dpr.data['id']}").data['lines'][0]['drawingStatus'] == 'superseded'
    b2 = body(site, 'drg-2', on='2026-12-02')
    b2['lines'][0]['drawingRevisionId'] = r0['id']
    assert eng.post(f'/api/v1/project-dprs/{sky.pk}/reports', b2, format='json').data['code'] == 'DRAWING_NOT_CURRENT'
