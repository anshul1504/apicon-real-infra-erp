"""HR-05 / 08 / 12 acceptance: statutory rules need payroll sign-off and their absence (or a missing PF / ESI identifier) blocks
finalisation; payroll reads only a frozen attendance month; PF on the ₹15,000 ceiling, EPS / EPF split, ESI rounded up, PT by slab;
loan recovery is capped by the balance and the deduction limit and pauses only through an approved revision; re-running the same
locked payroll can never produce a second journal; reversal and supplementary runs handle corrections after posting."""
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

import pytest

from core.services import business_date
from hr import payroll_services as ps
from hr import time_services as ts
from hr.models import Employee, EmployeeLoan, PayrollLine, PayrollPosting, PayrollRun
from hr.tests.test_hr import aadhaar, employee, go, key, sky
from hr.tests.test_time import emp_with_login, workdays

pytestmark = pytest.mark.django_db
TODAY = business_date()
START, END = ts.month_bounds(TODAY.replace(day=1) - timedelta(days=1))
MONTH = f'{START:%Y-%m}'


def r(v): return Decimal(v).quantize(Decimal('1'), rounding=ROUND_HALF_UP)


def freeze_last_month(client_for, e, skip=2):
    """Site engineer marks every working day except `skip`; HR freezes the month (maker + second HR admin)."""
    days = [d for d in workdays(START, 31) if d <= END]
    for d in days[skip:]:
        res = client_for('eng.sky').post('/api/v1/attendance/mark', {'employeeId': e['id'], 'date': str(d), 'inTime': '09:00', 'outTime': '18:00',
                                                                      'reason': 'Biometric down at pier P4'}, format='json')
        assert res.status_code == 201, res.data
    hr = client_for('hr.admin')
    fr = hr.post('/api/v1/attendance-periods', {'entityId': e['entityId'], 'month': MONTH}, format='json', **key())
    assert fr.status_code == 201, fr.data
    go(hr, 'attendance-periods', fr.data, 'submit')
    assert go(client_for('hr.head'), 'attendance-periods', fr.data, 'approve')['status'] == 'approved'
    return len(days) - skip


def signed_config(client_for, entity_id, **extra):
    c = client_for('payroll')
    res = c.post('/api/v1/payroll-configs', {'entityId': entity_id, 'effectiveDate': str(START.replace(month=1) if START.month > 1 else START), **extra},
                 format='json', **key())
    assert res.status_code == 201, res.data
    go(c, 'payroll-configs', res.data, 'submit')
    go(c, 'payroll-configs', res.data, 'approve', expect=403)  # statutory configuration requires payroll-checker sign-off
    assert go(client_for('payroll.checker'), 'payroll-configs', res.data, 'approve')['status'] == 'approved'
    return res.data


def new_run(c, entity_id, kind='regular', expect=201):
    res = c.post('/api/v1/payroll-runs', {'entityId': entity_id, 'month': MONTH, 'kind': kind}, format='json', **key())
    assert res.status_code == expect, res.data
    return res.data


def act(c, run, path, body, expect=200):
    cur = c.get(f"/api/v1/payroll-runs/{run['id']}").data
    res = c.post(f"/api/v1/payroll-runs/{run['id']}/{path}", {'expectedVersion': cur['version'], **body}, format='json')
    assert res.status_code == expect, res.data
    return res.data


def line_of(run, emp_id): return next(L for L in run['lines'] if L['employee']['id'] == emp_id)


def hold_others(c, run, keep):
    for L in run['lines']:
        if L['employee']['id'] not in keep and L['status'] != 'hold': run = act(c, run, 'hold', {'employeeId': L['employee']['id'], 'reason': 'Not in this test'})
    return run


