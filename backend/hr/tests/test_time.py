"""HR-10 / 11 / 13 acceptance: repeated check-in returns the existing punch; denied / outside location follows policy; old-site punches
refused after transfer; supervisor fallback is an exception; missing punches block the monthly freeze until regularised; a frozen month
refuses changes. Leave reserves balance, releases on rejection, blocks overlaps, routes insufficient balance by policy (block · LOP ·
HR approval) and writes attendance. Overtime is checked against attendance, capped, and one hour cannot be paid and credited twice;
comp-off credits expire."""
from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest

from core.models import Site
from core.services import business_date
from hr import time_services as ts
from hr.models import AttendanceDay, Employee, LeaveLedger, LeaveType, TimePolicy
from hr.tests.test_hr import attach, employee, go, key, met, sky

pytestmark = pytest.mark.django_db
TODAY = business_date()


def at(d, hh, mm=0): return datetime.combine(d, time(hh, mm), tzinfo=ts.IST)


def workdays(start, n, step=1):
    """n working days (not Sunday, not a national holiday) from start."""
    out, d = [], start
    while len(out) < n:
        if d.weekday() != 6 and (d.month, d.day) not in {(1, 26), (8, 15), (10, 2)}: out.append(d)
        d += timedelta(days=step)
    return out


def site_with_coords(project):
    s = Site.objects.filter(project=project).first()
    s.latitude, s.longitude, s.geofence_m = Decimal('19.076000'), Decimal('72.877700'), 300
    s.save()
    return s


def emp_with_login(client_for, login='emp.sky', project=None):
    p = project or sky()
    s = site_with_coords(p)
    e = employee(client_for, login=login, project=p, siteId=str(s.pk))
    ts.ensure_defaults(Employee.objects.get(pk=e['id']).entity)
    return e, s


NEAR = {'lat': '19.076500', 'lng': '72.877900'}
FAR = {'lat': '19.200000', 'lng': '72.990000'}


def test_punch_repeat_geofence_qr_and_site_scope(client_for):
    e, s = emp_with_login(client_for)
    c = client_for('emp.sky')
    pol = TimePolicy.objects.get(entity_id=e['entityId'])
    first = c.post('/api/v1/attendance/punch', {'kind': 'in', **FAR}, format='json')
    assert first.status_code == 201, first.data
    assert first.data['punch']['inLocation'] == 'outside' and any(x['code'] == 'outside_geofence' for x in first.data['day']['exceptions'])
    again = c.post('/api/v1/attendance/punch', {'kind': 'in', **NEAR}, format='json')  # acceptance: repeated check-in → same punch
    assert again.status_code == 200 and again.data['repeated'] and again.data['punch']['id'] == first.data['punch']['id']
    assert c.post('/api/v1/attendance/punch', {'kind': 'out', **NEAR}, format='json').status_code == 201
    assert c.post('/api/v1/attendance/punch', {'kind': 'out', **NEAR}, format='json').data['repeated']  # double tap on out
    pol.geofence_mode = 'block'; pol.save()
    assert c.post('/api/v1/attendance/punch', {'kind': 'in'}, format='json').data['code'] == 'LOCATION_REQUIRED'
    assert c.post('/api/v1/attendance/punch', {'kind': 'in', **FAR}, format='json').data['code'] == 'OUTSIDE_GEOFENCE'
    other = Site.objects.filter(project=met()).first()
    assert c.post('/api/v1/attendance/punch', {'kind': 'in', 'siteId': str(other.pk), **NEAR}, format='json').data['code'] == 'SITE_NOT_ASSIGNED'
    pol.web_punch_allowed = False; pol.save()
    assert c.post('/api/v1/attendance/punch', {'kind': 'in', **NEAR}, format='json').data['code'] == 'QR_REQUIRED'
    via_qr = c.post('/api/v1/attendance/punch', {'kind': 'in', 'qr': 'APICON-MAIN', **NEAR}, format='json')
    assert via_qr.status_code == 201 and via_qr.data['punch']['source'] == 'qr' and via_qr.data['punch']['inLocation'] == 'ok'
    me = c.get('/api/v1/attendance/me').data
    assert me['openPunch']['id'] == via_qr.data['punch']['id'] and me['site']['code'] == s.code
    # team view: the SKY line manager sees the employee; the MET line manager does not; payroll can view but not mark
    assert any(x['employee']['id'] == e['id'] for x in client_for('line.sky').get('/api/v1/attendance/team').data['items'])
    assert not any(x['employee']['id'] == e['id'] for x in client_for('line.met').get('/api/v1/attendance/team').data['items'])
    day_id = via_qr.data['day']['id']
    assert client_for('line.met').get(f'/api/v1/attendance/{day_id}').status_code == 404
    assert client_for('payroll.checker').get(f'/api/v1/attendance/{day_id}').status_code == 200
    gone = client_for('payroll.checker').post('/api/v1/attendance/mark', {'employeeId': e['id'], 'date': str(TODAY - timedelta(days=1)), 'inTime': '09:00',
                                                                          'outTime': '18:00', 'reason': 'no phone'}, format='json')
    assert gone.status_code == 403


