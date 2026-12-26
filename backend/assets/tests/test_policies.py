"""⭐ POL-01 Insurance & policies register: role-wise add / edit / renew / cancel / delete, expiry state, renewal chain, attachments, CSV."""
import uuid
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

pytestmark = pytest.mark.django_db
A = '/api/v1/company-policies'


def test_policy_register_roles_state_renew(seeded, client_for):
    cust, fin, pm, emp = client_for('asset.sky'), client_for('finance.checker'), client_for('pm.sky'), client_for('emp.sky')
    today = timezone.localdate()
    assert emp.get(A).status_code == 403
    assert pm.get(A).status_code == 200 and not pm.get(A).data['permissions']['create']
    body = {'kind': 'motor', 'title': 'Hydra MP-09-DQ-9088', 'policyNo': 'HYD-1', 'insurer': 'Tata AIG', 'covered': 'MP-09-DQ-9088',
            'startDate': str(today - timedelta(days=340)), 'endDate': str(today + timedelta(days=20)), 'premium': '13611'}
    assert pm.post(A, body, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4())).status_code == 403
    r = cust.post(A, body, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert r.status_code == 201, r.data
    assert r.data['state'] == 'due' and r.data['daysLeft'] == 20
    dup = cust.post(A, body, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert dup.status_code == 409
    bad = cust.post(A, {**body, 'policyNo': 'X', 'endDate': str(today - timedelta(days=400))}, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert bad.status_code == 422
    pid = r.data['id']
    # policy copy attaches to the record
    up = cust.post('/api/v1/files/uploads', {'file': SimpleUploadedFile('policy.pdf', b'%PDF-1.4 test', content_type='application/pdf'), 'operationId': str(uuid.uuid4()),
                                             'entityId': r.data['entityId'], 'ownerType': 'assets.companypolicy', 'ownerId': pid, 'docType': 'insurance'}, format='multipart')
    assert up.status_code == 201, up.data
    assert pm.get(f'/api/v1/files?ownerType=assets.companypolicy&ownerId={pid}').status_code == 200
    # renew → new running policy, old one kept as renewed
    n = cust.post(f'{A}/{pid}/renew', {'expectedVersion': r.data['version'], 'policyNo': 'HYD-2', 'endDate': str(today + timedelta(days=385)), 'premium': '14200'}, format='json')
    assert n.status_code == 201, n.data
    assert n.data['startDate'] == today + timedelta(days=21) and n.data['previous'][0]['policyNo'] == 'HYD-1' and n.data['state'] == 'valid'
    old = cust.get(f'{A}/{pid}').data
    assert old['status'] == 'renewed' and old['renewedBy']['policyNo'] == 'HYD-2'
    lst = pm.get(A).data
    assert [x['policyNo'] for x in lst['items']] == ['HYD-2'] and lst['counts']['live'] == 1
    assert {x['policyNo'] for x in pm.get(f'{A}?state=all').data['items']} == {'HYD-1', 'HYD-2'}
    # cancel: finance only, with reason; delete blocked while it has a renewal
    assert cust.post(f'{A}/{n.data["id"]}/cancel', {'expectedVersion': n.data['version'], 'reason': 'sold'}, format='json').status_code == 403
    assert fin.post(f'{A}/{n.data["id"]}/cancel', {'expectedVersion': n.data['version']}, format='json').status_code == 422
    c = fin.post(f'{A}/{n.data["id"]}/cancel', {'expectedVersion': n.data['version'], 'reason': 'Vehicle sold'}, format='json')
    assert c.status_code == 200 and c.data['state'] == 'cancelled'
    assert cust.delete(f'{A}/{pid}').status_code == 403
    csv = pm.get(f'{A}?state=all&export=csv')
    assert csv.status_code == 200 and b'HYD-2' in b''.join(csv.streaming_content if hasattr(csv, 'streaming_content') else [csv.content])
