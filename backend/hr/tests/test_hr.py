"""HR-01 / 02 / 04 / 14 acceptance: activation after review, role-separated field sections (site supervisor roster only, payroll pay
only, employee own record), Aadhaar never stored in full, effective-dated changes, offboarding closes access at the effective
date (and waits for company assets), transfers keep history and move access at the effective time, duplicate hire conversion
returns the existing employee, interview access by assignment, verified + versioned documents with expiry."""
import io
from decimal import Decimal
import uuid
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from core.models import Project
from core.services import business_date
from hr import services as svc
from hr.models import Employee, EmployeeAssignment
from iam.authz import Authz
from iam.models import RoleAssignment, User

pytestmark = pytest.mark.django_db
TODAY = business_date()


def key(): return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}
def sky(): return Project.objects.get(code='SKY')
def met(): return Project.objects.exclude(code='SKY').filter(entity=sky().entity).order_by('code').first()
def uid(name): return str(User.objects.get(username=name).pk)


def aadhaar(seed='23456789012'):
    """Valid test Aadhaar: 11 digits + Verhoeff check digit."""
    inv = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]
    c = 0
    for i, ch in enumerate(reversed(seed)): c = svc._D[c][svc._P[(i + 1) % 8][int(ch)]]
    return seed + str(inv[c])


def go(c, path, d, action, note='', expect=200):
    cur = c.get(f'/api/v1/{path}/{d["id"]}').data
    r = c.post(f'/api/v1/{path}/{d["id"]}/transitions', {'expectedVersion': cur['version'], 'action': action, 'note': note}, format='json')
    assert r.status_code == expect, r.data
    return r.data


def attach(c, d, owner):
    b = io.BytesIO(); Image.new('RGB', (20, 20), 'white').save(b, format='PNG')
    r = c.post('/api/v1/files/uploads', {'entityId': d['entityId'], 'ownerType': owner, 'ownerId': d['id'], 'operationId': str(uuid.uuid4()),
                                         'file': SimpleUploadedFile('scan.png', b.getvalue(), content_type='image/png')}, format='multipart')
    assert r.status_code == 201, r.data
    f = r.data
    assert c.post(f"/api/v1/files/{f['id']}/complete", {'expectedVersion': f['version'], 'checksum': f['checksum']}, format='json').status_code == 200


def employee(client_for, first='Ravi', login=None, project=None, expect=201, activate=True, **extra):
    p = project or sky(); c = client_for('hr.admin')
    body = {'entityId': str(p.entity_id), 'projectId': str(p.pk), 'firstName': first, 'lastName': 'Kumar', 'designation': 'Site Engineer (Structures)',
            'department': 'execution', 'grade': 'E2', 'employmentType': 'permanent', 'dateOfJoining': str(TODAY - timedelta(days=400)),
            'dateOfBirth': '1994-05-11', 'gender': 'male', 'mobile': '9876543210', 'pan': 'ABCPK1234F', 'aadhaar': aadhaar(), 'uan': '100200300400',
            'bankName': 'SBI', 'bankAccount': '30012345678', 'ifsc': 'SBIN0001234', 'ctcAnnual': '780000', 'basicMonthly': '26000', 'hraMonthly': '13000',
            'specialMonthly': '16000', **extra}
    if login: body['userId'] = uid(login)
    r = c.post('/api/v1/employees', body, format='json', **key())
    assert r.status_code == expect, r.data
    if expect != 201 or not activate: return r.data
    assert r.data['aadhaar'] == 'XXXX XXXX ' + body['aadhaar'][-4:]
    go(c, 'employees', r.data, 'submit')
    assert go(c, 'employees', r.data, 'approve', expect=403)  # maker cannot verify own record
    e = go(client_for('hr.head'), 'employees', r.data, 'approve')
    assert e['status'] == 'active'
    return e


