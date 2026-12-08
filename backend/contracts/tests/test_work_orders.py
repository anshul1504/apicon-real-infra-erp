"""WK-01 acceptance: authorised scope, effective-dated variations and committed/remaining work."""
from datetime import timedelta
from decimal import Decimal
import io
import uuid
import pytest
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from core.models import Project
from core.services import DomainError, business_date
from contracts.models import WorkOrder, WorkOrderLineRevision, Measurement
from contracts.work_orders import authorise_measurement
from projects.models import WbsNode
from vendors.models import Vendor
from procurement.models import Commitment

pytestmark = pytest.mark.django_db
BASE = '/api/v1/work-orders'


def key(): return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}


def payload(c):
    p = Project.objects.get(code='SKY')
    r = c.get(f'{BASE}/choices?project={p.pk}')
    assert r.status_code == 200, r.data
    planner = __import__('rest_framework.test', fromlist=['APIClient']).APIClient()
    from iam.models import User
    planner.force_authenticate(User.objects.get(username='planner.sky'))
    planner.post(f'/api/v1/project-wbs/{p.pk}/publish', {'note': 'Contract scope baseline'}, format='json')
    w = WbsNode.objects.filter(project=p, published_at__isnull=False).first()
    v = Vendor.objects.get(legal_name='Konkan Piling Works Pvt Ltd')
    today = business_date()
    return {'projectId': str(p.pk), 'vendorId': str(v.pk), 'title': 'Pier foundations', 'scope': 'Pile construction',
            'startDate': str(today), 'endDate': str(today + timedelta(days=100)), 'variationTerms': 'Prior written approval',
            'lines': [{'wbsId': str(w.pk), 'description': 'Bored piles', 'uom': 'M', 'qty': '100', 'rate': '1000'}],
            'milestones': [{'name': 'First pier', 'dueDate': str(today + timedelta(days=30)), 'pctOfValue': '50'}]}


def go(c, d, action, base=BASE, **extra):
    now = c.get(f"{base}/{d['id']}").data
    return c.post(f"{base}/{d['id']}/transitions", {'expectedVersion': now['version'], 'action': action, **extra}, format='json')


def signed(c, d):
    b = io.BytesIO(); Image.new('RGB', (20,20), 'white').save(b, format='PNG')
    r = c.post('/api/v1/files/uploads', {'entityId': d['entityId'], 'ownerType': 'contracts.workorder', 'ownerId': d['id'], 'docType': 'signed_copy',
               'operationId': str(uuid.uuid4()), 'file': SimpleUploadedFile('signed.png', b.getvalue(), content_type='image/png')}, format='multipart')
    assert r.status_code == 201, r.data
    f = r.data
    assert c.post(f"/api/v1/files/{f['id']}/complete", {'expectedVersion': f['version'], 'checksum': f['checksum']}, format='json').status_code == 200


def release(client_for):
    c = client_for('contracts.sky')
    r = c.post(BASE, payload(c), format='json', **key()); assert r.status_code == 201, r.data
    d = r.data
    assert go(c, d, 'submit').data['status'] == 'in_review'
    assert go(client_for('pm.sky'), d, 'approve').data['status'] == 'in_review'
    assert go(client_for('finance.checker'), d, 'approve').data['status'] == 'approved'
    assert go(c, d, 'release', signedRef='WO/SIGNED/001').data['code'] == 'SIGNED_COPY_REQUIRED'
    signed(c, d)
    r = go(c, d, 'release', signedRef='WO/SIGNED/001'); assert r.status_code == 200, r.data
    return c, r.data


def test_signed_release_commitment_and_frozen_scope(seeded, client_for):
    c, d = release(client_for)
    assert d['total'] == '100000' and d['lines'][0]['remaining'] == '100' and d['signedFiles'][0]['checksum']
    assert Commitment.objects.get(source_id=d['id']).amount == Decimal('100000')
    assert c.patch(f"{BASE}/{d['id']}", {'expectedVersion': d['version'], 'title': 'Unauthorised rewrite'}, format='json').status_code == 409
    assert go(c, d, 'release', signedRef='Again').status_code == 409
    assert Commitment.objects.filter(source_id=d['id']).count() == 1
    assert go(c, d, 'close', note='done').data['code'] == 'NO_FINAL_WCC'


def test_approved_variation_authorises_scope_by_effective_date(seeded, client_for):
    c, d = release(client_for)
    line = WorkOrder.objects.get(pk=d['id']).lines.get()
    today = business_date()
    with pytest.raises(DomainError, match='exceeds authorised'):
        authorise_measurement(line, today, Decimal('101'))
    body = {'woId': d['id'], 'kind': 'mixed', 'reason': 'Additional pile length', 'effectiveFrom': str(today + timedelta(days=1)),
            'lines': [{'lineId': str(line.pk), 'qtyAfter': '120', 'rateAfter': '1100', 'rateBasis': 'Agreed revised boring rate'}]}
    v = c.post('/api/v1/wo-variations', body, format='json', **key()); assert v.status_code == 201, v.data
    v = v.data; assert v['deltaAmount'] == '32000'
    assert go(c, v, 'submit', '/api/v1/wo-variations').status_code == 200
    with pytest.raises(DomainError): authorise_measurement(line, today + timedelta(days=1), Decimal('120'))
    assert go(client_for('pm.sky'), v, 'approve', '/api/v1/wo-variations').status_code == 200
    assert go(client_for('finance.checker'), v, 'approve', '/api/v1/wo-variations').data['status'] == 'approved'
    assert authorise_measurement(line, today + timedelta(days=1), Decimal('120')).rate == Decimal('1100')
    with pytest.raises(DomainError): authorise_measurement(line, today, Decimal('120'))
    d = c.get(f"{BASE}/{d['id']}").data
    assert d['revision'] == 1 and d['originalTotal'] == '100000' and d['total'] == '132000'
    assert list(WorkOrderLineRevision.objects.filter(line=line).values_list('rate', flat=True)) == [Decimal('1000'), Decimal('1100')]
    assert list(Commitment.objects.filter(source_id=d['id']).order_by('at').values_list('amount', flat=True)) == [Decimal('100000'), Decimal('32000')]


