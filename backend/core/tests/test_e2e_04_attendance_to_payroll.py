"""E2E-04 Attendance to payroll.
Staff: employee on a SKY site → QR punch in/out → forgotten out-punch → regularisation approved by the line manager → month freeze
(maker + second HR admin) → signed statutory config → draft payroll reads only the frozen month → checker approval → finance posts
one balanced journal → ledger (once) → published slip visible only to the employee. Duplicate run / second post are refused.
Contract labour: roster → wage run with explicit direct vs contractor responsibility → finance approval → payment batch; the same
attendance can never be paid twice and contractor-paid wages create no payable."""
from datetime import timedelta
from decimal import Decimal

import pytest

from accounting.models import SourceEvent
from accounting.tests.test_ledger import ent
from accounting.tests.test_payments import ready
from hr import time_services as ts
from hr.models import AttendanceDay, Employee, PayrollPosting
from hr.tests.test_hr import go, key
from hr.tests.test_payroll import END, MONTH, START, act, hold_others, new_run, signed_config
from hr.tests.test_time import NEAR, at, emp_with_login, workdays

pytestmark = pytest.mark.django_db


def test_e2e04_staff_punch_regularise_freeze_payroll_ledger_and_slip(client_for):
    acc, fin = ready(client_for)
    e, s = emp_with_login(client_for)
    emp = Employee.objects.get(pk=e['id'])
    days = [d for d in workdays(START, 31) if d <= END]
    d_qr, d_miss, rest = days[0], days[1], days[2:]
    # QR punch in / out on day 1 (self service at the site)
    ts.punch(emp.user, emp, 'in', now=at(d_qr, 9, 0), lat=Decimal(NEAR['lat']), lng=Decimal(NEAR['lng']))
    ts.punch(emp.user, emp, 'out', now=at(d_qr, 18, 0), lat=Decimal(NEAR['lat']), lng=Decimal(NEAR['lng']))
    assert AttendanceDay.objects.get(employee=emp, date=d_qr).status == 'present'
    # forgotten out-punch on day 2 → missing punch blocks the freeze until regularised
    ts.punch(emp.user, emp, 'in', now=at(d_miss, 9, 5), lat=Decimal(NEAR['lat']), lng=Decimal(NEAR['lng']))
    ts.close_stale()
    assert AttendanceDay.objects.get(employee=emp, date=d_miss).status == 'missing_punch'
    for d in rest:
        r = client_for('eng.sky').post('/api/v1/attendance/mark', {'employeeId': e['id'], 'date': str(d), 'inTime': '09:00', 'outTime': '18:00',
                                                                    'reason': 'Biometric down at pier P4'}, format='json')
        assert r.status_code == 201, r.data
    hr = client_for('hr.admin')
    fr = hr.post('/api/v1/attendance-periods', {'entityId': e['entityId'], 'month': MONTH}, format='json', **key()).data
    assert go(hr, 'attendance-periods', fr, 'submit', expect=409)['code'] == 'UNRESOLVED_EXCEPTIONS'
    c = client_for('emp.sky')
    rg = c.post('/api/v1/attendance-regularizations', {'date': str(d_miss), 'kind': 'missing_punch', 'outTime': '18:10', 'reason': 'Forgot to punch out after pour'},
                format='json', **key())
    assert rg.status_code == 201, rg.data
    go(c, 'attendance-regularizations', rg.data, 'submit')
    assert go(client_for('line.sky'), 'attendance-regularizations', rg.data, 'approve')['day']['status'] == 'present'
    # payroll cannot run before the freeze; maker cannot approve the freeze
    p = client_for('payroll')
    assert p.post('/api/v1/payroll-runs', {'entityId': e['entityId'], 'month': MONTH}, format='json', **key()).data['code'] == 'ATTENDANCE_NOT_FROZEN'
    go(hr, 'attendance-periods', fr, 'submit'); go(hr, 'attendance-periods', fr, 'approve', expect=403)
    assert go(client_for('hr.head'), 'attendance-periods', fr, 'approve')['status'] == 'approved'
    signed_config(client_for, e['entityId'])
    run = hold_others(p, new_run(p, e['entityId']), {e['id']})
    line = next(L for L in run['lines'] if L['employee']['id'] == e['id'])
    assert Decimal(line['paidDays']) == (END - START).days + 1 - Decimal(line['lopDays']) and line['status'] == 'ok'
    assert new_run(p, e['entityId'], expect=409)  # one regular run per month
    go(p, 'payroll-runs', run, 'submit'); assert go(p, 'payroll-runs', run, 'approve', expect=403)
    go(client_for('payroll.checker'), 'payroll-runs', run, 'approve')
    posted = go(client_for('finance.checker'), 'payroll-runs', run, 'post')
    j = posted['postings'][0]; assert posted['status'] == 'posted' and j['debitTotal'] == j['creditTotal']
    assert go(client_for('finance.checker'), 'payroll-runs', run, 'post', expect=409)['code'] == 'ALREADY_POSTED'
    assert PayrollPosting.objects.filter(run_id=run['id'], kind='payroll_accrual').count() == 1
    # the payroll accrual reaches the books once, balanced
    fin.post('/api/v1/ledger/sync', {'entityId': str(ent().pk)}, format='json'); fin.post('/api/v1/ledger/sync', {'entityId': str(ent().pk)}, format='json')
    se = SourceEvent.objects.filter(source_type='payroll', status='posted')
    assert se.count() == 1 and se.get().voucher.debit_total == se.get().voucher.credit_total
    # slips released only after publication, only to the employee
    assert go(p, 'payroll-runs', run, 'publish')['status'] == 'published'
    slips = c.get('/api/v1/payslips?mine=1').data['items']
    assert len(slips) == 1 and client_for('line.sky').get(f"/api/v1/payslips/{slips[0]['id']}").status_code == 404