def test_employee_activation_and_field_sections_by_role(client_for):
    e = employee(client_for, login='emp.sky')
    stored = Employee.objects.get(pk=e['id'])
    assert len(stored.aadhaar_last4) == 4 and aadhaar() not in str(stored.__dict__.values())  # full number never stored
    assert EmployeeAssignment.objects.filter(employee=stored, valid_to__isnull=True).count() == 1
    # a manager with a roster grant does not see the company's HR list — only own record, team and own project
    assert client_for('line.sky').get(f"/api/v1/employees/{e['id']}").status_code == 404
    boss = employee(client_for, login='line.sky', first='Ravi', pan='ABCPR1234F', aadhaar=aadhaar('45678901234'), mobile='9876500002')
    Employee.objects.filter(pk=e['id']).update(supervisor_id=boss['id'])
    # site supervisor (line manager of SKY) sees their reportee's roster only — no salary, identity or employment terms
    roster = client_for('line.sky').get(f"/api/v1/employees/{e['id']}").data
    assert 'dateOfJoining' not in roster and 'grade' not in roster
    assert roster['designation'] and 'basicMonthly' not in roster and 'pan' not in roster and roster['sections'] == ['roster']
    # payroll sees salary, not personal identity
    pay = client_for('payroll').get(f"/api/v1/employees/{e['id']}").data
    assert pay['basicMonthly'] == '26000.00' and pay['grossMonthly'] == '55000.00' and 'pan' not in pay and 'dateOfBirth' not in pay
    # another project's line manager cannot open it
    assert client_for('line.met').get(f"/api/v1/employees/{e['id']}").status_code == 404
    # employee self-service: own record with pay + personal; others concealed
    me = client_for('emp.sky').get('/api/v1/employees/me').data['employee']
    assert me['id'] == e['id'] and me['isSelf'] and set(me['sections']) == {'roster', 'personal', 'pay'}
    other = employee(client_for, first='Meena', pan='ABCPM1234F', aadhaar=aadhaar('34567890123'), mobile='9876500001')
    assert client_for('emp.sky').get(f"/api/v1/employees/{other['id']}").status_code == 404
    assert e['code'].isdigit() and len(e['code']) == 5 and int(other['code']) == int(boss['code']) + 1 == int(e['code']) + 2  # org-wide 5-digit employee ID
    assert [x['id'] for x in client_for('emp.sky').get('/api/v1/employees').data['items']] == [e['id']]
    # duplicate Aadhaar / invalid Aadhaar rejected
    dup = employee(client_for, first='Copy', pan='ABCPX1234F', expect=409, activate=False)
    assert dup['code'] == 'DUPLICATE'
    bad = employee(client_for, first='Bad', pan='ABCPY1234F', aadhaar='234567890123', expect=422, activate=False)
    assert 'aadhaar' in bad['fieldErrors']


def test_effective_dated_change_and_self_service_requests(client_for):
    e = employee(client_for, login='emp.sky')
    hr = client_for('hr.admin')
    fut = TODAY + timedelta(days=10)
    r = hr.post('/api/v1/employee-changes', {'employeeId': e['id'], 'kind': 'pay', 'changes': {'basic_monthly': '29000'}, 'reason': 'Annual increment 2026',
                                             'effectiveDate': str(fut)}, format='json', **key())
    assert r.status_code == 201, r.data
    go(hr, 'employee-changes', r.data, 'submit')
    ch = go(client_for('hr.head'), 'employee-changes', r.data, 'approve')
    assert ch['status'] == 'approved' and not ch['appliedAt']
    assert Employee.objects.get(pk=e['id']).basic_monthly == 26000  # not before its date
    assert svc.apply_due(today=fut) >= 1
    assert Employee.objects.get(pk=e['id']).basic_monthly == 29000
    ch = hr.get(f"/api/v1/employee-changes/{r.data['id']}").data
    assert ch['status'] == 'applied' and ch['previous'] == {'basic_monthly': '26000.00'}
    assert client_for('line.sky').get(f"/api/v1/employee-changes/{r.data['id']}").status_code == 404
    # employee may request a bank change on their own record, not a pay change
    me = client_for('emp.sky')
    ok = me.post('/api/v1/employee-changes', {'employeeId': e['id'], 'kind': 'bank', 'changes': {'bank_account': '40012345678', 'ifsc': 'HDFC0001234'},
                                              'reason': 'Salary account moved', 'effectiveDate': str(TODAY)}, format='json', **key())
    assert ok.status_code == 201, ok.data
    no = me.post('/api/v1/employee-changes', {'employeeId': e['id'], 'kind': 'pay', 'changes': {'basic_monthly': '90000'}, 'reason': 'x',
                                              'effectiveDate': str(TODAY)}, format='json', **key())
    assert no.status_code == 403
    badifsc = me.post('/api/v1/employee-changes', {'employeeId': e['id'], 'kind': 'bank', 'changes': {'ifsc': 'HDFC1234'}, 'reason': 'x',
                                                   'effectiveDate': str(TODAY)}, format='json', **key())
    assert badifsc.status_code == 422