def test_missing_punch_blocks_freeze_until_regularised_and_frozen_month_is_locked(client_for):
    e, s = emp_with_login(client_for)
    emp = Employee.objects.get(pk=e['id'])
    start, end = ts.month_bounds(TODAY.replace(day=1) - timedelta(days=1))
    d1, d2, d3 = workdays(start + timedelta(days=2), 3)
    # supervisor fallback (no phone on site) — recorded as an exception; another project's manager cannot mark
    body = {'employeeId': e['id'], 'date': str(d1), 'inTime': '09:00', 'outTime': '18:00', 'reason': 'Phone not working at pier P4'}
    assert client_for('line.met').post('/api/v1/attendance/mark', body, format='json').status_code in (403, 422)
    marked = client_for('eng.sky').post('/api/v1/attendance/mark', body, format='json')
    assert marked.status_code == 201, marked.data
    assert marked.data['status'] == 'present' and any(x['code'] == 'supervisor_marked' for x in marked.data['exceptions'])
    # forgotten out-punch on d2 (late check-in)
    p, _ = ts.punch(emp.user, emp, 'in', now=at(d2, 9, 40), lat=Decimal(NEAR['lat']), lng=Decimal(NEAR['lng']))
    ts.close_stale()
    assert AttendanceDay.objects.get(employee=emp, date=d2).status == 'missing_punch'
    hr = client_for('hr.admin')
    fr = hr.post('/api/v1/attendance-periods', {'entityId': e['entityId'], 'month': f'{start:%Y-%m}'}, format='json', **key())
    assert fr.status_code == 201, fr.data
    blocked = go(hr, 'attendance-periods', fr.data, 'submit', expect=409)
    assert blocked['code'] == 'UNRESOLVED_EXCEPTIONS' and e['code'] in blocked['message']
    # employee regularises; the SKY line manager reviews
    c = client_for('emp.sky')
    r = c.post('/api/v1/attendance-regularizations', {'date': str(d2), 'kind': 'missing_punch', 'outTime': '19:30', 'reason': 'Left with the pour team, forgot to punch'},
               format='json', **key())
    assert r.status_code == 201, r.data
    go(c, 'attendance-regularizations', r.data, 'submit')
    assert 'approve' not in c.get(f"/api/v1/attendance-regularizations/{r.data['id']}").data['permittedTransitions']
    done = go(client_for('line.sky'), 'attendance-regularizations', r.data, 'approve')
    assert done['status'] == 'approved' and done['day']['status'] == 'present' and done['day']['extraMinutes'] == 590 - 480
    assert any(x['code'] == 'late' for x in done['day']['exceptions'])
    # freeze: maker cannot approve, second HR admin does; the frozen month then refuses changes
    go(hr, 'attendance-periods', fr.data, 'submit')
    late = c.post('/api/v1/attendance-regularizations', {'date': str(d3), 'kind': 'on_duty', 'inTime': '09:00', 'outTime': '17:00', 'reason': 'Site visit'},
                  format='json', **key())
    assert late.status_code == 409 and late.data['code'] == 'PERIOD_LOCKED'
    go(hr, 'attendance-periods', fr.data, 'approve', expect=403)
    frozen = go(client_for('hr.head'), 'attendance-periods', fr.data, 'approve')
    assert frozen['status'] == 'approved' and frozen['lockedAt']
    line = next(L for L in frozen['lines'] if L['code'] == e['code'])
    assert Decimal(line['present']) == 2 and Decimal(line['lopDays']) > 0 and 'SKY' in line['projects']
    assert AttendanceDay.objects.filter(employee=emp, date=d1, period_id=fr.data['id']).exists()
    again = client_for('eng.sky').post('/api/v1/attendance/mark', {**body, 'date': str(d3)}, format='json')
    assert again.status_code == 409 and again.data['code'] == 'PERIOD_LOCKED'
    assert hr.post('/api/v1/attendance-periods', {'entityId': e['entityId'], 'month': f'{start:%Y-%m}'}, format='json', **key()).data['code'] == 'DUPLICATE'


