"""LB-01–07 acceptance: dedupe + inactive block with correction route, archived trades keep history, overlapping rates
rejected at the same precedence, no overlapping confirmed shifts, unrated workers blocked into the exception queue,
contractor-paid wages never accrue twice, failed transfers never mark paid, one worker = one headcount."""
import uuid
from datetime import timedelta

import pytest

from core.models import Project
from core.services import business_date
from labour.models import AttendanceLine, WageLine
from vendors.models import Vendor

pytestmark = pytest.mark.django_db
TODAY = business_date()


def key(): return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}
def sky(): return Project.objects.get(code='SKY')
def konkan(): return Vendor.objects.get(legal_name='Konkan Piling Works Pvt Ltd')


def go(c, path, d, action, note='', expect=200):
    cur = c.get(f'/api/v1/{path}/{d["id"]}').data
    r = c.post(f'/api/v1/{path}/{d["id"]}/transitions', {'expectedVersion': cur['version'], 'action': action, 'note': note}, format='json')
    assert r.status_code == expect, r.data
    return r.data


def trade(client_for, code='BB', name='Bar bender', category='skilled'):
    c = client_for('payroll')
    r = c.post('/api/v1/labour-trades', {'entityId': str(sky().entity_id), 'code': code, 'name': name, 'category': category, 'wageUnit': 'day',
                                         'dlrTrade': 'bar_bender'}, format='json', **key())
    assert r.status_code == 201, r.data
    go(c, 'labour-trades', r.data, 'submit')
    return go(client_for('rate.checker'), 'labour-trades', r.data, 'approve')


def worker(client_for, t, name='Ramesh Yadav', idno=None, contractor=True, approve=True, **extra):
    p = sky(); c = client_for('labour.sky')
    body = {'projectId': str(p.pk), 'siteId': str(p.sites.get(code='S1').pk), 'tradeId': t['id'], 'name': name, 'idType': 'aadhaar',
            'idNumber': idno or str(uuid.uuid4().int)[:12], 'gender': 'male', 'birthYear': TODAY.year - 30, 'mobile': '98' + str(uuid.uuid4().int)[:8],
            'inductionOn': str(TODAY - timedelta(days=10)), 'bocwRegNo': 'MH/BOCW/12345', 'bocwValidTo': str(TODAY + timedelta(days=300)),
            'payMode': 'bank', 'bankLast4': '4321', 'ifsc': 'SBIN0001234', 'activeFrom': str(TODAY - timedelta(days=20)), **extra}
    if contractor: body['contractorId'] = str(konkan().pk)
    r = c.post('/api/v1/labour-workers', body, format='json', **key())
    assert r.status_code == 201, r.data
    if not approve: return r.data
    go(c, 'labour-workers', r.data, 'submit')
    w = go(client_for('eng.sky'), 'labour-workers', r.data, 'approve')
    assert w['status'] == 'active'
    return w


def rate(client_for, t, amount='650', contractor=True, project=False, valid_from=None, valid_to=None, approve=True, expect=201):
    body = {'entityId': str(sky().entity_id), 'tradeId': t['id'], 'rate': amount, 'unit': 'day', 'validFrom': str(valid_from or TODAY - timedelta(days=60)),
            'basis': 'Central minimum wages (construction) + VDA'}
    if valid_to: body['validTo'] = str(valid_to)
    if contractor: body['contractorId'] = str(konkan().pk)
    if project: body['projectId'] = str(sky().pk)
    c = client_for('payroll')
    r = c.post('/api/v1/labour-rates', body, format='json', **key())
    assert r.status_code == expect, r.data
    if expect != 201 or not approve: return r.data
    go(c, 'labour-rates', r.data, 'submit')
    return go(client_for('rate.checker'), 'labour-rates', r.data, 'approve')


def roster(client_for, workers, on=None, shift='day', contractor=True, confirm=True, expect=200, **extra):
    p = sky(); c = client_for('labour.sky')
    body = {'projectId': str(p.pk), 'siteId': str(p.sites.get(code='S1').pk), 'workDate': str(on or TODAY - timedelta(days=2)), 'shift': shift, 'prefill': False,
            'lines': [{'workerId': w['id'], 'present': True} for w in workers], **extra}
    if contractor: body['contractorId'] = str(konkan().pk)
    r = c.post('/api/v1/labour-attendance', body, format='json', **key())
    assert r.status_code == 201, r.data
    if not confirm: return r.data
    sh = go(c, 'labour-attendance', r.data, 'submit', expect=expect if expect != 200 else 200)
    return go(client_for('eng.sky'), 'labour-attendance', r.data, 'approve')