def test_offboarding_waits_for_assets_and_closes_access_at_effective_date(client_for):
    from assets.tests.test_assets import asset, issue
    e = employee(client_for, login='eng.sky')
    item = issue(client_for, asset(client_for, tag='HR-TS-01'))
    hr = client_for('hr.admin')
    lwd = TODAY + timedelta(days=5)
    r = hr.post('/api/v1/employee-exits', {'employeeId': e['id'], 'exitType': 'resignation', 'resignationDate': str(TODAY - timedelta(days=20)),
                                           'effectiveDate': str(lwd), 'reason': 'Higher studies'}, format='json', **key())
    assert r.status_code == 201, r.data
    assert r.data['noticeShortfallDays'] == 5
    assert go(hr, 'employee-exits', r.data, 'submit', expect=409)['code'] == 'ASSETS_NOT_RETURNED'
    c = client_for('asset.sky')
    cur = c.get(f"/api/v1/asset-issues/{item['id']}").data
    rr = c.post(f"/api/v1/asset-issues/{item['id']}/return", {'expectedVersion': cur['version'], 'returnedOn': str(TODAY), 'conditionIn': 'good'}, format='json')
    assert rr.status_code == 200, rr.data
    go(hr, 'employee-exits', r.data, 'submit')
    go(client_for('pm.sky'), 'employee-exits', r.data, 'approve')  # reporting manager
    assert go(hr, 'employee-exits', r.data, 'approve', expect=403)  # maker cannot give the HR approval
    x = go(client_for('hr.head'), 'employee-exits', r.data, 'approve')
    assert x['status'] == 'approved'
    u = User.objects.get(username='eng.sky')
    assert Authz(u, on=lwd).roles() and not Authz(u, on=lwd + timedelta(days=1)).roles()  # access ends after the last working day
    assert Employee.objects.get(pk=e['id']).status == 'notice'
    svc.apply_due(today=lwd + timedelta(days=1))
    emp = Employee.objects.get(pk=e['id'])
    u.refresh_from_db()
    assert emp.status == 'separated' and emp.assignments.get(valid_to=lwd) and not u.is_active


def test_transfer_moves_access_at_effective_date_and_keeps_history(client_for):
    e = employee(client_for, login='eng.sky')
    hr = client_for('hr.admin')
    on = TODAY + timedelta(days=7)
    body = {'employeeId': e['id'], 'toProjectId': str(met().pk), 'toDepartment': 'execution', 'reason': 'Metro viaduct launching starts',
            'effectiveDate': str(on)}
    r = hr.post('/api/v1/employee-transfers', body, format='json', **key())
    assert r.status_code == 201, r.data
    clash = hr.post('/api/v1/employee-transfers', {**body, 'effectiveDate': str(on + timedelta(days=3))}, format='json', **key())
    assert clash.status_code == 409 and clash.data['code'] == 'OVERLAPPING_TRANSFER'
    go(hr, 'employee-transfers', r.data, 'submit')
    assert go(client_for('pm.met'), 'employee-transfers', r.data, 'approve', expect=403)  # receiving PM cannot release
    go(client_for('pm.sky'), 'employee-transfers', r.data, 'approve')  # releasing
    assert client_for('pm.met').get(f"/api/v1/employee-transfers/{r.data['id']}").status_code == 200
    go(client_for('pm.met'), 'employee-transfers', r.data, 'approve')  # receiving stage (action: receive)
    t = go(client_for('hr.head'), 'employee-transfers', r.data, 'approve')
    assert t['status'] == 'approved' and not t['appliedAt']
    u = User.objects.get(username='eng.sky')
    p_sky, p_met = sky(), met()
    before, after = Authz(u, on=on - timedelta(days=1)), Authz(u, on=on)
    assert before.check('dpr', 'view', entity_id=p_sky.entity_id, project_id=p_sky.pk).allowed
    assert not after.check('dpr', 'view', entity_id=p_sky.entity_id, project_id=p_sky.pk).allowed  # old site access ends
    assert after.check('dpr', 'view', entity_id=p_met.entity_id, project_id=p_met.pk).allowed
    svc.apply_due(today=on)
    emp = Employee.objects.get(pk=e['id'])
    hist = list(emp.assignments.order_by('valid_from'))
    assert emp.project_id == p_met.pk and len(hist) == 2
    assert hist[0].project_id == p_sky.pk and hist[0].valid_to == on - timedelta(days=1) and hist[1].project_id == p_met.pk


