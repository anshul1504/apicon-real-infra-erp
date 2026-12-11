"""HR-03 / 06 / 07 / 09 acceptance.
Claims: policy caps by city class and days, over-limit or no-receipt lines need an exception reason, the claimed amount is never overwritten —
finance records an approved amount per line; an expense paid once is refused in any later claim; bank settlement posts once; payroll-channel
claims are paid through exactly one payroll run (reimbursement, outside PF / ESI / PT) and return to approved when that run is reversed.
Insurance: dependants are visible only to HR / benefits and the member; claims cannot exceed the sum insured and keep the policy snapshot;
expired cover flags members until a renewal is approved. Evaluation: weights total 100, draft feedback stays inside the reviewer chain,
reassignment removes the old reviewer's access while preserving scores, the scorer cannot calibrate, and ratings are visible only after publication."""
from datetime import timedelta
from decimal import Decimal

import pytest

from core.services import business_date
from hr import benefits_services as bs
from hr.models import Employee, ExpenseClaim, InsuranceEnrollment, InsurancePolicy, PayrollLine
from hr.tests.test_hr import aadhaar, employee, go, key, sky, uid
from hr.tests.test_payroll import freeze_last_month, hold_others, new_run, signed_config
from hr.tests.test_time import emp_with_login

pytestmark = pytest.mark.django_db
TODAY = business_date()


def cats(c): return {x['code']: x['id'] for x in c.get('/api/v1/expense-claims/choices').data['categories']}


def claim(c, body, expect=201):
    r = c.post('/api/v1/expense-claims', body, format='json', **key())
    assert r.status_code == expect, r.data
    return r.data


def travel_body(cat, **extra):
    d1, d2 = TODAY - timedelta(days=5), TODAY - timedelta(days=3)
    return {'kind': 'travel', 'purpose': 'NHAI review meeting for pier P4 launching scheme', 'tripFrom': 'Mumbai', 'tripTo': 'Nagpur', 'cityClass': 'B',
            'channel': 'bank', 'startDate': str(d1), 'endDate': str(d2),
            'lines': [{'categoryId': cat['FARE'], 'date': str(d1), 'amount': '1850', 'vendor': 'IRCTC', 'receiptNo': 'PNR8812345'},
                      {'categoryId': cat['HOTEL'], 'date': str(d1), 'days': '2', 'amount': '7000', 'vendor': 'Hotel Centre Point', 'receiptNo': 'INV-221'},
                      {'categoryId': cat['DA'], 'date': str(d1), 'days': '2', 'amount': '1400', 'hasReceipt': False}], **extra}