def test_worker_dedupe_activation_transfer_and_inactive_block_with_correction_route(client_for):
    t = trade(client_for)
    w = worker(client_for, t, idno='123412341234')
    c = client_for('labour.sky')
    p = sky()
    r = c.post('/api/v1/labour-workers', {'projectId': str(p.pk), 'tradeId': t['id'], 'name': 'Ramesh Y', 'idType': 'aadhaar', 'idNumber': '1234 1234 1234'}, format='json', **key())
    assert r.status_code == 409 and r.data['code'] == 'DUPLICATE_WORKER'
    assert w['idMasked'].endswith('1234') and '123412341234' not in str(w)
    # Activation needs a safety induction.
    d = worker(client_for, t, name='Suresh', approve=False, inductionOn=None)
    assert go(c, 'labour-workers', d, 'submit', expect=409)['code'] == 'INDUCTION_REQUIRED'
    # Transfer requires an effective date + reason and keeps history.
    r = c.post(f"/api/v1/labour-workers/{w['id']}/transfer", {'expectedVersion': w['version'], 'reason': 'Shifted to deck'}, format='json')
    assert r.status_code == 422
    r = c.post(f"/api/v1/labour-workers/{w['id']}/transfer", {'expectedVersion': w['version'], 'effectiveFrom': str(TODAY - timedelta(days=5)),
                                                             'siteId': str(p.sites.get(code='S2').pk), 'reason': 'Shifted to deck'}, format='json')
    assert r.status_code == 200, r.data
    w = r.data
    assert [a['kind'] for a in w['assignments']] == ['onboard', 'transfer'] and w['assignments'][0]['to'] == TODAY - timedelta(days=6)
    # Deactivate → blocked from new attendance.
    r = c.post(f"/api/v1/labour-workers/{w['id']}/deactivate", {'expectedVersion': w['version'], 'effectiveFrom': str(TODAY - timedelta(days=3)), 'reason': 'Left site'}, format='json')
    assert r.status_code == 200 and r.data['status'] == 'inactive'
    w = r.data
    body = {'projectId': str(p.pk), 'siteId': str(p.sites.get(code='S2').pk), 'contractorId': str(konkan().pk), 'workDate': str(TODAY - timedelta(days=1)),
            'shift': 'day', 'prefill': False, 'lines': [{'workerId': w['id'], 'present': True}]}
    r = c.post('/api/v1/labour-attendance', body, format='json', **key())
    assert r.status_code == 409 and r.data['code'] == 'WORKER_BLOCKED'
    # Supervisor cannot reactivate; PM uses the audited correction route.
    assert c.post(f"/api/v1/labour-workers/{w['id']}/reactivate", {'expectedVersion': w['version'], 'effectiveFrom': str(TODAY - timedelta(days=1)), 'reason': 'Wrong exit'}, format='json').status_code == 403
    r = client_for('pm.sky').post(f"/api/v1/labour-workers/{w['id']}/reactivate", {'expectedVersion': w['version'], 'effectiveFrom': str(TODAY - timedelta(days=1)),
                                                                                  'reason': 'Exit entered by mistake'}, format='json')
    assert r.status_code == 200 and r.data['status'] == 'active' and r.data['assignments'][-1]['kind'] == 'reactivate'
    assert c.post('/api/v1/labour-attendance', {**body, 'workDate': str(TODAY)}, format='json', **key()).status_code == 201