def test_recruitment_dedupe_interview_access_and_single_conversion(client_for):
    p = sky()
    line, hr = client_for('line.sky'), client_for('hr.admin')
    v = line.post('/api/v1/vacancies', {'entityId': str(p.entity_id), 'projectId': str(p.pk), 'title': 'Structural engineer — segment launching',
                                        'designation': 'Engineer (Structures)', 'department': 'execution', 'positions': 1, 'budgetCtc': '900000'},
                  format='json', **key())
    assert v.status_code == 201, v.data
    go(line, 'vacancies', v.data, 'submit')
    assert go(hr, 'vacancies', v.data, 'approve')['status'] == 'open'
    c = hr.post('/api/v1/candidates', {'vacancyId': v.data['id'], 'firstName': 'Anita', 'lastName': 'Rao', 'email': 'anita.rao@example.com',
                                       'mobile': '9811122233', 'experienceYears': '6', 'expectedCtc': '850000'}, format='json', **key())
    assert c.status_code == 201, c.data
    dup = hr.post('/api/v1/candidates', {'vacancyId': v.data['id'], 'firstName': 'Anita R', 'email': 'ANITA.RAO@example.com'}, format='json', **key())
    assert dup.status_code == 409 and dup.data['code'] == 'DUPLICATE_CANDIDATE'
    imp = hr.post('/api/v1/candidates/import', {'vacancyId': v.data['id'], 'csv': 'First name,Email,Mobile\nVikram,vikram@example.com,9822233344\n'
                                                                                 'Anita,anita.rao@example.com,\nVikram again,vikram@example.com,\n'}, format='json')
    assert imp.status_code == 200 and len(imp.data['created']) == 1 and len(imp.data['duplicates']) == 2
    cid = c.data['id']
    cur = hr.get(f'/api/v1/candidates/{cid}').data
    assert hr.post(f'/api/v1/candidates/{cid}/stage', {'expectedVersion': cur['version'], 'stage': 'screening'}, format='json').status_code == 200
    assert client_for('line.met').get(f'/api/v1/candidates/{cid}').status_code == 404
    r = hr.post(f'/api/v1/candidates/{cid}/rounds', {'name': 'Technical', 'scheduledAt': (svc.timezone.now() + timedelta(days=1)).isoformat(),
                                                    'interviewerId': uid('line.met')}, format='json')
    assert r.status_code == 201, r.data
    seen = client_for('line.met').get(f'/api/v1/candidates/{cid}')
    assert seen.status_code == 200 and 'expectedCtc' not in seen.data  # interviewer by assignment, no pay
    rid = seen.data['rounds'][0]['id']
    assert client_for('line.sky').post(f'/api/v1/candidates/{cid}/round-result', {'roundId': rid, 'result': 'selected', 'feedback': 'x'}, format='json').status_code in (403, 404)
    ok = client_for('line.met').post(f'/api/v1/candidates/{cid}/round-result', {'roundId': rid, 'result': 'selected', 'score': 8,
                                                                                'feedback': 'Strong on PSC box girders'}, format='json')
    assert ok.status_code == 200, ok.data
    cur = hr.get(f'/api/v1/candidates/{cid}').data
    up = hr.patch(f'/api/v1/candidates/{cid}', {'expectedVersion': cur['version'], 'offerDesignation': 'Engineer (Structures)', 'offerGrade': 'E2',
                                                'offerCtc': '880000', 'offerBasic': '30000', 'joiningDate': str(TODAY + timedelta(days=15))}, format='json')
    assert up.status_code == 200, up.data
    go(hr, 'candidates', up.data, 'submit')
    assert go(client_for('hr.head'), 'candidates', up.data, 'approve')['stage'] == 'offer'
    for st in ('offer_accepted', 'joined'):
        cur = hr.get(f'/api/v1/candidates/{cid}').data
        assert hr.post(f'/api/v1/candidates/{cid}/stage', {'expectedVersion': cur['version'], 'stage': st}, format='json').status_code == 200
    first = hr.post(f'/api/v1/candidates/{cid}/convert', {}, format='json')
    again = hr.post(f'/api/v1/candidates/{cid}/convert', {}, format='json')
    assert first.status_code == 201 and again.status_code == 200 and first.data['employee']['id'] == again.data['employee']['id']
    assert Employee.objects.filter(source_candidate_id=cid).count() == 1
    assert hr.get(f"/api/v1/vacancies/{v.data['id']}").data['status'] == 'filled'


