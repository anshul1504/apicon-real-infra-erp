"""HR-15 / 16 / 17 / 18 acceptance.
R&R tenants: eligibility needs proof and a basis when occupied after the cut-off; PII (members, contact, ID) is restricted; a unit
cannot have two active final allotments — a conflicting allotment needs an override reason and override approval, and supersedes the
earlier one in the same transaction; handover needs proof. Parking: two overlapping confirmed allocations of a bay are rejected at
confirmation and on extension. MIS: employees cannot reach company payroll MIS; figures carry snapshot and denominators; small groups
suppress payroll. Dashboard: the employee dashboard returns only the signed-in employee's own records."""
from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction

from core.services import business_date
from hr.models import Employee, RehabUnit, TenantAllotment, TenantCase
from hr.tests.test_hr import attach, go, key, sky
from hr.tests.test_payroll import MONTH, freeze_last_month, hold_others, new_run, signed_config
from hr.tests.test_time import emp_with_login

pytestmark = pytest.mark.django_db
TODAY = business_date()


def case(c, expect=201, **extra):
    p = sky()
    body = {'projectId': str(p.pk), 'surveyRef': 'PAH-P4-017', 'headName': 'Ramesh Bhosale', 'originStructure': 'S-117', 'chainage': 'Km 12+340',
            'ctsNo': 'CTS 412/B', 'usage': 'residential', 'occupancy': 'tenant', 'carpetArea': '22.5', 'occupiedSince': '2009-04-01', 'cutOffDate': '2011-01-01',
            'contact': '9876501234', 'idKind': 'aadhaar', 'idLast4': '4321', 'members': [{'name': 'Sunita Bhosale', 'relation': 'spouse', 'age': 41}],
            'eligibility': 'eligible', 'entitledUsage': 'residential', 'entitledArea': '25', 'transitRent': '12000', 'shiftingAllowance': '15000', **extra}
    r = c.post('/api/v1/tenant-cases', body, format='json', **key())
    assert r.status_code == expect, r.data
    return r.data


def verified(client_for, **extra):
    redev = client_for('redev.sky')
    d = case(redev, **extra)
    attach(redev, d, 'hr.tenantcase')
    go(redev, 'tenant-cases', d, 'submit')
    return go(client_for('pm.sky'), 'tenant-cases', d, 'approve')


def allot(c, case_d, unit, expect=201, **extra):
    r = c.post('/api/v1/tenant-allotments', {'caseId': case_d['id'], 'unitId': unit['id'], 'kind': 'final', 'lotteryRef': 'Draw 3/2026', **extra}, format='json', **key())
    assert r.status_code == expect, r.data
    return r.data