def test_statutory_rules_and_missing_identifiers_block_finalisation_pf_esi_pt(client_for):
    e, _ = emp_with_login(client_for)
    low = employee(client_for, first='Sunil', pan='ABCPS5678G', aadhaar=aadhaar('34567890123'), mobile='9876500000', uan='100200300411',
                   basicMonthly='10000', hraMonthly='3000', specialMonthly='2000', ctcAnnual='180000', esiApplicable=True, esicNo='1234567890')
    Employee.objects.filter(pk=low['id']).update(uan='', esic_no='')  # legacy import without identifiers
    p = client_for('payroll')
    assert p.post('/api/v1/payroll-runs', {'entityId': e['entityId'], 'month': MONTH}, format='json', **key()).data['code'] == 'ATTENDANCE_NOT_FROZEN'
    paid = freeze_last_month(client_for, e)
    run = new_run(p, e['entityId'])
    assert any('statutory' in b for b in run['blockers'])
    assert go(p, 'payroll-runs', run, 'submit', expect=409)['code'] == 'PAYROLL_BLOCKED'
    signed_config(client_for, e['entityId'])
    run = act(p, run, 'refresh', {})
    run = hold_others(p, run, {e['id'], low['id']})
    bad = line_of(run, low['id'])
    assert bad['status'] == 'exception' and {'UAN_MISSING', 'ESIC_MISSING'} <= {x['code'] for x in bad['exceptions']}
    assert go(p, 'payroll-runs', run, 'submit', expect=409)['code'] == 'PAYROLL_BLOCKED'
    Employee.objects.filter(pk=low['id']).update(uan='100200300411', esic_no='1234567890')
    run = act(p, run, 'refresh', {})
    assert line_of(run, low['id'])['status'] == 'ok'
    L = p.get(f"/api/v1/payroll-runs/{run['id']}/lines/{line_of(run, e['id'])['id']}").data
    md = (END - START).days + 1
    assert Decimal(L['lopDays']) == 2 and Decimal(L['paidDays']) == md - 2
    basic = r(Decimal('26000') * (md - 2) / md)
    amt = {x['code']: Decimal(x['amount']) for x in L['earningLines'] + L['deductionLines'] + L['employerLines']}
    assert amt['basic'] == basic and Decimal(L['pfWages']) == 15000  # PF on the ₹15,000 ceiling
    assert amt['pf'] == 1800 and amt['eps'] == 1250 and amt['pf_er'] == 550 and amt['edli'] == 75
    assert amt['pt'] == (300 if START.month == 2 else 200) and 'esi' not in amt
    assert L['rates']['basic'] == '26000.00' and L['rates']['calcVersion'] == 'payroll-v1'
    lo = p.get(f"/api/v1/payroll-runs/{run['id']}/lines/{line_of(run, low['id'])['id']}").data
    la = {x['code']: Decimal(x['amount']) for x in lo['earningLines'] + lo['deductionLines'] + lo['employerLines']}
    w = Decimal(lo['esiWages'])
    assert w > 0 and la['esi'] == (w * Decimal('0.75') / 100).to_integral_value(rounding='ROUND_CEILING')  # ESI rounded up to the rupee
    assert la['esi_er'] == (w * Decimal('3.25') / 100).to_integral_value(rounding='ROUND_CEILING')
    assert paid > 0 and run['config']


def disbursed_loan(client_for, e, principal='30000', installments=3):
    me = client_for('emp.sky')
    res = me.post('/api/v1/employee-loans', {'kind': 'loan', 'principal': principal, 'installments': installments, 'firstRecovery': str(TODAY.replace(day=1)),
                                             'purpose': 'House repair after monsoon'}, format='json', **key())
    assert res.status_code == 201, res.data
    assert res.data['emi'] == f'{Decimal(principal) / installments:.2f}'
    go(me, 'employee-loans', res.data, 'submit')
    assert 'approve' not in me.get(f"/api/v1/employee-loans/{res.data['id']}").data['permittedTransitions']
    go(client_for('hr.admin'), 'employee-loans', res.data, 'approve')
    assert go(client_for('finance.checker'), 'employee-loans', res.data, 'approve')['status'] == 'approved'
    go(client_for('hr.admin'), 'employee-loans', res.data, 'disburse', note='UTR123', expect=403)
    d = go(client_for('finance.checker'), 'employee-loans', res.data, 'disburse', note='UTR SBIN0001234 / 778899')
    assert d['status'] == 'active' and d['outstanding'] == f'{Decimal(principal):.2f}' and d['postings'][0]['debitTotal'] == d['postings'][0]['creditTotal']
    EmployeeLoan.objects.filter(pk=d['id']).update(first_recovery=START)  # recovery starts with the month being processed
    return d


def revision(client_for, loan, body, approver='payroll.checker'):
    c = client_for('hr.admin')
    res = c.post('/api/v1/loan-revisions', {'loanId': loan['id'], **body}, format='json', **key())
    assert res.status_code == 201, res.data
    go(c, 'loan-revisions', res.data, 'submit')
    return go(client_for(approver), 'loan-revisions', res.data, 'approve')