def test_claim_caps_line_decisions_duplicate_block_and_single_bank_settlement(client_for):
    e, _ = emp_with_login(client_for)
    me = client_for('emp.sky')
    cat = cats(me)
    over = claim(me, travel_body(cat), expect=422)  # hotel ₹7,000 for 2 nights in a B city: cap ₹3,000 × 2
    assert 'over the policy limit' in str(over)
    body = travel_body(cat)
    body['lines'][1]['exceptionReason'] = 'Only hotel near the NHAI regional office had rooms'
    c = claim(me, body)
    hotel = next(L for L in c['lines'] if L['categoryCode'] == 'HOTEL')
    assert c['claimedTotal'] == '10250.00' and hotel['amount'] == '7000.00' and hotel['eligible'] == '6000.00' and hotel['overCap']
    go(me, 'expense-claims', c, 'submit')
    assert 'approve' not in client_for('emp.sky').get(f"/api/v1/expense-claims/{c['id']}").data['permittedTransitions']
    assert client_for('line.met').get(f"/api/v1/expense-claims/{c['id']}").status_code == 404  # another project's manager
    fin = client_for('finance.checker')
    early = fin.post(f"/api/v1/expense-claims/{c['id']}/review-line", {'expectedVersion': 1, 'lineId': hotel['id'], 'decision': 'approved'}, format='json')
    assert early.status_code == 403  # line amounts are decided at the finance stage, after the manager
    go(client_for('line.sky'), 'expense-claims', c, 'approve')
    cur = fin.get(f"/api/v1/expense-claims/{c['id']}").data
    assert cur['status'] == 'in_review' and cur['stage'] == 'approve_finance' and cur['canReviewLines']
    r = fin.post(f"/api/v1/expense-claims/{c['id']}/review-line", {'expectedVersion': cur['version'], 'lineId': hotel['id'], 'decision': 'partial',
                                                                   'amount': '5000'}, format='json')
    assert r.status_code == 422  # partial needs a reason
    r = fin.post(f"/api/v1/expense-claims/{c['id']}/review-line", {'expectedVersion': cur['version'], 'lineId': hotel['id'], 'decision': 'partial',
                                                                   'amount': '5000', 'note': 'Capped at the grade E2 rate agreed with HR'}, format='json')
    assert r.status_code == 200, r.data
    done = go(fin, 'expense-claims', c, 'approve')
    h = next(L for L in done['lines'] if L['categoryCode'] == 'HOTEL')
    assert done['status'] == 'approved' and done['approvedTotal'] == '8250.00' and done['claimedTotal'] == '10250.00'
    assert h['amount'] == '7000.00' and h['approvedAmount'] == '5000.00' and h['decidedBy']['name']  # claimed amount is never overwritten
    assert go(fin, 'expense-claims', c, 'settle', expect=422)['fieldErrors']['note']  # UTR needed
    paid = go(fin, 'expense-claims', c, 'settle', note='UTR SBIN226611')
    assert paid['status'] == 'settled' and paid['settlementRef'] == 'UTR SBIN226611'
    assert len(paid['postings']) == 1 and {x['account'] for x in paid['postings'][0]['entries']} == {'STAFF_REIMBURSEMENTS', 'BANK_PAYMENT_CLEARING'}
    assert 'settle' not in paid['permittedTransitions']
    # the same fare ticket in a new claim is refused (paid once); an open duplicate is flagged instead
    again = travel_body(cat, purpose='Second visit')
    again['lines'] = [again['lines'][0]]
    dup = claim(me, again, expect=409)
    assert dup['code'] == 'DUPLICATE_PAID'
    # policy edit by HR is versioned; the employee cannot configure
    hrc = client_for('hr.admin')
    pol = next(x for x in hrc.get('/api/v1/expense-claims/choices').data['categories'] if x['code'] == 'DA')
    assert me.post('/api/v1/expense-claims/category', {'id': pol['id'], 'expectedVersion': pol['version'], 'cap': '800'}, format='json').status_code == 403
    upd = hrc.post('/api/v1/expense-claims/category', {'id': pol['id'], 'expectedVersion': pol['version'], 'cityCaps': {'A': '1000', 'B': '800', 'C': '600'}},
                   format='json')
    assert upd.status_code == 200, upd.data
    assert upd.data['cityCaps']['B'] == '800'