def test_tenant_case_pii_eligibility_single_final_allotment_override_and_handover(client_for):
    redev, pm = client_for('redev.sky'), client_for('pm.sky')
    late = case(redev, surveyRef='PAH-P4-018', occupiedSince='2014-06-01')
    attach(redev, late, 'hr.tenantcase')
    assert go(redev, 'tenant-cases', late, 'submit', expect=422)['fieldErrors']['eligibilityNote']  # after the cut-off → basis needed
    noproof = case(redev, surveyRef='PAH-P4-019')
    assert go(redev, 'tenant-cases', noproof, 'submit', expect=409)['code'] == 'PROOF_REQUIRED'
    a = verified(client_for)
    assert a['status'] == 'approved' and a['milestones']['entitlement_approved']
    # PII: management sees a masked name and no contact / members / ID documents
    mg = client_for('mgmt').get(f"/api/v1/tenant-cases/{a['id']}").data
    assert mg['headName'] != 'Ramesh Bhosale' and 'contact' not in mg and 'members' not in mg and mg['files'] == [] and not mg['pii']
    full = redev.get(f"/api/v1/tenant-cases/{a['id']}").data
    assert full['contact'] == '9876501234' and full['idLast4'] == '4321' and full['members'][0]['name'] == 'Sunita Bhosale'
    assert client_for('line.met').get(f"/api/v1/tenant-cases/{a['id']}").status_code == 404
    assert client_for('emp.sky').get('/api/v1/tenant-cases').status_code in (200, 403)
    # rehab units
    u = redev.post('/api/v1/rehab-units', {'projectId': str(sky().pk), 'building': 'R-1', 'unitNo': '204', 'floor': '2', 'usage': 'residential', 'carpetArea': '27.88'}, format='json')
    assert u.status_code == 201, u.data
    unit = u.data
    first = allot(redev, a, unit)
    go(redev, 'tenant-allotments', first, 'submit')
    ok = go(pm, 'tenant-allotments', first, 'approve')
    assert ok['status'] == 'approved' and redev.get(f"/api/v1/rehab-units/{unit['id']}").data['status'] == 'allotted'
    # second household for the same unit: conflict needs an override reason → override authority (org admin) stage
    b = verified(client_for, surveyRef='PAH-P4-020', headName='Anil Jadhav', originStructure='S-118')
    assert allot(redev, b, unit, expect=409)['code'] == 'ALLOTMENT_CONFLICT'
    ov = allot(redev, b, unit, overrideReason='Court order 14/2026: unit 204 restored to the original PAH')
    assert ov['overrideOf']['documentNo'] == first['documentNo']
    go(redev, 'tenant-allotments', ov, 'submit')
    mid = go(pm, 'tenant-allotments', ov, 'approve')
    assert mid['status'] == 'in_review'  # project approval alone cannot override
    assert TenantAllotment.objects.get(pk=first['id']).status == 'approved'
    done = go(client_for('admin'), 'tenant-allotments', ov, 'approve')
    assert done['status'] == 'approved' and TenantAllotment.objects.get(pk=first['id']).status == 'superseded'
    # the database itself refuses a second active final allotment of the unit
    with pytest.raises(IntegrityError), transaction.atomic():
        x = TenantAllotment.objects.get(pk=first['id']); x.status = 'approved'; x.save()
    # handover needs the possession proof and a receipt reference
    assert go(redev, 'tenant-allotments', done, 'handover', note='Key receipt KR-88', expect=409)['code'] == 'PROOF_REQUIRED'
    attach(redev, done, 'hr.tenantallotment')
    h = go(redev, 'tenant-allotments', done, 'handover', note='Key receipt KR-88')
    assert h['status'] == 'handed_over' and RehabUnit.objects.get(pk=unit['id']).status == 'handed_over'
    assert TenantCase.objects.get(pk=b['id']).milestones['handed_over']['note'] == 'Key receipt KR-88'
    # Ask Span: officer sees cases (masked for management)
    from assistant.tools import run as tool
    from iam.models import User
    rows = tool(User.objects.get(username='mgmt'), 'search_hr_property', {'kind': 'tenant_cases'})
    assert rows and all(r['headName'] != 'Ramesh Bhosale' for r in rows)