def test_documents_verified_versioned_and_expiry(client_for):
    e = employee(client_for, login='operator.sky', designation='Crane operator')
    hr = client_for('hr.admin')
    no_date = hr.post('/api/v1/employee-documents', {'employeeId': e['id'], 'docType': 'crane_operator', 'docNumber': 'CO/MH/2291'}, format='json', **key())
    assert no_date.status_code == 422 and 'validTo' in no_date.data['fieldErrors']
    r = hr.post('/api/v1/employee-documents', {'employeeId': e['id'], 'docType': 'crane_operator', 'docNumber': 'CO/MH/2291', 'issuedOn': str(TODAY - timedelta(days=700)),
                                               'validTo': str(TODAY + timedelta(days=20))}, format='json', **key())
    assert r.status_code == 201, r.data
    assert go(hr, 'employee-documents', r.data, 'submit', expect=422)['code'] == 'EVIDENCE_REQUIRED'
    row = next(x for x in hr.get(f"/api/v1/employees/{e['id']}").data['documents'] if x['id'] == r.data['id'])
    assert row['files'] == 0 and row['editable']  # employee page flags documents still missing a scanned copy
    attach(hr, r.data, 'hr.employeedocument')
    row = next(x for x in hr.get(f"/api/v1/employees/{e['id']}").data['documents'] if x['id'] == r.data['id'])
    assert row['files'] == 1 and len(row['fileList']) == 1  # each file gets a View button
    assert hr.get(f"/api/v1/files/{row['fileList'][0]['id']}/download").status_code == 200
    go(hr, 'employee-documents', r.data, 'submit')
    d = go(client_for('hr.head'), 'employee-documents', r.data, 'approve')
    assert d['status'] == 'verified' and d['state'] == 'expiring' and d['siteLicence']
    exp = hr.get('/api/v1/employee-documents?expiring=1').data['items']
    assert [x['id'] for x in exp] == [d['id']]
    rev = hr.post('/api/v1/employee-documents', {'supersedesId': d['id'], 'docNumber': 'CO/MH/2291-R', 'issuedOn': str(TODAY), 'validTo': str(TODAY + timedelta(days=1000))},
                  format='json', **key())
    assert rev.status_code == 201 and rev.data['revision'] == 2
    attach(hr, rev.data, 'hr.employeedocument')
    go(hr, 'employee-documents', rev.data, 'submit')
    go(client_for('hr.head'), 'employee-documents', rev.data, 'approve')
    assert hr.get(f"/api/v1/employee-documents/{d['id']}").data['status'] == 'superseded'
    # the employee sees their own documents; another site's line manager does not
    mine = client_for('operator.sky').get('/api/v1/employee-documents').data['items']
    assert {x['id'] for x in mine} == {rev.data['id']}
    assert client_for('line.met').get(f"/api/v1/employee-documents/{rev.data['id']}").status_code == 404


def test_assistant_search_hr_respects_sections_and_self_scope(client_for):
    from assistant.tools import run
    mine = employee(client_for, login='emp.sky')
    employee(client_for, first='Meena', pan='ABCPM1234F', aadhaar=aadhaar('34567890123'), mobile='9876500001')
    me = run(User.objects.get(username='emp.sky'), 'search_hr', {'kind': 'employees'})
    assert [r['code'] for r in me] == [mine['code']] and me[0]['grossMonthlyINR'] == '55000.00' and me[0]['self']
    assert run(User.objects.get(username='line.sky'), 'search_hr', {'kind': 'employees'}) == []  # roster grant alone: not the company list
    boss = employee(client_for, login='line.sky', first='Ravi', pan='ABCPR1234F', aadhaar=aadhaar('45678901234'), mobile='9876500002', project=met())
    Employee.objects.filter(pk=mine['id']).update(supervisor_id=boss['id'])
    roster = run(User.objects.get(username='line.sky'), 'search_hr', {'kind': 'employees'})
    assert {r['code'] for r in roster} == {mine['code'], boss['code']} and all('grossMonthlyINR' not in r for r in roster if not r['self'])
    assert all('joined' not in r and 'grade' not in r for r in roster if not r['self'])
    assert run(User.objects.get(username='line.met'), 'search_hr', {'kind': 'employees'}) == []


def test_hr_creates_login_for_active_employee_only_inside_erp(client_for, mailoutbox):
    """No sign-up: a login exists only when HR (or an admin) creates it; it starts with a one-time temporary password shown to HR."""
    from iam.models import RoleAssignment
    e = employee(client_for, first='Suresh', officialEmail='suresh.kumar@apicon.example')
    hr = client_for('hr.admin')
    assert client_for('eng.sky').post(f"/api/v1/employees/{e['id']}/create-login", {'expectedVersion': e['version']}, format='json').status_code in (403, 404)
    r = hr.post(f"/api/v1/employees/{e['id']}/create-login", {'expectedVersion': e['version']}, format='json')
    assert r.status_code == 200, r.data
    u = User.objects.get(email='suresh.kumar@apicon.example')
    assert u.must_change_password and u.check_password(r.data['temporaryPassword']) and r.data['user']['id'] == str(u.pk)
    assert RoleAssignment.objects.filter(user=u, role_id='EMPLOYEE_SELF', is_revoked=False).exists()
    again = hr.post(f"/api/v1/employees/{e['id']}/create-login", {'expectedVersion': r.data['version']}, format='json')
    assert again.status_code == 409
    from rest_framework.test import APIClient
    assert APIClient().post('/api/v1/auth/login', {'email': u.email, 'password': ''}, format='json').status_code in (400, 401, 422)