def test_payroll_channel_claim_paid_once_through_payroll_and_returned_on_reversal(client_for):
    e, _ = emp_with_login(client_for)
    me = client_for('emp.sky')
    cat = cats(me)
    d = TODAY - timedelta(days=2)
    c = claim(me, {'kind': 'general', 'purpose': 'Mobile data for site photo uploads (DPR)', 'channel': 'payroll', 'startDate': str(d), 'endDate': str(d),
                   'lines': [{'categoryId': cat['MOBILE'], 'date': str(d), 'amount': '800', 'vendor': 'Jio', 'receiptNo': 'JIO-7781'}]})
    go(me, 'expense-claims', c, 'submit')
    go(client_for('line.sky'), 'expense-claims', c, 'approve')
    fin = client_for('finance.checker')
    ok = go(fin, 'expense-claims', c, 'approve')
    assert ok['status'] == 'approved' and 'settle' not in ok['permittedTransitions']  # payroll claims settle with the run
    freeze_last_month(client_for, e)
    signed_config(client_for, e['entityId'])
    p = client_for('payroll')
    run = hold_others(p, new_run(p, e['entityId']), {e['id']})
    L = PayrollLine.objects.get(run_id=run['id'], employee_id=e['id'])
    reimb = [x for x in L.earnings if x['code'] == 'reimbursement']
    assert reimb and reimb[0]['amount'] == '800.00' and L.inputs['claims'] == [c['id']]
    without = L.gross - Decimal('800')
    assert L.pf_wages <= Decimal('15000') and L.esi_wages == 0  # reimbursement is not wages
    go(p, 'payroll-runs', run, 'submit')
    go(client_for('payroll.checker'), 'payroll-runs', run, 'approve')
    posted = go(fin, 'payroll-runs', run, 'post')
    assert any(x['account'] == 'STAFF_REIMBURSEMENTS' and x['debit'] == '800.00' for x in posted['postings'][0]['entries'])
    cl = ExpenseClaim.objects.get(pk=c['id'])
    assert cl.status == 'settled' and str(cl.payroll_run_id) == run['id'] and without > 0
    # reversal before publication → the claim is unpaid again and the corrected run picks it up exactly once
    go(fin, 'payroll-runs', run, 'reverse', note='Wrong LOP for two staff')
    cl.refresh_from_db()
    assert cl.status == 'approved' and cl.payroll_run_id is None
    run2 = hold_others(p, new_run(p, e['entityId']), {e['id']})
    L2 = PayrollLine.objects.get(run_id=run2['id'], employee_id=e['id'])
    assert [x['amount'] for x in L2.earnings if x['code'] == 'reimbursement'] == ['800.00']
    # Ask Span: the employee sees their own claim
    from assistant.tools import run as tool
    from iam.models import User
    mine = tool(User.objects.get(username='emp.sky'), 'search_hr_benefits', {'kind': 'claims'})
    assert [x['documentNo'] for x in mine] == [c['documentNo']] and mine[0]['status'] == 'approved'
    assert tool(User.objects.get(username='line.met'), 'search_hr_benefits', {'kind': 'claims'}) == []


def policy(c, entity_id, expect=201, **extra):
    body = {'entityId': entity_id, 'kind': 'group_health', 'insurer': 'New India Assurance', 'policyNo': 'GMC/2026/0451', 'tpa': 'MD India',
            'coverageStart': str(TODAY - timedelta(days=200)), 'coverageEnd': str(TODAY + timedelta(days=160)), 'sumInsured': '300000',
            'premium': '480000', 'coversDependants': True, **extra}
    r = c.post('/api/v1/insurance-policies', body, format='json', **key())
    assert r.status_code == expect, r.data
    return r.data


