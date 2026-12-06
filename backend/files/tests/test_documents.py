"""PR-15 acceptance: revisions preserve prior signed copies for auditors, approvals freeze exact evidence revisions,
uploads are scanned/classified, and access always derives from the owning record (never the attachment ID alone)."""
import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from files.models import ApprovalEvidence, FileObject
from procurement.tests.test_po import _approved_award, _po, _pt

pytestmark = pytest.mark.django_db
OWNER = 'procurement.purchaseorder'


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    from django.core.signals import request_finished
    from django.db import close_old_connections
    request_finished.disconnect(close_old_connections)
    settings.MEDIA_ROOT = tmp_path
    settings.STORAGES = {'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'}}
    yield
    request_finished.connect(close_old_connections)


def _upload(c, po, body=b'%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF', name='signed-po.pdf', doc_type='signed_copy', supersedes=None, complete=True):
    data = {'file': SimpleUploadedFile(name, body, 'application/pdf'), 'entityId': po['entityId'], 'ownerType': OWNER, 'ownerId': po['id'],
            'operationId': str(uuid.uuid4()), 'docType': doc_type}
    if supersedes:data.update(supersedesId=supersedes['id'], supersedesVersion=supersedes['version'])
    r = c.post('/api/v1/files/uploads', data, format='multipart')
    if r.status_code != 201 or not complete:return r
    return c.post(f"/api/v1/files/{r.data['id']}/complete", {'checksum': r.data['checksum'], 'expectedVersion': r.data['version']}, format='json')


def _released_po(seeded, client_for, key):
    award, g, w = _approved_award(client_for, key)
    buyer, ap = client_for('buyer'), client_for('proc.approver')
    po = _po(buyer, award, w).data
    _pt(buyer, po['id'], 'submit')
    return buyer, ap, _pt(ap, po['id'], 'approve').data


def test_po_revision_keeps_old_signed_copy_for_auditors_and_freezes_approval_evidence(seeded, client_for):
    buyer, ap, po = _released_po(seeded, client_for, 'd1')
    signed = _upload(buyer, po)
    assert signed.status_code == 200, signed.data
    rev0 = signed.data
    assert rev0['docType'] == 'signed_copy' and rev0['ownerRevision'] == 0 and rev0['isCurrent'] and rev0['scanStatus'] == 'clean'

    # Amendment submitted to the signatory: the exact current attachment revision is frozen on the approval.
    assert _pt(buyer, po['id'], 'amend').data['status'] == 'amending'
    cur = buyer.get(f"/api/v1/purchase-orders/{po['id']}").data
    line = cur['lines'][0]
    ok = buyer.patch(f"/api/v1/purchase-orders/{po['id']}", {'expectedVersion': cur['version'], 'amendmentReason': 'Pier P4 redesign',
                     'lines': [{'lineId': line['id'], 'qty': '50', 'schedule': [{'date': line['schedule'][0]['date'], 'qty': '50'}]}]}, format='json')
    assert ok.status_code == 200, ok.data
    _pt(buyer, po['id'], 'submit')
    rel = _pt(ap, po['id'], 'approve').data
    assert rel['revision'] == 1
    link = ApprovalEvidence.objects.get(file_id=rev0['id'])
    assert link.revision == 1 and link.checksum_sha256 == rev0['checksum']
    history = buyer.get(f"/api/v1/purchase-orders/{po['id']}/history").data['approvals']
    assert any(e['fileId'] == rev0['id'] for a in history for e in a.get('evidence', []))

    # Re-signed copy for revision 1 supersedes the original; the original stays intact and readable.
    current = buyer.get(f"/api/v1/files?ownerType={OWNER}&ownerId={po['id']}").data['items'][0]
    resigned = _upload(buyer, po, body=b'%PDF-1.4\n2 0 obj<<>>endobj\n%%EOF', name='signed-po-rev1.pdf', doc_type='', supersedes=current)
    assert resigned.status_code == 200, resigned.data
    assert resigned.data['revision'] == 2 and resigned.data['ownerRevision'] == 1 and resigned.data['docType'] == 'signed_copy'
    assert resigned.data['supersedesId'] == rev0['id']

    auditor = client_for('auditor')
    assert [f['id'] for f in auditor.get(f"/api/v1/files?ownerType={OWNER}&ownerId={po['id']}").data['items']] == [resigned.data['id']]
    full = auditor.get(f"/api/v1/files?ownerType={OWNER}&ownerId={po['id']}&history=1").data['items']
    old = next(f for f in full if f['id'] == rev0['id'])
    assert not old['isCurrent'] and old['ownerRevision'] == 0 and old['approvalLinked']
    dl = auditor.get(f"/api/v1/files/{rev0['id']}/download")
    assert dl.status_code == 200 and b''.join(dl.streaming_content).startswith(b'%PDF-1.4\n1 0')

    reg = auditor.get('/api/v1/documents?history=1&docType=signed_copy').data
    mine = [r for r in reg['items'] if r['ownerId'] == po['id']]
    assert {r['revision'] for r in mine} == {1, 2} and all(r['ownerLabel'] == 'Purchase order' and r['link'].endswith(po['id']) for r in mine)
    assert reg['summary']['superseded'] >= 1 and reg['summary']['approvalEvidence'] >= 1
    assert all(r['id'] != rev0['id'] for r in auditor.get('/api/v1/documents').data['items'])  # current-only by default

    # Approval evidence cannot be deleted; a later mistaken revision can be withdrawn, restoring the previous one.
    locked = buyer.delete(f"/api/v1/files/{rev0['id']}", {'expectedVersion': old['version'], 'reason': 'cleanup'}, format='json')
    assert locked.status_code == 409 and locked.data['code'] == 'EVIDENCE_LOCKED'
    gone = buyer.delete(f"/api/v1/files/{resigned.data['id']}", {'expectedVersion': resigned.data['version'], 'reason': 'Wrong scan'}, format='json')
    assert gone.status_code == 200
    assert FileObject.objects.get(pk=rev0['id']).is_current