def leave(c, body, expect=201):
    r = c.post('/api/v1/leave-requests', body, format='json', **key())
    assert r.status_code == expect, r.data
    return r.data


def lt_id(entity_id, code): return str(LeaveType.objects.get(entity_id=entity_id, code=code).pk)
def avail(c, code): return Decimal(next(b for b in c.get('/api/v1/leave-balances').data['balances'] if b['code'] == code)['available'])


def test_leave_reserve_release_overlap_policy_routing_and_attendance(client_for):
    e, _ = emp_with_login(client_for)
    c, mgr, hr = client_for('emp.sky'), client_for('line.sky'), client_for('hr.head')
    ent = e['entityId']
    assert avail(c, 'CL') == 8
    days = workdays(TODAY + timedelta(days=7), 12)
    # sandwich: CL skips the weekly off inside the interval, EL counts it
    sat = next(d for d in (TODAY + timedelta(days=i) for i in range(8, 20)) if d.weekday() == 5)
    pv = c.post('/api/v1/leave-requests/preview', {'leaveTypeId': lt_id(ent, 'CL'), 'fromDate': str(sat), 'toDate': str(sat + timedelta(days=2))}, format='json').data
    assert pv['units'] == '2.0' or Decimal(pv['units']) == 2
    pv = c.post('/api/v1/leave-requests/preview', {'leaveTypeId': lt_id(ent, 'EL'), 'fromDate': str(sat), 'toDate': str(sat + timedelta(days=2))}, format='json').data
    assert Decimal(pv['units']) == 3
    # reserve on submit, release on rejection
    a = leave(c, {'leaveTypeId': lt_id(ent, 'CL'), 'fromDate': str(days[0]), 'toDate': str(days[0]), 'reason': 'Family function'})
    go(c, 'leave-requests', a, 'submit')
    assert avail(c, 'CL') == 7
    clash = leave(c, {'leaveTypeId': lt_id(ent, 'CL'), 'fromDate': str(days[0]), 'toDate': str(days[0]), 'fromSession': 'second_half', 'reason': 'Again'})
    assert go(c, 'leave-requests', clash, 'submit', expect=409)['code'] == 'LEAVE_OVERLAP'
    go(mgr, 'leave-requests', a, 'reject', note='Pier P4 pour that day')
    assert avail(c, 'CL') == 8
    # block policy: CL beyond balance
    LeaveLedger.objects.create(org_id=Employee.objects.get(pk=e['id']).org_id, entity_id=ent, employee_id=e['id'], leave_type_id=lt_id(ent, 'CL'), kind='adjust',
                               units=Decimal('-7'), on_date=TODAY, note='test')
    b = leave(c, {'leaveTypeId': lt_id(ent, 'CL'), 'fromDate': str(days[1]), 'toDate': str(days[2]), 'reason': 'Travel'})
    assert go(c, 'leave-requests', b, 'submit', expect=409)['code'] == 'INSUFFICIENT_BALANCE'
    # LOP policy: SL beyond balance → excess unpaid; > 2 days needs a medical certificate
    sl = leave(c, {'leaveTypeId': lt_id(ent, 'SL'), 'fromDate': str(days[3]), 'toDate': str(days[11]), 'reason': 'Dengue'})
    assert Decimal(sl['lopUnits']) > 0 and Decimal(sl['units']) == 7
    assert go(c, 'leave-requests', sl, 'submit', expect=422)['code'] == 'EVIDENCE_REQUIRED'
    attach(c, sl, 'hr.leaverequest')
    go(c, 'leave-requests', sl, 'submit')
    ok = go(mgr, 'leave-requests', sl, 'approve')
    assert ok['status'] == 'approved' and avail(c, 'SL') == 0
    last = AttendanceDay.objects.get(employee_id=e['id'], date=days[11])
    first = AttendanceDay.objects.get(employee_id=e['id'], date=days[3])
    assert first.leave_code == 'SL' and first.leave_paid and last.leave_code == 'LOP' and not last.leave_paid
    # HR policy: EL beyond balance needs the extra HR stage
    el_avail = avail(c, 'EL')
    far = workdays(TODAY + timedelta(days=60), int(el_avail) + 2)
    el = leave(c, {'leaveTypeId': lt_id(ent, 'EL'), 'fromDate': str(far[0]), 'toDate': str(far[-1]), 'reason': 'Native place'})
    assert Decimal(el['shortfall']) > 0
    go(c, 'leave-requests', el, 'submit')
    assert go(mgr, 'leave-requests', el, 'approve')['status'] == 'in_review'
    assert go(hr, 'leave-requests', el, 'approve')['status'] == 'approved'
    assert avail(c, 'EL') < 0
    # withdrawal reverses the consumption and clears attendance
    wd = go(c, 'leave-requests', sl, 'withdraw', note='Recovered early')
    assert wd['status'] == 'withdrawn' and avail(c, 'SL') == 7
    assert AttendanceDay.objects.get(employee_id=e['id'], date=days[3]).leave_units == 0