def test_parking_overlap_rejected_at_confirmation_and_on_extension(client_for):
    e, _ = emp_with_login(client_for)
    op = client_for('parking')
    mk = lambda code, cat='car': op.post('/api/v1/parking/bay', {'entityId': e['entityId'], 'building': 'Apicon House', 'level': 'B1', 'code': code, 'category': cat}, format='json')
    bay = mk('B1-01').data
    assert mk('B1-01').status_code == 409 and mk('B1-02', 'two_wheeler').status_code == 201
    me = client_for('emp.sky')
    body = {'bayId': bay['id'], 'partyKind': 'employee', 'vehicleNo': 'MH 12 AB 1234', 'vehicleKind': 'car', 'startDate': str(TODAY), 'endDate': str(TODAY + timedelta(days=30))}
    assert me.post('/api/v1/parking', {**body, 'vehicleNo': 'XYZ'}, format='json', **key()).status_code == 422
    assert me.post('/api/v1/parking', {**body, 'vehicleKind': 'two_wheeler'}, format='json', **key()).status_code == 422  # wrong bay type
    mine = me.post('/api/v1/parking', body, format='json', **key()).data
    assert mine['vehicleNo'] == 'MH12AB1234' and mine['employee']['id'] == e['id']
    other = op.post('/api/v1/parking', {**body, 'partyKind': 'contractor', 'partyName': 'Gammon crane operator', 'vehicleNo': 'MH04CD5678',
                                        'startDate': str(TODAY + timedelta(days=10)), 'endDate': str(TODAY + timedelta(days=20))}, format='json', **key()).data
    later = op.post('/api/v1/parking', {**body, 'partyKind': 'contractor', 'partyName': 'L&T supervisor', 'vehicleNo': 'MH04EF9012',
                                        'startDate': str(TODAY + timedelta(days=40)), 'endDate': str(TODAY + timedelta(days=60))}, format='json', **key()).data
    for d, c in ((mine, me), (other, op), (later, op)): go(c, 'parking', d, 'submit')
    hr = client_for('hr.admin')
    assert go(me, 'parking', mine, 'approve', expect=403)
    assert go(hr, 'parking', mine, 'approve')['status'] == 'approved'
    assert go(hr, 'parking', other, 'approve', expect=409)['code'] == 'BAY_OVERLAP'  # overlapping confirmed allocation rejected
    assert go(hr, 'parking', later, 'approve')['status'] == 'approved'
    cur = hr.get(f"/api/v1/parking/{mine['id']}").data
    r = hr.post(f"/api/v1/parking/{mine['id']}/transitions", {'expectedVersion': cur['version'], 'action': 'extend', 'endDate': str(TODAY + timedelta(days=45))}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'BAY_OVERLAP'  # extension checked by the same rule
    r = hr.post(f"/api/v1/parking/{mine['id']}/transitions", {'expectedVersion': cur['version'], 'action': 'extend', 'endDate': str(TODAY + timedelta(days=35)), 'note': 'Pier P5 pour'}, format='json')
    assert r.status_code == 200 and r.data['endDate'] == TODAY + timedelta(days=35) and r.data['history'][-1]['action'] == 'extended'
    av = op.get(f'/api/v1/parking/bays?from={TODAY + timedelta(days=36)}&to={TODAY + timedelta(days=38)}').data['items']
    assert next(x for x in av if x['code'] == 'B1-01')['state'] == 'free'
    rel = go(me, 'parking', r.data, 'release', note='Transferred to site')
    assert rel['status'] == 'released' and rel['endDate'] == TODAY
    assert [x['documentNo'] for x in me.get('/api/v1/parking').data['items']] == [mine['documentNo']]  # employee sees only own


def test_mis_restricted_aggregation_and_dashboard_returns_only_own_records(client_for):
    e, _ = emp_with_login(client_for)
    freeze_last_month(client_for, e)
    signed_config(client_for, e['entityId'])
    p = client_for('payroll')
    run = hold_others(p, new_run(p, e['entityId']), {e['id']})
    go(p, 'payroll-runs', run, 'submit')
    go(client_for('payroll.checker'), 'payroll-runs', run, 'approve')
    go(client_for('finance.checker'), 'payroll-runs', run, 'post')
    go(p, 'payroll-runs', run, 'publish')
    # employees and project managers cannot reach company MIS
    for u in ['emp.sky', 'line.sky', 'pm.sky']: assert client_for(u).get('/api/v1/hr-mis').status_code == 403
    hr = client_for('hr.admin')
    d = hr.get(f'/api/v1/hr-mis?entity={e["entityId"]}&from={MONTH}&to={MONTH}').data
    m = d['months'][0]
    assert d['asOf'] and d['payrollVisible'] and m['closing'] >= 1 and m['attritionDenominator'] and m['employeeDays'] > 0 and m['attendancePct']
    assert m['payroll'] and m['payroll'].get('suppressed')  # only one salaried employee in the run → never shown as a total
    assert all(r['payroll'] is None or r['payroll'].get('suppressed') for r in d['breakdown'] if r['headcount'] < 3)
    aud = client_for('auditor').get(f'/api/v1/hr-mis?entity={e["entityId"]}&from={MONTH}&to={MONTH}').data
    assert not aud['payrollVisible'] and 'payroll' not in aud['months'][0]
    assert hr.get(f'/api/v1/hr-mis/export?entity={e["entityId"]}&from={MONTH}&to={MONTH}').status_code == 200
    # dashboard: the employee gets only their own records; no queue / exceptions
    me = client_for('emp.sky').get('/api/v1/hr-dashboard').data
    assert me['self']['employee']['id'] == e['id'] and me['queue'] == [] and me['exceptions'] == []
    slip = me['self']['payslips'][0]
    assert slip['link'].startswith('/hr/payslips/')
    other = Employee.objects.exclude(pk=e['id']).filter(status='active').first()
    assert other is None or client_for('emp.sky').get(f"/api/v1/employees/{other.pk}").status_code == 404
    hd = hr.get('/api/v1/hr-dashboard').data
    assert hd['self'] is None and 'mis' in hd['widgets'] and isinstance(hd['exceptions'], list)
    assert client_for('line.sky').get('/api/v1/hr-dashboard').data['exceptions'] == []