def test_insurance_dependant_privacy_sum_insured_limit_expiry_flag_and_renewal(client_for):
    e, _ = emp_with_login(client_for)
    ben = client_for('benefits')
    assert policy(ben, e['entityId'], kind='employees_compensation', policyNo='EC/1', expect=422)['fieldErrors']['projectId']  # EC is per project
    p = policy(ben, e['entityId'])
    deps = [{'name': 'Sunita Kumar', 'relation': 'spouse', 'dateOfBirth': '1996-02-02'}, {'name': 'Aarav Kumar', 'relation': 'child'}]
    r = ben.post(f"/api/v1/insurance-policies/{p['id']}/enroll", {'employeeId': e['id'], 'dependants': deps}, format='json')
    assert r.status_code == 200, r.data
    n = ben.post(f"/api/v1/insurance-policies/{p['id']}/enroll-eligible", {}, format='json').data['enrolled']
    assert n >= 0
    go(ben, 'insurance-policies', p, 'submit')
    go(ben, 'insurance-policies', p, 'approve', expect=403)  # benefits admin cannot approve
    ok = go(client_for('hr.head'), 'insurance-policies', p, 'approve')
    assert ok['status'] == 'approved' and ok['canSeeDependants']
    mine = next(x for x in ok['enrollments'] if x['employee']['id'] == e['id'])
    assert [x['relation'] for x in mine['dependants']] == ['spouse', 'child']
    # finance sees the member count, never dependants; other roles cannot open the policy
    fv = client_for('finance.checker').get(f"/api/v1/insurance-policies/{p['id']}").data
    fm = next(x for x in fv['enrollments'] if x['employee']['id'] == e['id'])
    assert not fv['canSeeDependants'] and 'dependants' not in fm and fm['dependantCount'] == 2
    for u in ['line.sky', 'payroll', 'mgmt']: assert client_for(u).get(f"/api/v1/insurance-policies/{p['id']}").status_code == 404
    cover = client_for('emp.sky').get('/api/v1/insurance-policies/my-cover').data['items']
    assert len(cover) == 1 and cover[0]['policy']['policyNo'] == 'GMC/2026/0451' and len(cover[0]['dependants']) == 2
    # insurer / TPA claim references: claimant must be covered; total within the sum insured; policy snapshot kept
    url = f"/api/v1/insurance-policies/{p['id']}/claim"
    base = {'enrollmentId': mine['id'], 'claimNo': 'MDI-CL-1001', 'claimDate': str(TODAY - timedelta(days=10)), 'amount': '120000'}
    assert ben.post(url, {**base, 'claimant': 'parent'}, format='json').status_code == 422
    assert ben.post(url, {**base, 'claimant': 'child'}, format='json').status_code == 201
    assert client_for('finance.checker').post(url, base, format='json').status_code == 403
    big = ben.post(url, {**base, 'claimNo': 'MDI-CL-1002', 'amount': '200000'}, format='json')
    assert big.status_code == 409 and big.data['code'] == 'SUM_INSURED_EXCEEDED'
    ref = InsuranceEnrollment.objects.get(pk=mine['id']).claims.get()
    assert ref.policy_snapshot['policyNo'] == 'GMC/2026/0451' and ref.policy_snapshot['sumInsured'] == '300000.00'
    # coverage lapses → members flagged for review (lists show the flag only); the approved renewal clears it
    InsurancePolicy.objects.filter(pk=p['id']).update(coverage_end=TODAY - timedelta(days=1))
    assert bs.flag_expired() >= 1
    row = next(x for x in ben.get('/api/v1/insurance-policies').data['items'] if x['id'] == p['id'])
    assert row['coverState'] == 'expired' and row['flagged'] >= 1
    ren = policy(ben, e['entityId'], renewalOfId=p['id'], policyNo='GMC/2027/0451', coverageStart=str(TODAY), coverageEnd=str(TODAY + timedelta(days=364)))
    assert any(x['employee']['id'] == e['id'] and x['dependantCount'] == 2 for x in ren['enrollments'])  # members & dependants carried forward
    go(ben, 'insurance-policies', ren, 'submit')
    go(client_for('hr.head'), 'insurance-policies', ren, 'approve')
    assert InsuranceEnrollment.objects.get(pk=mine['id']).review_flag == ''