def test_access_needs_owning_record_and_register_is_scoped(seeded, client_for):
    buyer, ap, po = _released_po(seeded, client_for, 'd2')
    f = _upload(buyer, po).data
    for outsider in ['vendor.ganesh', 'eng.sky']:
        c = client_for(outsider)
        assert c.get(f"/api/v1/files/{f['id']}/download").status_code == 404
        assert c.get(f"/api/v1/files?ownerType={OWNER}&ownerId={po['id']}").status_code == 404
        assert all(r['id'] != f['id'] for r in c.get('/api/v1/documents?history=1').data['items'])
    assert any(r['id'] == f['id'] for r in buyer.get(f"/api/v1/documents?q={po['documentNo']}").data['items'])
    assert buyer.get('/api/v1/documents?ownerType=auth.user').status_code == 422


def test_scan_classification_and_concurrent_revisions(seeded, client_for):
    buyer, ap, po = _released_po(seeded, client_for, 'd3')
    before = FileObject.objects.count()
    bad = _upload(buyer, po, body=b'%PDF-1.4\n1 0 obj<</S/JavaScript/JS(app.alert(1))>>endobj\n%%EOF', complete=False)
    assert bad.status_code == 422 and bad.data['code'] == 'FILE_UNSAFE' and FileObject.objects.count() == before
    assert _upload(buyer, po, doc_type='malware', complete=False).status_code == 422

    base = _upload(buyer, po, doc_type='test_certificate').data
    a = _upload(buyer, po, body=b'%PDF-1.4\n%a\n%%EOF', supersedes=base, complete=False).data
    b = _upload(buyer, po, body=b'%PDF-1.4\n%b\n%%EOF', supersedes=base, complete=False).data
    assert buyer.post(f"/api/v1/files/{a['id']}/complete", {'checksum': a['checksum'], 'expectedVersion': a['version']}, format='json').status_code == 200
    late = buyer.post(f"/api/v1/files/{b['id']}/complete", {'checksum': b['checksum'], 'expectedVersion': b['version']}, format='json')
    assert late.status_code == 409 and late.data['code'] == 'REVISION_CONFLICT'
    assert FileObject.objects.filter(owner_id=po['id'], is_current=True, is_removed=False, status='complete').count() == 1

    cls = buyer.patch(f"/api/v1/files/{a['id']}", {'expectedVersion': FileObject.objects.get(pk=a['id']).version, 'docType': 'inspection_report'}, format='json')
    assert cls.status_code == 200 and cls.data['docTypeLabel'].startswith('Inspection')