def test_hr_admin_edits_details_of_active_employee_with_audit(client_for):
    """HR admin corrects an active employee in place (no draft); others cannot; sensitive values never land in the audit."""
    from core.models import AuditEvent
    e = employee(client_for, first='Ramesh')
    hr = client_for('hr.admin')
    assert e['status'] == 'active' and e['canCorrect']
    assert client_for('eng.sky').post(f"/api/v1/employees/{e['id']}/correct", {'expectedVersion': e['version'], 'designation': 'X'}, format='json').status_code in (403, 404)
    r = hr.post(f"/api/v1/employees/{e['id']}/correct", {'expectedVersion': e['version'], 'designation': 'Senior Site Engineer', 'dateOfJoining': '2024-04-01',
                                                         'bankAccount': '123456789012', 'reason': 'Joining date from appointment letter'}, format='json')
    assert r.status_code == 200, r.data
    assert r.data['designation'] == 'Senior Site Engineer' and str(r.data['dateOfJoining']) == '2024-04-01' and r.data['status'] == 'active'
    ev = AuditEvent.objects.filter(action='employee.correct').latest('at')
    assert ev.data['fields']['designation'][1] == 'Senior Site Engineer' and ev.data['fields']['bank_account'] is None and '123456789012' not in str(ev.data)
    stale = hr.post(f"/api/v1/employees/{e['id']}/correct", {'expectedVersion': e['version'], 'designation': 'Y'}, format='json')
    assert stale.status_code == 409


def test_hr_deletes_employee_and_bulk_delete_reports_blocked_rows(client_for):
    """⭐ HR removes wrong / duplicate / test employees completely; others cannot; a reason is required; the login is switched off."""
    from core.models import AuditEvent
    hr = client_for('hr.admin')
    a = employee(client_for, first='Delete'); b = employee(client_for, first='Bulk', aadhaar=aadhaar('34567890123'), pan='ABCPK9876F', uan='100200300999')
    assert a['canDelete'] if 'canDelete' in a else hr.get(f"/api/v1/employees/{a['id']}").data['canDelete']
    assert client_for('eng.sky').delete(f"/api/v1/employees/{a['id']}?reason=x").status_code in (403, 404)
    assert hr.delete(f"/api/v1/employees/{a['id']}").status_code in (400, 422)
    r = hr.delete(f"/api/v1/employees/{a['id']}?reason=Duplicate entry")
    assert r.status_code == 200, r.data
    assert not Employee.objects.filter(pk=a['id']).exists()
    assert AuditEvent.objects.filter(action='hr.employee_deleted', object_id=a['id']).exists()
    r = hr.post('/api/v1/employees/bulk-delete', {'ids': [b['id']], 'reason': 'Test data'}, format='json')
    assert r.status_code == 200 and r.data['deleted'] == 1 and not r.data['failed']


def test_salary_split_from_ctc_or_gross_and_qualification_fields(client_for):
    hr = client_for('hr.admin')
    x = hr.get('/api/v1/employees/salary-split?ctc=180000').data  # ₹15,000 / month CTC: ESI applies
    g = Decimal(x['grossMonthly'])
    assert g + Decimal(x['employerPf']) + Decimal(x['employerEsi']) == Decimal('15000.00') and x['esiApplicable'] and x['pfWageCeiling']
    assert Decimal(x['basicMonthly']) == (g / 2).quantize(Decimal('1')) and sum(Decimal(x[k]) for k in ('basicMonthly', 'hraMonthly', 'conveyanceMonthly', 'specialMonthly')) == g
    hi = hr.get('/api/v1/employees/salary-split?ctc=600000').data  # above ESI limit; PF capped at ₹15,000 basic
    assert not hi['esiApplicable'] and hi['employerPf'] == '1800.00' and Decimal(hi['grossMonthly']) == Decimal('48200.00')
    assert hr.get('/api/v1/employees/salary-split?gross=13730').data['ctcAnnual'] == '180000.00'  # current monthly salary → CTC
    assert hr.get('/api/v1/employees/salary-split?ctc=0').status_code == 422
    e = employee(client_for, qualification='B.E. Civil', qualificationYear=2016, emergencyName='Sita Kumar', emergencyRelation='Spouse', emergencyPhone='9876500009')
    d = hr.get(f"/api/v1/employees/{e['id']}").data
    assert (d['qualification'], d['qualificationYear'], d['emergencyRelation']) == ('B.E. Civil', 2016, 'Spouse')
    bad = employee(client_for, first='Old', pan='ABCPZ1234F', aadhaar=aadhaar('45678901234'), mobile='9876500002', qualificationYear=1900, expect=422, activate=False)
    assert 'qualificationYear' in bad['fieldErrors']


