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


def test_policy_reminders_go_to_responsible_roles_once_and_show_on_calendar(seeded, client_for):
    """POL-02: milestone reminders (custodian / accounts / admin; HR for employee policies; plant for vehicles), once per milestone; calendar item."""
    from assets.policy_alerts import send_reminders
    from notify.models import Notification
    from iam.models import User
    cust, pm = client_for('asset.sky'), client_for('pm.sky')
    today = timezone.localdate()
    mk = lambda kind, title, days: cust.post(A, {'kind': kind, 'title': title, 'policyNo': title, 'insurer': 'ICICI Lombard', 'startDate': str(today - timedelta(days=300)),
                                                'endDate': str(today + timedelta(days=days))}, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4())).data
    wc = mk('employees_compensation', 'WC-7', 7)
    car = mk('motor', 'CAR-30', 30)
    mk('fire_burglary', 'FIRE-20', 20)  # not a milestone day → nothing today
    assert send_reminders(today) > 0
    def who(p): return set(Notification.objects.filter(source_key__startswith=f"policy:{p['id']}:").values_list('user__username', flat=True))
    asset_user = User.objects.get(username='asset.sky')
    assert asset_user.username in who(wc) and asset_user.username in who(car)
    assert 'hr.admin' in who(wc) and 'hr.admin' not in who(car)
    assert 'emp.sky' not in who(wc) | who(car)
    assert not Notification.objects.filter(source_key__contains=':FIRE').exists() and not Notification.objects.filter(title__contains='FIRE-20').exists()
    n = Notification.objects.filter(source_key__startswith=f"policy:{wc['id']}:", user=asset_user).get()
    assert n.title.startswith('Policy expires in 7 days') and n.link == f"/assets/policies?open={wc['id']}" and n.severity == 'warning'
    assert send_reminders(today) == 0  # once per milestone
    # calendar: register viewers see the expiry, employees do not
    s, e = (timezone.now() - timedelta(days=1)).isoformat(), (timezone.now() + timedelta(days=40)).isoformat()
    items = pm.get('/api/v1/calendar/events', {'start': s, 'end': e}).data['items']
    assert any(i['kind'] == 'policy' and i['id'] == car['id'] for i in items)
    mine = client_for('emp.sky').get('/api/v1/calendar/events', {'start': s, 'end': e})
    assert mine.status_code != 200 or not any(i['kind'] == 'policy' for i in mine.data['items'])


def test_hr_opens_policies_and_renews_employee_covers_only(seeded, client_for):
    """HR sees the register (module 'policies' opens the page without the Assets module), adds / renews employee covers,
    and cannot add or change other policies (motor, property …)."""
    hr = client_for('hr.admin')
    today = timezone.localdate()
    assert 'policies' in hr.get('/api/v1/me').data['modules']
    meta = hr.get(A).data
    assert meta['permissions']['create'] and meta['permissions']['renew'] and 'group_mediclaim' in meta['onlyKinds'] and 'motor' not in meta['onlyKinds']
    med = {'kind': 'group_mediclaim', 'title': 'Group mediclaim — staff', 'policyNo': 'GMC-26', 'insurer': 'Star Health', 'startDate': str(today - timedelta(days=360)),
           'endDate': str(today + timedelta(days=5)), 'premium': '160000'}
    r = hr.post(A, med, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert r.status_code == 201, r.data
    car = {**med, 'kind': 'motor', 'title': 'Brio', 'policyNo': 'CAR-1'}
    assert hr.post(A, car, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4())).status_code == 403
    n = hr.post(f"{A}/{r.data['id']}/renew", {'expectedVersion': r.data['version'], 'policyNo': 'GMC-27', 'endDate': str(today + timedelta(days=370))}, format='json')
    assert n.status_code == 201 and n.data['policyNo'] == 'GMC-27'
    cust = client_for('asset.sky')
    m = cust.post(A, car, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert m.status_code == 201
    assert hr.patch(f"{A}/{m.data['id']}", {'expectedVersion': m.data['version'], 'remarks': 'x'}, format='json').status_code == 403
    assert hr.get(f"{A}/{m.data['id']}").status_code == 200  # can still see it