def test_versions_idempotency_scope_and_validation(seeded, client_for):
    c = client_for('contracts.sky'); b = payload(c); k = key()
    r = c.post(BASE, b, format='json', **k); assert r.status_code == 201, r.data
    d = r.data
    assert c.post(BASE, b, format='json', **k).data['id'] == d['id']
    assert c.post(BASE, {**b, 'title': 'Changed'}, format='json', **k).status_code == 409
    assert c.patch(f"{BASE}/{d['id']}", {'expectedVersion': 999, 'title': 'x'}, format='json').status_code == 409
    assert client_for('pm.met').get(f"{BASE}/{d['id']}").status_code == 404
    assert client_for('eng.sky').post(BASE, b, format='json', **key()).status_code in (403,404)
    assert c.post(BASE, {**b, 'lines': [{**b['lines'][0], 'qty': '0'}]}, format='json', **key()).status_code == 422
    assert c.post(BASE, {**b, 'milestones': [{**b['milestones'][0], 'pctOfValue': '101'}]}, format='json', **key()).status_code == 422
    assert c.post(BASE, {**b, 'endDate': str(business_date() - timedelta(days=1))}, format='json', **key()).status_code == 422
    assert go(c, d, 'cancel').status_code == 422
    assert go(c, d, 'cancel', note='Duplicate scope').data['status'] == 'cancelled'


def test_workflow_separation_threshold_and_return(seeded, client_for):
    c = client_for('contracts.sky'); b = payload(c)
    b['lines'][0]['rate'] = '100000'
    d = c.post(BASE, b, format='json', **key()).data
    assert go(c, d, 'submit').status_code == 200
    assert go(c, d, 'approve').status_code == 403
    assert go(client_for('pm.sky'), d, 'approve').status_code == 403  # 50 lakh ceiling
    from iam.models import RoleAssignment
    RoleAssignment.objects.filter(user__username='pm.sky').update(amount_ceiling=Decimal('20000000'))
    assert go(client_for('pm.sky'), d, 'return').status_code == 422
    assert go(client_for('pm.sky'), d, 'return', note='Break up quantities').data['status'] == 'returned'


def test_scope_replay_revocation_and_project_freeze(seeded, client_for):
    from iam.models import RoleAssignment
    c = client_for('contracts.sky'); b = payload(c); k = key()
    d = c.post(BASE, b, format='json', **k).data
    RoleAssignment.objects.filter(user__username='contracts.sky').delete()
    assert c.post(BASE, b, format='json', **k).status_code == 404
    assert WorkOrder.objects.count() == 1
    Project.objects.filter(code='SKY').update(status='closed')
    assert client_for('superadmin').patch(f"{BASE}/{d['id']}", {'expectedVersion': d['version'], 'title': 'Closed edit'}, format='json').status_code == 409


def test_exports_use_scope_filters_and_formula_safe_cells(seeded, client_for):
    c, d = release(client_for)
    wo = WorkOrder.objects.get(pk=d['id'])
    line = wo.lines.get()
    line.description = '=UNTRUSTED()'
    line.save(update_fields=['description'])
    r = c.get(f'{BASE}/{wo.pk}/export')
    assert r.status_code == 200 and "'=UNTRUSTED()" in r.content.decode('utf-8-sig')
    assert wo.document_no in r.content.decode('utf-8-sig')
    assert c.get(f'{BASE}/export?status=draft').content.decode('utf-8-sig').count('UNTRUSTED') == 0
    assert client_for('pm.met').get(f'{BASE}/{wo.pk}/export').status_code == 404
    assert client_for('eng.sky').get(f'{BASE}/{wo.pk}/export').status_code == 403


def test_variation_rejects_retroactive_signed_measurements_and_bad_scope(seeded, client_for):
    c, d = release(client_for)
    wo = WorkOrder.objects.get(pk=d['id']); line = wo.lines.get(); rev = line.revisions.get()
    Measurement.objects.create(org=wo.org, entity=wo.entity, project=wo.project, wo=wo, line=line, line_revision=rev,
                               measured_on=business_date(), location='Pier P1', qty=10, rate=1000, amount=10000, status='approved', created_by=wo.created_by, updated_by=wo.created_by)
    body = {'woId': d['id'], 'kind': 'quantity', 'reason': 'More work', 'effectiveFrom': str(business_date()),
            'lines': [{'lineId': str(line.pk), 'qtyAfter': '120', 'rateAfter': '1000'}]}
    assert c.post('/api/v1/wo-variations', body, format='json', **key()).data['code'] == 'MEASURED_PERIOD'
    body['effectiveFrom'] = str(business_date() + timedelta(days=1))
    body['lines'][0]['qtyAfter'] = '9'
    assert c.post('/api/v1/wo-variations', body, format='json', **key()).data['code'] == 'BELOW_MEASURED'
    body['lines'][0]['qtyAfter'] = '120'; body['lines'][0]['rateAfter'] = '1100'
    assert c.post('/api/v1/wo-variations', body, format='json', **key()).status_code == 422
    with pytest.raises(DomainError): authorise_measurement(line, business_date(), Decimal('91'))
