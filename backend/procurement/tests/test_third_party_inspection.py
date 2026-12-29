"""Third-party inspection (client 2026-12-29): QC → TPI request → send → agency report → QC passes on that report.
Also: one-tap QC decision puts the whole pending lot into accepted / rejected / held."""
import io
import uuid
import pytest
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from procurement.models import PurchaseOrder, QualityInspection, ThirdPartyInspection
from procurement.receipts import balance
from procurement.tests.test_raw_quality import pending, qt, certificate

pytestmark = pytest.mark.django_db


def upload(c, owner_type, obj):
    b = io.BytesIO(); Image.new('RGB', (10, 10)).save(b, format='PNG')
    f = c.post('/api/v1/files/uploads', {'entityId': str(obj.entity_id), 'ownerType': owner_type, 'ownerId': str(obj.pk),
               'operationId': str(uuid.uuid4()), 'file': SimpleUploadedFile('report.png', b.getvalue(), content_type='image/png')}, format='multipart')
    assert f.status_code == 201, f.data
    done = c.post(f"/api/v1/files/{f.data['id']}/complete", {'expectedVersion': f.data['version'], 'checksum': f.data['checksum']}, format='json')
    assert done.status_code == 200, done.data


def decide(c, obj, decision, **extra):
    d = c.get(f'/api/v1/raw-material-qc/{obj.pk}').data
    return c.patch(f'/api/v1/raw-material-qc/{obj.pk}', {'expectedVersion': d['version'], 'decision': decision, **extra}, format='json')


def test_tpi_report_closes_lab_test_for_qc(seeded, client_for):
    obj = pending(client_for, 'tpi', '30'); ins = client_for('qa.sky')
    po = PurchaseOrder.objects.get(pk=obj.lot.origin_receipt_line.schedule.line.po_id)
    po.lab_test_required = True; po.save(update_fields=['lab_test_required'])
    assert decide(ins, obj, 'accept', mtcStatus='not_received').status_code == 200
    certificate(client_for, obj)  # steel/cement evidence file (generic doc type, not a lab report)
    assert qt(ins, obj, 'submit').data['code'] == 'LAB_TEST_REQUIRED'

    cand = ins.get(f'/api/v1/third-party-inspections/candidates?qc={obj.pk}').data
    assert str(obj.pk) in [x['id'] for x in cand['items']] and cand['po']['labTestRequired'] is True
    t = ins.post('/api/v1/third-party-inspections', {'inspectionIds': [str(obj.pk)]}, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert t.status_code == 201, t.data
    t = t.data; assert t['documentNo'] and t['status'] == 'draft' and len(t['materials']) == 1
    assert ins.post(f"/api/v1/third-party-inspections/{t['id']}/send", {'expectedVersion': t['version']}, format='json').status_code == 422
    t = ins.patch(f"/api/v1/third-party-inspections/{t['id']}", {'expectedVersion': t['version'], 'agencyName': 'Example Testing Lab',
                  'tests': ['Tensile strength', 'Bend test']}, format='json').data
    t = ins.post(f"/api/v1/third-party-inspections/{t['id']}/send", {'expectedVersion': t['version']}, format='json')
    assert t.status_code == 200, t.data
    t = t.data; assert t['status'] == 'sent' and t['sentAt']

    body = {'result': 'pass', 'reportNo': 'TPI-REP-7', 'reportDate': timezone.localdate().isoformat()}
    r = ins.post(f"/api/v1/third-party-inspections/{t['id']}/result", {'expectedVersion': t['version'], **body}, format='json')
    assert r.data['code'] == 'REPORT_REQUIRED'
    upload(ins, 'procurement.thirdpartyinspection', ThirdPartyInspection.objects.get(pk=t['id']))
    r = ins.post(f"/api/v1/third-party-inspections/{t['id']}/result", {'expectedVersion': t['version'], **body}, format='json')
    assert r.status_code == 200, r.data
    assert r.data['status'] == 'closed' and r.data['result'] == 'pass' and r.data['reportFiles'] == 1
    obj.refresh_from_db()
    assert obj.lab_reference == 'TPI-REP-7' and 'TPI-REP-7' in obj.results
    assert qt(ins, obj, 'submit').status_code == 200
    assert ins.post(f"/api/v1/third-party-inspections/{t['id']}/result", {'expectedVersion': r.data['version'], **body}, format='json').status_code == 409


def test_qc_decision_reject_moves_whole_lot(seeded, client_for):
    obj = pending(client_for, 'tpirej', '30'); ins = client_for('qa.sky')
    r = decide(ins, obj, 'reject')
    assert r.status_code == 200, r.data
    obj.refresh_from_db()
    assert obj.sampled_qty == 30 and obj.rejected_qty == 30 and obj.accepted_qty == 0 and obj.held_qty == 0
    assert r.data['decision'] == 'reject'
    certificate(client_for, obj)
    assert qt(ins, obj, 'submit').data['code'] == 'MTC_STATUS'
    decide(ins, obj, 'reject', mtcStatus='received')  # certificate file above counts as the MTC attachment
    assert qt(ins, obj, 'submit').status_code == 200
    assert qt(client_for('qa.lead'), obj, 'approve').status_code == 200
    assert balance(obj.lot, 'rejected') == 30 and balance(obj.lot, 'accepted') == 0 and balance(obj.lot, 'quarantine') == 0


@pytest.mark.django_db(transaction=True)
def test_qc_save_and_submit_without_outer_transaction(seeded, client_for):
    """Regression (2026-12-29 live 500): QC save used select_for_update outside transaction.atomic. A transactional
    test has no wrapping transaction, so the API path itself must open one."""
    obj = pending(client_for, 'qcatomic', '10'); ins = client_for('qa.sky')
    r = decide(ins, obj, 'accept', mtcStatus='not_received')
    assert r.status_code == 200, r.data
    certificate(client_for, obj)
    assert qt(ins, obj, 'submit').status_code == 200