def test_job_profiles_suggest_grant_and_roadmap(client_for):
    """ORG-05: login with a job profile grants its roles; privileged ones only via an admin; roadmap reports live progress."""
    from iam.models import RoleAssignment
    hr = client_for('hr.admin')
    e = employee(client_for, first='Raju', designation='Site Engineer', officialEmail='raju.site@apicon.example')
    assert hr.get(f"/api/v1/employees/{e['id']}").data['suggestedProfile'] == 'site_engineer'
    r = hr.post(f"/api/v1/employees/{e['id']}/create-login", {'expectedVersion': e['version'], 'profile': 'site_engineer'}, format='json')
    assert r.status_code == 200, r.data
    u = User.objects.get(email='raju.site@apicon.example')
    assert set(RoleAssignment.objects.filter(user=u, is_revoked=False).values_list('role_id', flat=True)) >= {'SITE_ENGINEER', 'LABOUR_SUPERVISOR', 'EMPLOYEE_SELF'}
    # HR cannot hand out finance / HR approval rights alone
    m = employee(client_for, first='Neha', designation='HR Manager', officialEmail='neha.hr@apicon.example', pan='ABCPN1234F', aadhaar=aadhaar('56789012345'), mobile='9876500003')
    r2 = hr.post(f"/api/v1/employees/{m['id']}/create-login", {'expectedVersion': m['version'], 'profile': 'hr'}, format='json')
    assert r2.status_code == 200 and 'HR_ADMIN' in r2.data['access']['pending']
    hu = User.objects.get(email='neha.hr@apicon.example')
    assert not RoleAssignment.objects.filter(user=hu, role_id='HR_ADMIN').exists()
    assert hr.post(f"/api/v1/access/users/{hu.pk}/job-profile", {'profile': 'hr'}, format='json').status_code == 403
    admin = client_for('superadmin')
    g = admin.post(f"/api/v1/access/users/{hu.pk}/job-profile", {'profile': 'hr', 'entityId': m['entityId']}, format='json')
    assert g.status_code == 200 and 'HR_ADMIN' in g.data['granted']
    profiles = {p['key']: p for p in admin.get('/api/v1/access/job-profiles').data['items']}
    assert any(x['code'] == e['code'] and x['hasAccess'] for x in profiles['site_engineer']['people'])
    assert any(row['module'] == 'Projects' and row['create'] for row in profiles['site_engineer']['canDo'])
    rm = admin.get('/api/v1/access/roadmap').data
    assert len(rm['steps']) == 10 and next(s for s in rm['steps'] if s['key'] == 'employees')['done'] >= 2


def test_me_reports_job_profiles_for_module_home(client_for):
    """ORG-06: /me carries the login's job profiles so each module home shows that job's screens first."""
    from iam import job_profiles as jp
    assert jp.mine(['SITE_ENGINEER', 'LABOUR_SUPERVISOR', 'EMPLOYEE_SELF']) == ['site_engineer', 'supervisor']
    assert jp.mine(['EMPLOYEE_SELF']) == ['staff'] and jp.mine(['ORG_ADMIN', 'HR_ADMIN']) == ['admin']
    assert 'hr' in client_for('hr.admin').get('/api/v1/me').data['profiles']
    assert client_for('superadmin').get('/api/v1/me').data['profiles'] == ['admin']


def test_employee_login_filter_and_email_flag(seeded, client_for):
    """HR → Employees: filter by ERP login (has / none / no email) so HR can give logins or chase missing emails."""
    from hr.models import Employee
    hr = client_for('hr.admin')
    e = Employee.objects.filter(status='active', user__isnull=True).first()
    if e is None: return
    Employee.objects.filter(pk=e.pk).update(official_email='', personal_email='')
    rows = hr.get('/api/v1/employees?login=noemail&limit=200').data['items']
    assert any(r['id'] == str(e.pk) and r['hasEmail'] is False and r['user'] is None for r in rows)
    assert all(r['user'] is None for r in hr.get('/api/v1/employees?login=no&limit=200').data['items'])
    assert all(r['user'] for r in hr.get('/api/v1/employees?login=yes&limit=200').data['items'])