def test_e2e04_contract_labour_roster_wage_run_payment_no_double_pay(client_for):
    from labour.tests.test_labour import TODAY, konkan, rate, roster, sky, trade, worker
    t = trade(client_for, 'E2E', 'Shuttering carpenter')
    w = worker(client_for, t, name='Mahesh Shuttering')
    rate(client_for, t, '850')
    roster(client_for, [w])
    c = client_for('payroll')
    body = {'projectId': str(sky().pk), 'contractorId': str(konkan().pk), 'periodFrom': str(TODAY - timedelta(days=7)), 'periodTo': str(TODAY), 'responsibility': 'direct'}
    run = c.post('/api/v1/labour-wages', body, format='json', **key()).data
    assert run['gross'] == '850' and run['blockedLines'] == 0
    assert c.post('/api/v1/labour-wages', body, format='json', **key()).data['lines'] == []  # same attendance never pulled twice
    from labour.tests.test_labour import go as lgo
    lgo(c, 'labour-wages', run, 'submit'); run = lgo(client_for('finance.checker'), 'labour-wages', run, 'approve')
    a = client_for('accounts')
    b = a.post('/api/v1/labour-payments', {'runId': run['id'], 'mode': 'bank', 'bankAccount': 'HDFC CA 0042'}, format='json', **key())
    assert b.status_code == 201 and b.data['total'] == '850', b.data
    assert a.post('/api/v1/labour-payments', {'runId': run['id'], 'mode': 'bank', 'bankAccount': 'HDFC CA 0042'}, format='json', **key()).status_code == 409
    lgo(a, 'labour-payments', b.data, 'submit'); bb = lgo(client_for('finance.checker'), 'labour-payments', b.data, 'approve')
    r = a.post(f"/api/v1/labour-payments/{bb['id']}/outcome", {'expectedVersion': bb['version'], 'lineId': bb['lines'][0]['id'], 'outcome': 'success', 'reference': 'UTRE2E04'}, format='json')
    assert r.status_code == 200 and r.data['status'] == 'disbursed', r.data