def test_overtime_against_attendance_caps_no_double_credit_and_comp_off_expiry(client_for):
    e, _ = emp_with_login(client_for)
    emp = Employee.objects.get(pk=e['id'])
    d = workdays(TODAY - timedelta(days=2), 1, step=-1)[0]
    ts.punch(emp.user, emp, 'in', now=at(d, 8, 0))
    ts.punch(emp.user, emp, 'out', now=at(d, 20, 0))
    c = client_for('emp.sky')
    el = c.get(f'/api/v1/overtime-claims/eligible?date={d}').data
    assert el['eligibleMinutes'] == 720 - 480
    eng = client_for('eng.sky')
    base = {'employeeId': e['id'], 'workDate': str(d), 'workDone': 'Deck slab pour P4–P5 continued till 8 pm'}
    double = eng.post('/api/v1/overtime-claims', {**base, 'compensation': 'split', 'payMinutes': 240, 'creditMinutes': 60}, format='json', **key())
    assert double.status_code == 409 and double.data['code'] == 'DOUBLE_COMPENSATION'  # one hour cannot be paid and credited
    pol = TimePolicy.objects.get(entity_id=emp.entity_id); pol.ot_daily_cap_minutes = 120; pol.save()
    capped = eng.post('/api/v1/overtime-claims', {**base, 'compensation': 'pay', 'payMinutes': 180}, format='json', **key())
    assert capped.status_code == 409 and capped.data['code'] == 'OT_CAP_EXCEEDED'
    pol.ot_daily_cap_minutes = 240; pol.save()
    nothing = eng.post('/api/v1/overtime-claims', {**base, 'workDate': str(workdays(d - timedelta(days=1), 1, step=-1)[0]), 'compensation': 'pay', 'payMinutes': 60},
                       format='json', **key())
    assert nothing.status_code == 409 and nothing.data['code'] == 'NO_OVERTIME'
    claim = eng.post('/api/v1/overtime-claims', {**base, 'compensation': 'comp_off', 'creditMinutes': 240}, format='json', **key())
    assert claim.status_code == 201, claim.data
    assert claim.data['creditUnits'] == '0.5'
    assert eng.post('/api/v1/overtime-claims', {**base, 'compensation': 'pay', 'payMinutes': 60}, format='json', **key()).data['code'] == 'DUPLICATE'
    go(eng, 'overtime-claims', claim.data, 'submit')
    go(eng, 'overtime-claims', claim.data, 'approve', expect=403)  # maker is not the approver
    assert go(client_for('pm.sky'), 'overtime-claims', claim.data, 'approve')['status'] == 'in_review'
    done = go(client_for('hr.head'), 'overtime-claims', claim.data, 'approve')
    assert done['status'] == 'approved'
    assert avail(c, 'CO') == Decimal('0.5')
    credit = LeaveLedger.objects.get(employee=emp, kind='credit')
    assert credit.expires_on == d + timedelta(days=90) and credit.period_key == f"OTC:{claim.data['id']}"
    # unused comp-off lapses after expiry
    co = LeaveType.objects.get(entity_id=emp.entity_id, code='CO')
    assert ts.balance(emp, co, today=credit.expires_on + timedelta(days=1)) == 0
    assert LeaveLedger.objects.filter(employee=emp, kind='lapse', leave_type=co).count() == 1