def test_loan_recovery_cap_pause_revision_single_journal_reversal_and_slips(client_for):
    e, _ = emp_with_login(client_for)
    freeze_last_month(client_for, e)
    signed_config(client_for, e['entityId'])
    loan = disbursed_loan(client_for, e)
    p = client_for('payroll')
    # paused only through an approved revision → no recovery this month
    revision(client_for, loan, {'kind': 'pause', 'reason': 'Medical emergency in family'})
    run = hold_others(p, new_run(p, e['entityId']), {e['id']})
    assert not any(x.get('loanId') for x in p.get(f"/api/v1/payroll-runs/{run['id']}/lines/{line_of(run, e['id'])['id']}").data['deductionLines'])
    revision(client_for, loan, {'kind': 'resume', 'reason': 'Back to normal'})
    # a reschedule above the balance is refused; a large EMI is capped by the 50 % deduction limit
    bad = client_for('hr.admin').post('/api/v1/loan-revisions', {'loanId': loan['id'], 'kind': 'reschedule', 'newEmi': '40000', 'reason': 'x'}, format='json', **key())
    assert bad.status_code == 422
    revision(client_for, loan, {'kind': 'reschedule', 'newEmi': '30000', 'reason': 'Employee wants to close faster'})
    run = act(p, run, 'refresh', {})
    L = p.get(f"/api/v1/payroll-runs/{run['id']}/lines/{line_of(run, e['id'])['id']}").data
    gross = Decimal(L['gross'])
    rec = sum(Decimal(x['amount']) for x in L['deductionLines'] if x['code'] == 'loan')
    assert 0 < rec < 30000 and Decimal(L['deductions']) <= r(gross / 2) and any(x['code'] == 'LOAN_CAPPED' for x in L['exceptions'])
    # lock → checker approves → maker cannot post → finance posts one balanced journal
    go(p, 'payroll-runs', run, 'submit')
    assert go(p, 'payroll-runs', run, 'approve', expect=403)
    go(client_for('payroll.checker'), 'payroll-runs', run, 'approve')
    go(p, 'payroll-runs', run, 'post', expect=403)
    posted = go(client_for('finance.checker'), 'payroll-runs', run, 'post')
    assert posted['status'] == 'posted' and len(posted['postings']) == 1
    j = posted['postings'][0]
    assert j['debitTotal'] == j['creditTotal'] and any(x['account'] == 'SALARY_AND_WAGES' and x['project'] == 'SKY' for x in j['entries'])
    assert go(client_for('finance.checker'), 'payroll-runs', run, 'post', expect=409)['code'] == 'ALREADY_POSTED'
    locked = PayrollRun.objects.get(pk=run['id'])
    ps.post_run(locked.posted_by, locked)  # re-run the same locked payroll
    assert PayrollPosting.objects.filter(run_id=run['id'], kind='payroll_accrual').count() == 1  # acceptance: never a second journal
    assert ps.outstanding(EmployeeLoan.objects.get(pk=loan['id'])) == 30000 - rec
    # reversal before publication restores the loan and frees the month for a corrected run
    rev = go(client_for('finance.checker'), 'payroll-runs', run, 'reverse', note='Wrong bank file — redo')
    assert rev['status'] == 'reversed' and {x['kind'] for x in rev['postings']} == {'payroll_accrual', 'payroll_reversal'}
    assert ps.outstanding(EmployeeLoan.objects.get(pk=loan['id'])) == 30000
    again = hold_others(p, new_run(p, e['entityId']), {e['id']})
    go(p, 'payroll-runs', again, 'submit')
    go(client_for('payroll.checker'), 'payroll-runs', again, 'approve')
    go(client_for('finance.checker'), 'payroll-runs', again, 'post')
    pub = go(p, 'payroll-runs', again, 'publish')
    assert pub['status'] == 'published'
    assert go(client_for('finance.checker'), 'payroll-runs', again, 'reverse', note='late', expect=409)['code'] == 'INVALID_TRANSITION'
    # employee sees only their own published slip; the frozen rate stays even if the salary changes later
    Employee.objects.filter(pk=e['id']).update(basic_monthly=Decimal('30000'))
    slips = client_for('emp.sky').get('/api/v1/payslips?mine=1').data['items']
    assert len(slips) == 1 and slips[0]['slipNo'].endswith(e['code'])
    slip = client_for('emp.sky').get(f"/api/v1/payslips/{slips[0]['id']}").data
    assert slip['rates']['basic'] == '26000.00' and slip['employeeInfo']['account'].endswith('5678')
    assert client_for('line.sky').get(f"/api/v1/payslips/{slips[0]['id']}").status_code == 404
    assert client_for('emp.sky').get('/api/v1/payroll-runs').status_code in (200, 403)
    assert not client_for('emp.sky').get('/api/v1/payroll-runs').data.get('items')
    # statutory files
    ecr = p.get(f"/api/v1/payroll-runs/{again['id']}/ecr")
    assert ecr.status_code == 200 and b'100200300400#~#' in ecr.content
    assert p.get(f"/api/v1/payroll-runs/{again['id']}/bank-export").status_code == 200
    # early settlement closes the loan
    left = ps.outstanding(EmployeeLoan.objects.get(pk=loan['id']))
    done = revision(client_for, loan, {'kind': 'settle', 'settleAmount': str(left), 'settleRef': 'Cash receipt CR-12', 'reason': 'Early settlement'},
                    approver='finance.checker')
    assert done['status'] == 'approved' and EmployeeLoan.objects.get(pk=loan['id']).status == 'closed'