def test_archiving_trade_preserves_attendance_and_wages(client_for):
    t = trade(client_for, 'HLP', 'Helper', 'unskilled')
    w = worker(client_for, t)
    rate(client_for, t, '480')
    roster(client_for, [w])
    run = client_for('payroll').post('/api/v1/labour-wages', {'projectId': str(sky().pk), 'contractorId': str(konkan().pk), 'periodFrom': str(TODAY - timedelta(days=7)),
                                                             'periodTo': str(TODAY), 'responsibility': 'contractor'}, format='json', **key()).data
    assert run['gross'] == '480' and run['lines'][0]['trade'] == 'HLP'
    rc = client_for('rate.checker')
    tt = rc.get(f"/api/v1/labour-trades/{t['id']}").data
    r = rc.post(f"/api/v1/labour-trades/{t['id']}/archive", {'expectedVersion': tt['version'], 'reason': 'Merged into general helper'}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'TRADE_IN_USE'
    r = client_for('pm.sky').post(f"/api/v1/labour-workers/{w['id']}/deactivate", {'expectedVersion': client_for('pm.sky').get(f"/api/v1/labour-workers/{w['id']}").data['version'],
                                                                                  'effectiveFrom': str(TODAY + timedelta(days=1)), 'reason': 'Demobilised'}, format='json')
    assert r.status_code == 200, r.data
    tt = rc.get(f"/api/v1/labour-trades/{t['id']}").data
    r = rc.post(f"/api/v1/labour-trades/{t['id']}/archive", {'expectedVersion': tt['version'], 'reason': 'Merged into general helper'}, format='json')
    assert r.status_code == 200 and r.data['status'] == 'archived'
    run = client_for('payroll').get(f"/api/v1/labour-wages/{run['id']}").data
    assert run['lines'][0]['tradeName'] == 'Helper' and run['gross'] == '480'
    assert AttendanceLine.objects.filter(trade_id=t['id'], trade_code='HLP').count() == 1
    # Archived trade cannot be used for new rates / workers.
    assert client_for('payroll').post('/api/v1/labour-rates', {'entityId': str(sky().entity_id), 'tradeId': t['id'], 'rate': '500', 'validFrom': str(TODAY)}, format='json', **key()).status_code == 422


def test_overlapping_rates_rejected_at_same_precedence_and_resolved_by_precedence(client_for):
    t = trade(client_for, 'MSN', 'Mason')
    base = rate(client_for, t, '700', contractor=False)  # company default
    con = rate(client_for, t, '760', contractor=True)    # contractor-level precedence 4
    assert (base['precedence'], con['precedence']) == (1, 4)
    clash = rate(client_for, t, '780', contractor=True, valid_from=TODAY - timedelta(days=10), approve=False)
    r = client_for('payroll').post(f"/api/v1/labour-rates/{clash['id']}/transitions", {'expectedVersion': clash['version'], 'action': 'submit'}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'RATE_OVERLAP'
    c = client_for('payroll')
    pv = c.get('/api/v1/labour-rates/preview', {'trade': t['id'], 'contractor': str(konkan().pk), 'project': str(sky().pk)}).data
    assert pv['rate']['rate'] == '760' and pv['rate']['scope'] == 'Contractor'
    assert c.get('/api/v1/labour-rates/preview', {'trade': t['id'], 'project': str(sky().pk)}).data['rate']['rate'] == '700'
    # Approved rate is immutable; a new version supersedes it from a later date.
    assert c.patch(f"/api/v1/labour-rates/{con['id']}", {'expectedVersion': con['version'], 'rate': '800'}, format='json').status_code == 409
    r = c.post(f"/api/v1/labour-rates/{con['id']}/revise", {'rate': '800', 'validFrom': str(TODAY)}, format='json')
    assert r.status_code == 201 and r.data['rateVersion'] == 2
    go(c, 'labour-rates', r.data, 'submit'); go(client_for('rate.checker'), 'labour-rates', r.data, 'approve')
    old = c.get(f"/api/v1/labour-rates/{con['id']}").data
    assert old['validTo'] == TODAY - timedelta(days=1)
    assert c.get('/api/v1/labour-rates/preview', {'trade': t['id'], 'contractor': str(konkan().pk), 'project': str(sky().pk)}).data['rate']['rate'] == '800'


def test_same_worker_cannot_be_confirmed_on_overlapping_shifts_and_qr_retry_is_one_line(client_for):
    t = trade(client_for, 'WLD', 'Welder')
    w = worker(client_for, t)
    on = TODAY - timedelta(days=1)
    roster(client_for, [w], on=on, shift='day')
    # Same worker, general shift at another site, same day → overlapping times.
    p = sky(); c = client_for('labour.sky')
    r = c.post('/api/v1/labour-attendance', {'projectId': str(p.pk), 'siteId': str(p.sites.get(code='S2').pk), 'contractorId': str(konkan().pk), 'workDate': str(on),
                                             'shift': 'general', 'prefill': False, 'lines': []}, format='json', **key())
    assert r.status_code == 201, r.data
    sh = r.data
    # QR roster: scan in, synced retry with the same time, scan out → one line.
    for at in ['09:00', '09:00', '17:30']:
        r = c.post(f"/api/v1/labour-attendance/{sh['id']}/scan", {'worker': w['documentNo'], 'at': at, 'lat': '19.076090', 'lng': '72.877426'}, format='json')
        assert r.status_code == 200, r.data
    sh = r.data
    # GPS of the scan is kept for the map link
    assert str(sh['lines'][0]['lat']) == '19.076090' and str(sh['lines'][0]['lng']) == '72.877426' and sh['lines'][0]['location']
    assert len(sh['lines']) == 1 and str(sh['lines'][0]['timeOut']) == '17:30:00' and sh['lines'][0]['otHours'] == '0.5'
    assert go(c, 'labour-attendance', sh, 'submit', expect=409)['code'] == 'OVERLAPPING_SHIFT'
    # Night shift the same day does not overlap the day shift.
    night = roster(client_for, [w], on=on, shift='night')
    assert night['status'] == 'approved' and night['totals']['headcount'] == 1


def test_unrated_worker_is_blocked_into_exception_queue_and_direct_wages_create_payables(client_for):
    t1, t2 = trade(client_for, 'CRP', 'Carpenter'), trade(client_for, 'FIT', 'Fitter')
    w1 = worker(client_for, t1, name='Anil Carpenter', pfApplicable=True, uan='100200300400')
    w2 = worker(client_for, t2, name='Bhola Fitter')
    rate(client_for, t1, '800')  # fitter has no rate
    roster(client_for, [w1, w2])
    c = client_for('payroll')
    run = c.post('/api/v1/labour-wages', {'projectId': str(sky().pk), 'contractorId': str(konkan().pk), 'periodFrom': str(TODAY - timedelta(days=7)), 'periodTo': str(TODAY),
                                          'responsibility': 'direct'}, format='json', **key()).data
    lines = {l['worker']: l for l in run['lines']}
    assert lines['Bhola Fitter']['exception'] == 'NO_RATE' and lines['Bhola Fitter']['net'] == '0' and run['blockedLines'] == 1
    assert lines['Anil Carpenter']['gross'] == '800' and lines['Anil Carpenter']['pf'] == '96' and lines['Anil Carpenter']['net'] == '704'
    q = c.get('/api/v1/labour-wages/exceptions').data['items']
    assert [x['worker'] for x in q] == ['Bhola Fitter']
    # Blocked attendance stays unconsumed for a later run.
    assert AttendanceLine.objects.filter(worker_id=w2['id'], wage_line__isnull=True).count() == 1
    go(c, 'labour-wages', run, 'submit')
    assert go(client_for('labour.sky').__class__() and client_for('payroll'), 'labour-wages', run, 'approve', expect=403)
    run = go(client_for('finance.checker'), 'labour-wages', run, 'approve')
    assert run['status'] == 'approved' and [l['payable'] for l in run['lines'] if l['worker'] == 'Anil Carpenter'] == [True]
    assert not any(l['payable'] for l in run['lines'] if l['exception'])


def test_contractor_paid_wages_are_memo_cost_without_payables(client_for):
    t = trade(client_for, 'RIG', 'Rigger')
    w = worker(client_for, t)
    rate(client_for, t, '900')
    roster(client_for, [w])
    c = client_for('payroll')
    run = c.post('/api/v1/labour-wages', {'projectId': str(sky().pk), 'contractorId': str(konkan().pk), 'periodFrom': str(TODAY - timedelta(days=7)), 'periodTo': str(TODAY),
                                          'responsibility': 'contractor'}, format='json', **key()).data
    go(c, 'labour-wages', run, 'submit')
    run = go(client_for('finance.checker'), 'labour-wages', run, 'approve')
    assert run['canPay'] is False and not any(l['payable'] for l in run['lines'])
    # The same attendance cannot be pulled into a second run (no double accrual).
    r2 = c.post('/api/v1/labour-wages', {'projectId': str(sky().pk), 'contractorId': str(konkan().pk), 'periodFrom': str(TODAY - timedelta(days=7)), 'periodTo': str(TODAY),
                                         'responsibility': 'direct'}, format='json', **key()).data
    assert r2['lines'] == [] and r2['gross'] == '0'
    assert client_for('accounts').post('/api/v1/labour-payments', {'runId': run['id'], 'mode': 'bank', 'bankAccount': 'HDFC CA 0042'}, format='json', **key()).status_code == 409


def test_failed_transfer_never_marks_paid_and_retry_keeps_obligation(client_for):
    t = trade(client_for, 'OPR', 'Operator')
    w = worker(client_for, t, name='Chetan Operator')
    rate(client_for, t, '1000')
    roster(client_for, [w])
    c = client_for('payroll')
    run = c.post('/api/v1/labour-wages', {'projectId': str(sky().pk), 'contractorId': str(konkan().pk), 'periodFrom': str(TODAY - timedelta(days=7)), 'periodTo': str(TODAY),
                                          'responsibility': 'direct'}, format='json', **key()).data
    go(c, 'labour-wages', run, 'submit'); go(client_for('finance.checker'), 'labour-wages', run, 'approve')
    a = client_for('accounts')
    b = a.post('/api/v1/labour-payments', {'runId': run['id'], 'mode': 'bank', 'bankAccount': 'HDFC CA 0042'}, format='json', **key())
    assert b.status_code == 201, b.data
    b = b.data
    assert b['total'] == '1000'
    # Double booking the same obligation is refused.
    assert a.post('/api/v1/labour-payments', {'runId': run['id'], 'mode': 'bank', 'bankAccount': 'HDFC CA 0042'}, format='json', **key()).status_code == 409
    go(a, 'labour-payments', b, 'submit')
    b = go(client_for('finance.checker'), 'labour-payments', b, 'approve')
    line = b['lines'][0]
    r = a.post(f"/api/v1/labour-payments/{b['id']}/outcome", {'expectedVersion': b['version'], 'lineId': line['id'], 'outcome': 'failed', 'reason': 'Account dormant'}, format='json')
    assert r.status_code == 200, r.data
    b = r.data
    assert b['lines'][0]['state'] == 'failed' and b['paidTotal'] == '0' and b['status'] == 'approved'
    assert WageLine.objects.get(pk=line['wageLineId']).paid == 0
    r = a.post(f"/api/v1/labour-payments/{b['id']}/outcome", {'expectedVersion': b['version'], 'lineId': line['id'], 'outcome': 'success', 'reference': 'UTR998877'}, format='json')
    assert r.status_code == 200, r.data
    b = r.data
    assert b['status'] == 'disbursed' and [x['no'] for x in b['lines'][0]['attempts']] == [1, 2] and b['lines'][0]['id'] == line['id']
    assert WageLine.objects.get(pk=line['wageLineId']).paid == 1000
    assert a.post(f"/api/v1/labour-payments/{b['id']}/outcome", {'expectedVersion': b['version'], 'lineId': line['id'], 'outcome': 'success', 'reference': 'UTR1'}, format='json').status_code == 409


def test_site_count_is_unique_per_worker_with_aggregates_separate(client_for):
    t, crew = trade(client_for, 'PLC', 'Piling crew', 'semi_skilled'), trade(client_for, 'UNS', 'Unskilled mazdoor', 'unskilled')
    w1, w2 = worker(client_for, t, name='Dinesh'), worker(client_for, t, name='Eshwar')
    on = TODAY - timedelta(days=1)
    p = sky(); c = client_for('labour.sky')
    r = c.post('/api/v1/labour-attendance', {'projectId': str(p.pk), 'siteId': str(p.sites.get(code='S1').pk), 'contractorId': str(konkan().pk), 'workDate': str(on),
                                             'shift': 'day', 'source': 'qr_roster', 'prefill': False,
                                             'lines': [{'basis': 'aggregate', 'tradeId': crew['id'], 'headcount': 12, 'correctionReason': 'Muster roll; no QR cards yet'}]},
               format='json', **key())
    assert r.status_code == 201, r.data
    sh = r.data
    for code in [w1['documentNo'], w1['documentNo'], w2['documentNo']]:  # synced retry for w1
        assert c.post(f"/api/v1/labour-attendance/{sh['id']}/scan", {'worker': code, 'at': '08:05'}, format='json').status_code == 200
    go(c, 'labour-attendance', sh, 'submit'); go(client_for('eng.sky'), 'labour-attendance', sh, 'approve')
    rep = client_for('pm.sky').get('/api/v1/labour-count', {'project': str(p.pk), 'from': str(on), 'to': str(on)}).data
    assert rep['summary'] == {'confirmed': 2, 'aggregate': 12, 'uniqueWorkers': 2}
    rows = {x['trade']: x for x in rep['rows']}
    assert rows['PLC']['confirmed'] == 2 and rows['PLC']['aggregate'] == 0 and rows['UNS']['confirmed'] == 0 and rows['UNS']['aggregate'] == 12
    assert rep['reconciliation'][0]['total'] == 14
    assert client_for('pm.sky').get('/api/v1/labour-count/export', {'project': str(p.pk), 'from': str(on), 'to': str(on)}).status_code == 200


def test_role_scoping_and_module_visibility(client_for):
    from iam.modules import for_roles
    for role in ['LABOUR_SUPERVISOR', 'LABOUR_RATE_CHECKER', 'PAYROLL_MAKER', 'PAYROLL_CHECKER', 'HR_ADMIN', 'AP_AR_MAKER', 'FINANCE_CHECKER']:
        assert 'labour' in for_roles([role])
    t = trade(client_for, 'ELC', 'Electrician')
    assert client_for('labour.sky').get('/api/v1/labour-wages').data['items'] == []
    assert client_for('labour.sky').post('/api/v1/labour-trades', {'entityId': str(sky().entity_id), 'code': 'X', 'name': 'X', 'category': 'skilled'}, format='json', **key()).status_code == 404
    # Engineer of another project cannot see Skyway workers.
    w = worker(client_for, t)
    assert client_for('eng.met').get(f"/api/v1/labour-workers/{w['id']}").status_code == 404
    assert client_for('mgmt').get(f"/api/v1/labour-workers/{w['id']}").status_code == 200


def test_assistant_search_labour_is_scoped_and_never_returns_identity(client_for):
    from assistant.tools import run
    from iam.models import User
    t = trade(client_for, 'SRV', 'Surveyor')
    w = worker(client_for, t, idno='987698769876', bocwRegNo='')
    rows = run(User.objects.get(username='pm.sky'), 'search_labour', {'kind': 'workers', 'complianceOnly': True})
    hit = [r for r in rows if r['documentNo'] == w['documentNo']]
    assert hit and 'BOCW_MISSING' in hit[0]['flags'] and hit[0]['idMasked'] == 'XXXX9876' and '987698769876' not in str(rows)
    assert run(User.objects.get(username='eng.met'), 'search_labour', {'kind': 'workers'}) == []
    assert run(User.objects.get(username='labour.sky'), 'search_labour', {'kind': 'wages'}) == []


def test_rate_below_notified_minimum_wage_cannot_be_submitted(client_for):
    t = trade(client_for, 'HLP', 'Helper')
    c = client_for('payroll')
    r = c.post('/api/v1/labour-rates/minimum-wages', {'entityId': str(sky().entity_id), 'category': t['category'], 'perDay': '650',
                                                    'validFrom': str(TODAY - timedelta(days=365)), 'reference': 'Central MW notification'}, format='json')
    assert r.status_code == 201, r.data
    low = rate(client_for, t, '600', contractor=False, approve=False)
    r = c.post(f"/api/v1/labour-rates/{low['id']}/transitions", {'expectedVersion': low['version'], 'action': 'submit'}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'BELOW_MINIMUM_WAGE', r.data
    ok = rate(client_for, t, '650', contractor=True)          # at the minimum → allowed
    assert ok['status'] == 'approved'
    assert any(x['perDay'] == '650.00' for x in c.get('/api/v1/labour-rates/minimum-wages').data['items'])
