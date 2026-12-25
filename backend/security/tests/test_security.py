"""⭐ SEC-01..08 Security & Guards: posts, guards, roster with handover, visitor / vehicle gate registers, QR patrol, incidents, dashboard."""
import uuid

import pytest
from rest_framework.test import APIClient

from core.models import Project
from iam.models import RoleAssignment, User
from notify.models import Notification

pytestmark = pytest.mark.django_db


def key(): return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}
def sky(): return Project.objects.get(code='SKY')


def person(username, role):
    p = sky()
    u = User.objects.create_user(username=username, email=f'{username}@apicon.example', org=p.org, first_name=username.split('.')[0].title())
    a = RoleAssignment.objects.create(org=p.org, user=u, role_id=role, entity=p.entity)
    a.projects.add(p)
    c = APIClient(); c.force_authenticate(u)
    return c


def post(c, path, body, expect=201):
    r = c.post(f'/api/v1/security/{path}', body, format='json', **key())
    assert r.status_code == expect, r.data
    return r.data


def test_security_officer_runs_gate_roster_patrol_and_incidents(client_for):
    p = sky(); pid = str(p.pk)
    officer, guard_c = person('raghav.sec', 'SECURITY_OFFICER'), person('ramesh.guard', 'SECURITY_GUARD')
    # posts & guards (officer); a guard cannot set up posts
    gate = post(officer, 'posts', {'projectId': pid, 'name': 'Main gate', 'kind': 'main_gate', 'guardsDay': 2, 'guardsNight': 1})
    cp = post(officer, 'posts', {'projectId': pid, 'name': 'Cement godown', 'kind': 'checkpoint'})
    post(guard_c, 'posts', {'projectId': pid, 'name': 'Camp', 'kind': 'labour_camp'}, expect=422)
    post(officer, 'posts', {'projectId': pid, 'name': 'main gate'}, expect=422)  # duplicate name
    g1 = post(officer, 'guards', {'projectId': pid, 'name': 'Ramesh Yadav', 'mobile': '9876501234', 'agencyName': 'Shield Security',
                                  'idType': 'aadhaar', 'idNumber': '2345 6789 0123', 'policeVerified': True})
    assert g1['idLast4'] == '0123' and g1['source'] == 'Shield Security'
    g2 = post(officer, 'guards', {'projectId': pid, 'name': 'Suresh Singh'})
    # roster: two guards on the day shift; a repeat is skipped; copy to tomorrow
    import datetime as dt
    from core.services import business_date
    today = business_date()
    r = post(officer, 'duties', {'projectId': pid, 'date': str(today), 'shift': 'day', 'postId': gate['id'], 'guardIds': [g1['id'], g2['id']]})
    assert len(r['items']) == 2 and r['skipped'] == []
    assert post(officer, 'duties', {'projectId': pid, 'date': str(today), 'shift': 'day', 'postId': gate['id'], 'guardIds': [g1['id']]})['skipped'] == ['Ramesh Yadav']
    d1 = r['items'][0]
    on = guard_c.post(f"/api/v1/security/duties/{d1['id']}/mark", {'expectedVersion': d1['version'], 'status': 'on_duty'}, format='json')
    assert on.status_code == 200 and on.data['checkInAt']
    off = guard_c.post(f"/api/v1/security/duties/{d1['id']}/mark", {'expectedVersion': on.data['version'], 'status': 'relieved',
                                                                    'handoverNotes': 'Keys of store handed over; truck MP09 inside'}, format='json')
    assert off.status_code == 200 and off.data['status'] == 'relieved' and 'Keys' in off.data['handoverNotes']
    assert officer.post('/api/v1/security/duties/copy', {'projectId': pid, 'fromDate': str(today), 'toDate': str(today + dt.timedelta(days=1))},
                        format='json').data['created'] == 2
    # visitor in → host notified → out
    pm = User.objects.get(username='pm.sky')
    v = post(guard_c, 'visitors', {'projectId': pid, 'postId': gate['id'], 'name': 'NHAI IE team', 'company': 'NHAI', 'purpose': 'inspection',
                                   'hostId': str(pm.pk), 'people': 3, 'idType': 'company_id', 'idNumber': 'IE-77881', 'safetyBriefed': True})
    assert v['documentNo'].startswith('VIS/') and v['status'] == 'in' and v['idLast4'] == '7881'
    assert Notification.objects.filter(user=pm, title__contains='Visitor at the gate').exists()
    out = guard_c.post(f"/api/v1/security/visitors/{v['id']}/out", {'expectedVersion': v['version']}, format='json')
    assert out.status_code == 200 and out.data['status'] == 'out'
    assert guard_c.post(f"/api/v1/security/visitors/{v['id']}/out", {'expectedVersion': out.data['version']}, format='json').status_code == 409
    # vehicle: material out needs gate pass no. and a load check
    post(guard_c, 'vehicles', {'projectId': pid, 'vehicleNo': 'MP 09 HG 1234', 'purpose': 'material_out'}, expect=422)
    veh = post(guard_c, 'vehicles', {'projectId': pid, 'vehicleNo': 'MP 09 HG 1234', 'purpose': 'material_out', 'referenceNo': 'GP/APC/0042',
                                     'material': 'Shuttering plates 40 nos'})
    assert veh['vehicleNo'] == 'MP09HG1234'
    post(guard_c, 'vehicles', {'projectId': pid, 'vehicleNo': 'MP09HG1234', 'purpose': 'material_in'}, expect=422)  # already inside
    assert guard_c.post(f"/api/v1/security/vehicles/{veh['id']}/out", {'expectedVersion': veh['version']}, format='json').status_code == 422
    vo = guard_c.post(f"/api/v1/security/vehicles/{veh['id']}/out", {'expectedVersion': veh['version'], 'loadChecked': True, 'remarks': '40 plates counted'},
                      format='json')
    assert vo.status_code == 200 and vo.data['outChecked']
    csv = officer.get('/api/v1/security/vehicles', {'export': 'csv'})
    assert csv.status_code == 200 and b'MP09HG1234' in csv.content
    # patrol: QR scan with an issue alerts the officer
    s = post(guard_c, 'patrols', {'qr': cp['qr'], 'guardId': g1['id'], 'allOk': False, 'note': 'Godown lock broken'})
    assert s['byQr'] and not s['allOk']
    assert Notification.objects.filter(user__username='raghav.sec', title__contains='Patrol issue').exists()
    # incident: guard reports, officer closes with action taken
    inc = post(guard_c, 'incidents', {'projectId': pid, 'kind': 'theft', 'severity': 'high', 'location': 'Cement godown',
                                      'description': '6 bags of cement missing after night shift', 'lossAmount': '2400'})
    assert inc['documentNo'].startswith('SIR/') and inc['status'] == 'open' and inc['actions'] == []
    assert Notification.objects.filter(user=pm, title__contains='High incident').exists()
    det = officer.get(f"/api/v1/security/incidents/{inc['id']}").data
    assert det['actions'] == ['investigate', 'close']
    bad = officer.post(f"/api/v1/security/incidents/{inc['id']}/transitions", {'expectedVersion': det['version'], 'action': 'close'}, format='json')
    assert bad.status_code == 422
    ok = officer.post(f"/api/v1/security/incidents/{inc['id']}/transitions", {'expectedVersion': det['version'], 'action': 'close',
                                                                             'actionTaken': 'New lock fitted; night guard changed; police informed'}, format='json')
    assert ok.status_code == 200 and ok.data['status'] == 'closed' and ok.data['closedBy']
    # dashboard
    dash = officer.get('/api/v1/security/dashboard').data
    assert dash['guardsRequired'] >= 1 and dash['missedCheckpoints'] == 0 and dash['openIncidents'] == 0 and dash['visitorsToday'] == 1
    # another project's people cannot see this site (concealed)
    assert client_for('store.met').get('/api/v1/security/visitors').data.get('items', []) == []


def test_security_module_visible_by_role():
    from iam.modules import for_roles
    assert 'security' in for_roles(['SECURITY_GUARD']) and 'security' in for_roles(['PROJECT_MANAGER']) and 'security' not in for_roles(['ACCOUNTANT'])


def test_security_job_profile_suggested_from_designation():
    from iam import job_profiles as jp
    assert jp.suggest('Security In-charge') == 'security' and jp.suggest('Security Guard') == 'security' and jp.suggest('Site In-charge') == 'project_incharge'
    assert jp.mine(['SECURITY_OFFICER', 'EMPLOYEE_SELF']) == ['security']