def test_supplementary_run_after_posting_with_arrears_and_duplicate_block(client_for):
    e, _ = emp_with_login(client_for)
    freeze_last_month(client_for, e)
    signed_config(client_for, e['entityId'])
    p = client_for('payroll')
    run = hold_others(p, new_run(p, e['entityId']), {e['id']})
    assert new_run(p, e['entityId'], expect=409)['code'] == 'DUPLICATE'
    assert new_run(p, e['entityId'], kind='supplementary', expect=409)['code'] == 'NO_BASE_RUN'
    go(p, 'payroll-runs', run, 'submit')
    go(client_for('payroll.checker'), 'payroll-runs', run, 'approve')
    go(client_for('finance.checker'), 'payroll-runs', run, 'post')
    sup = new_run(p, e['entityId'], kind='supplementary')
    assert go(p, 'payroll-runs', sup, 'submit', expect=409)['code'] == 'PAYROLL_BLOCKED'
    sup = act(p, sup, 'adjust', {'employeeId': e['id'], 'kind': 'earning', 'code': 'arrear', 'amount': '2000', 'pfWage': True, 'reason': 'Basic revision arrears'})
    sup = act(p, sup, 'adjust', {'employeeId': e['id'], 'kind': 'deduction', 'code': 'tds', 'amount': '500', 'reason': 'TDS on arrears'})
    L = line_of(sup, e['id'])
    assert L['gross'] == '2000.00' and L['net'] == '1500.00'  # PF ceiling already reached in the regular run → no extra PF
    go(p, 'payroll-runs', sup, 'submit')
    go(client_for('payroll.checker'), 'payroll-runs', sup, 'approve')
    s = go(client_for('finance.checker'), 'payroll-runs', sup, 'post')
    assert PayrollPosting.objects.filter(run__period_start=START, kind='payroll_accrual').count() == 2
    assert any(x['account'] == 'TDS_PAYABLE_SALARY' and x['credit'] == '500.00' for x in s['postings'][0]['entries'])
    assert PayrollLine.objects.filter(run_id=sup['id']).count() == 1
    # Ask Span: payroll sees runs; the employee sees only rules they may view (none) and their own slips (none until published)
    from assistant.tools import run as tool
    from iam.models import User
    runs = tool(User.objects.get(username='payroll'), 'search_hr_payroll', {'kind': 'runs', 'month': MONTH})
    assert {x['kind'] for x in runs} == {'regular', 'supplementary'} and all(x['status'] == 'posted' for x in runs)
    assert tool(User.objects.get(username='emp.sky'), 'search_hr_payroll', {'kind': 'runs'}) == []
    assert tool(User.objects.get(username='emp.sky'), 'search_hr_payroll', {'kind': 'payslips', 'me': True}) == []
    assert tool(User.objects.get(username='payroll.checker'), 'search_hr_payroll', {'kind': 'rules'})[0]['status'] == 'approved'