def test_evaluation_feedback_privacy_reassignment_calibration_and_publication(client_for):
    e, _ = emp_with_login(client_for)
    boss = employee(client_for, first='Suresh', login='line.sky', pan='ABCPN1234F', aadhaar=aadhaar('45678901234'), mobile='9876500002', uan='100200300422')
    Employee.objects.filter(pk=e['id']).update(supervisor_id=boss['id'])
    hr = client_for('hr.admin')
    body = {'entityId': e['entityId'], 'name': 'Annual review FY 2026-27 (H1)', 'periodStart': str(TODAY - timedelta(days=180)), 'periodEnd': str(TODAY - timedelta(days=1)),
            'selfDue': str(TODAY + timedelta(days=7)), 'managerDue': str(TODAY + timedelta(days=21))}
    bad = hr.post('/api/v1/review-cycles', {**body, 'criteria': [{'code': 'A', 'name': 'Delivery', 'weight': 60}, {'code': 'B', 'name': 'Safety', 'weight': 30}]},
                  format='json', **key())
    assert bad.status_code == 422 and 'total 100' in str(bad.data)
    cyc = hr.post('/api/v1/review-cycles', body, format='json', **key()).data
    go(hr, 'review-cycles', cyc, 'submit')
    launched = go(client_for('hr.head'), 'review-cycles', cyc, 'approve')
    assert launched['status'] == 'approved' and launched['total'] >= 2
    me = client_for('emp.sky')
    ev = me.get('/api/v1/evaluations?mine=1').data['items'][0]
    assert ev['reviewer']['id'] == uid('line.sky')
    url = f"/api/v1/evaluations/{ev['id']}"
    goals = [{'title': 'Complete P4–P6 pier caps by Sept', 'weight': 60, 'selfResult': 'Done 2 weeks early', 'selfScore': 4},
             {'title': 'Zero reportable incidents', 'weight': 40, 'selfResult': 'Zero LTI', 'selfScore': 5}]
    assert me.post(f'{url}/self-review', {'expectedVersion': ev['version'], 'goals': goals[:1], 'submit': True}, format='json').status_code == 422  # weights ≠ 100
    s = me.post(f'{url}/self-review', {'expectedVersion': ev['version'], 'goals': goals, 'comment': 'Good half', 'submit': True}, format='json').data
    assert s['status'] == 'manager_review'
    line = client_for('line.sky')
    assert [x['id'] for x in line.get('/api/v1/evaluations?toReview=1').data['items']] == [ev['id']]
    draft = line.post(f'{url}/score', {'expectedVersion': s['version'], 'scores': {'DELIVERY': 4, 'TECH': 4}, 'comment': 'Draft — strong delivery'}, format='json').data
    assert draft['status'] == 'manager_review' and draft['scores'] == {'DELIVERY': '4', 'TECH': '4'}
    own = me.get(url).data
    assert 'scores' not in own and 'managerComment' not in own and own['finalRating'] is None  # draft feedback stays in the reviewer chain
    assert me.post(f'{url}/score', {'expectedVersion': own['version'], 'scores': {}, 'submit': True}, format='json').status_code == 403
    # reviewer reassigned (reporting change): old reviewer loses access; draft scores preserved for the new reviewer
    r = hr.post(f'{url}/reassign', {'expectedVersion': draft['version'], 'reviewerId': uid('pm.sky'), 'reason': 'Moved to the Metro package'}, format='json')
    assert r.status_code == 200, r.data
    assert line.get(url).status_code == 404
    pm = client_for('pm.sky')
    cur = pm.get(url).data
    assert cur['scores'] == {'DELIVERY': '4', 'TECH': '4'} and cur['can']['score']
    done = pm.post(f'{url}/score', {'expectedVersion': cur['version'], 'scores': {'DELIVERY': 5, 'TECH': 4, 'SAFETY': 5, 'TEAM': 4},
                                    'comment': 'Delivered the launching scheme ahead of plan', 'submit': True}, format='json').data
    assert done['status'] == 'calibration' and done['weightedScore'] == '4.55' and done['scoredBy']['id'] == uid('pm.sky')
    assert pm.post(f'{url}/calibrate', {'expectedVersion': done['version'], 'rating': 4}, format='json').status_code == 403  # scorer cannot calibrate
    assert hr.post(f'{url}/calibrate', {'expectedVersion': done['version'], 'rating': 3.5}, format='json').status_code == 422  # big change needs a note
    cal = hr.post(f'{url}/calibrate', {'expectedVersion': done['version'], 'rating': 4.5}, format='json').data
    assert cal['finalRating'] == '4.50' and len(cal['reviewerHistory']) == 2
    assert me.get(url).data['finalRating'] is None  # not before publication
    go(client_for('hr.head'), 'review-cycles', cyc, 'publish')
    pub = me.get(url).data
    assert pub['status'] == 'published' and pub['finalRating'] == '4.50' and pub['scores']['SAFETY'] == '5' and pub['can']['acknowledge']
    assert 'reviewerHistory' not in pub
    ack = me.post(f'{url}/acknowledge', {'expectedVersion': pub['version']}, format='json').data
    assert ack['acknowledgedAt'] and not ack['can']['acknowledge']