def test_assistant_search_hr_time_is_scoped(client_for):
    from assistant.tools import run
    from iam.models import User
    e, _ = emp_with_login(client_for)
    emp = Employee.objects.get(pk=e['id'])
    d = workdays(TODAY - timedelta(days=3), 1, step=-1)[0]
    ts.punch(emp.user, emp, 'in', now=at(d, 9, 30))
    ts.punch(emp.user, emp, 'out', now=at(d, 19, 0))
    me = run(emp.user, 'search_hr_time', {'kind': 'attendance', 'me': True, 'date': str(d)})
    assert len(me) == 1 and me[0]['status'] == 'present' and me[0]['beyondShiftMinutes'] == 90 and 'late' in me[0]['exceptions']
    bal = run(emp.user, 'search_hr_time', {'kind': 'balances', 'me': True})
    assert any(b['code'] == 'CL' and b['available'] == '8.0' or b['code'] == 'CL' and float(b['available']) == 8 for b in bal['balances'])
    assert run(User.objects.get(username='line.sky'), 'search_hr_time', {'kind': 'attendance', 'date': str(d)})
    assert run(User.objects.get(username='line.met'), 'search_hr_time', {'kind': 'attendance', 'date': str(d)}) == []
    assert run(User.objects.get(username='line.met'), 'search_hr_time', {'kind': 'balances', 'employeeCode': e['code']}).get('error')


def test_draft_hr_record_can_be_deleted_by_maker_only_until_submitted(client_for):
    """⭐ HR CRUD: a draft leave request is deleted by its maker; others cannot; a submitted one cannot be deleted."""
    e, _ = emp_with_login(client_for)
    c = client_for('emp.sky'); ent = e['entityId']
    days = workdays(TODAY + timedelta(days=7), 6)
    a = leave(c, {'leaveTypeId': lt_id(ent, 'CL'), 'fromDate': str(days[0]), 'toDate': str(days[0]), 'reason': 'Draft to delete'})
    assert a['canDelete']
    assert client_for('line.sky').delete(f"/api/v1/leave-requests/{a['id']}").status_code in (403, 404, 409)
    assert c.delete(f"/api/v1/leave-requests/{a['id']}").status_code == 204
    assert c.get(f"/api/v1/leave-requests/{a['id']}").status_code == 404
    b = leave(c, {'leaveTypeId': lt_id(ent, 'CL'), 'fromDate': str(days[1]), 'toDate': str(days[1]), 'reason': 'Submitted'})
    go(c, 'leave-requests', b, 'submit')
    assert c.delete(f"/api/v1/leave-requests/{b['id']}").status_code == 409


def test_leave_is_applied_only_for_yourself_unless_hr(client_for):
    e, _ = emp_with_login(client_for)
    c, mgr, hr = client_for('emp.sky'), client_for('line.sky'), client_for('hr.head')
    ent = e['entityId']
    d = str(workdays(TODAY + timedelta(days=9), 1)[0])
    body = {'leaveTypeId': lt_id(ent, 'CL'), 'fromDate': d, 'toDate': d, 'reason': 'Personal', 'employeeId': e['id']}
    assert not c.get('/api/v1/leave-requests/choices').data['canApplyForOthers']
    other = Employee.objects.get(pk=e['id'])
    other.pk, other.user, other.code = None, None, other.code + 'X'
    for f in ('email', 'official_email', 'mobile', 'pan', 'aadhaar_last4', 'aadhaar_hash', 'pan_hash', 'uan', 'esic_no'):
        if hasattr(other, f): setattr(other, f, '')
    other.save()
    rr = mgr.post('/api/v1/leave-requests', {**body, 'employeeId': str(other.pk)}, format='json', **key())
    assert rr.status_code in (403, 404), rr.data
    rr = c.post('/api/v1/leave-requests', {**body, 'employeeId': str(other.pk)}, format='json', **key())
    assert rr.status_code in (403, 404, 422), rr.data  # out of scope or not self
    assert leave(c, body)['employee']['id'] == e['id']  # own leave, own id given
    assert hr.get('/api/v1/leave-requests/choices').data['canApplyForOthers']