def test_roles_by_designation_override_and_apply(client_for):
    """ORG-07: admin sets the job profile per designation; new logins follow it; Apply gives existing logins their roles."""
    from iam.models import RoleAssignment
    hr, admin = client_for('hr.admin'), client_for('superadmin')
    e = employee(client_for, first='Tara', designation='Ticket Checker', officialEmail='tara.tc@apicon.example')
    rows = {r['key']: r for r in hr.get('/api/v1/access/designation-roles').data['items']}
    assert rows['ticket checker']['count'] == 1 and rows['ticket checker']['noLogin'] == 1
    assert hr.post('/api/v1/access/designation-roles', {'designation': 'Ticket Checker', 'profile': 'stores'}, format='json').status_code == 403
    assert admin.post('/api/v1/access/designation-roles', {'designation': ' ticket  CHECKER ', 'profile': 'stores'}, format='json').status_code == 200
    assert hr.get(f"/api/v1/employees/{e['id']}").data['suggestedProfile'] == 'stores'
    r = hr.post(f"/api/v1/employees/{e['id']}/create-login", {'expectedVersion': e['version'], 'profile': 'staff'}, format='json')
    assert r.status_code == 200, r.data
    u = User.objects.get(email='tara.tc@apicon.example')
    roles = lambda: set(RoleAssignment.objects.filter(RoleAssignment.active_q(), user=u).values_list('role_id', flat=True))
    assert 'STORE_KEEPER' not in roles()
    row = next(x for x in admin.get('/api/v1/access/designation-roles').data['items'] if x['key'] == 'ticket checker')
    assert row['overridden'] and row['needAccess'] == 1
    assert hr.post('/api/v1/access/designation-roles/apply', {}, format='json').status_code == 403
    a = admin.post('/api/v1/access/designation-roles/apply', {'designation': 'Ticket Checker'}, format='json')
    assert a.status_code == 200 and a.data['people'] == 1 and a.data['rolesGiven'] >= 1
    assert 'STORE_KEEPER' in roles()
    assert admin.post('/api/v1/access/designation-roles', {'designation': 'Ticket Checker', 'profile': ''}, format='json').data['items']
    from iam import job_profiles as jp
    assert (jp.auto('Assistant Structure Design Engineer'), jp.auto('Structure Design Engineer')) == ('design_assistant', 'design')
    assert 'STRUCTURAL_DESIGN_ENGINEER' not in jp.BY_KEY['design_assistant'][4]


def test_first_login_reminder_daily_until_sign_in(client_for, monkeypatch):
    """ORG-08: a new login that never signed in gets one reminder a day; none on Sunday, before 10 am, or after the first sign-in."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    from django.core import mail
    from iam.login_reminders import due_today, send_login_reminders
    hr = client_for('hr.admin')
    e = employee(client_for, first='Gita', designation='Store Keeper', officialEmail='gita.store@apicon.example')
    assert hr.post(f"/api/v1/employees/{e['id']}/create-login", {'expectedVersion': e['version'], 'profile': 'stores'}, format='json').status_code == 200
    u = User.objects.get(email='gita.store@apicon.example')
    ist = ZoneInfo('Asia/Kolkata')
    day = datetime(2027, 1, 6, 11, 0, tzinfo=ist)  # a Wednesday
    User.objects.filter(pk=u.pk).update(date_joined=day - timedelta(days=2))
    monkeypatch.setattr('notify.services.mailable_address', lambda a: True)  # test addresses are never mailed otherwise
    mail.outbox.clear()
    assert send_login_reminders(day.replace(hour=9)) == 0
    assert send_login_reminders(day) >= 1 and any('gita.store@apicon.example' in m.to for m in mail.outbox)
    n = len(mail.outbox)
    send_login_reminders(day + timedelta(hours=2)); assert not any('gita.store@apicon.example' in m.to for m in mail.outbox[n:])  # once a day
    send_login_reminders(datetime(2027, 1, 10, 11, 0, tzinfo=ist)); assert not any('gita.store@apicon.example' in m.to for m in mail.outbox[n:])  # Sunday
    User.objects.filter(pk=u.pk).update(last_login=day)
    send_login_reminders(day + timedelta(days=1)); assert not any('gita.store@apicon.example' in m.to for m in mail.outbox[n:])
    assert [due_today(d) for d in (0, 1, 14, 15, 17, 20, 45, 46)] == [False, True, True, False, True, True, False, False]
