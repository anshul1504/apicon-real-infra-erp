"""FAC-01..06 Facility O&M: lift logbook, breakdowns, ticket counter (cash short), checks, mess; roles see only their part."""
import pytest
from rest_framework.test import APIClient

from core.models import LegalEntity
from iam.models import RoleAssignment, User

pytestmark = pytest.mark.django_db


def person(role, name):
    admin = User.objects.get(username='superadmin')
    ent = LegalEntity.objects.filter(org=admin.org).order_by('code').first()
    u = User.objects.create(username=name, first_name=name, org=admin.org, email=f'{name}@example.com')
    RoleAssignment.objects.create(user=u, role_id=role, org=admin.org, entity=ent)
    c = APIClient(); c.force_authenticate(u)
    return c, u


def setup_facility(client_for):
    sa = client_for('superadmin')
    r = sa.post('/api/v1/facility/facilities', {'name': 'Station FOB', 'kind': 'fob', 'ticketRate': '10'}, format='json')
    assert r.status_code == 201, r.data
    r = sa.post('/api/v1/facility/lifts', {'facilityId': r.data['id'], 'code': 'L1'}, format='json')
    assert r.status_code == 201, r.data
    return r.data


def test_lift_shift_breakdown_and_fix(client_for):
    fac = setup_facility(client_for)
    op, _ = person('LIFT_OPERATOR', 'lift.op')
    tech, _ = person('MAINTENANCE_TECH', 'lift.tech')
    lift = fac['lifts'][0]['id']
    ov = op.get('/api/v1/facility/overview').data
    assert ov['can']['liftLog'] and not ov['can']['counter'] and not ov['can']['setup']
    r = op.post('/api/v1/facility/lift-logs', {'liftId': lift, 'checklist': {'doors': 'not_ok'}}, format='json')
    assert r.status_code == 201 and r.data['notOk'] == ['Doors']
    assert op.post('/api/v1/facility/lift-logs', {'liftId': lift}, format='json').status_code == 422  # one running shift
    r = op.post(f"/api/v1/facility/lift-logs/{r.data['id']}/close", {'trips': 42, 'expectedVersion': 1}, format='json')
    assert r.status_code == 200 and r.data['trips'] == 42 and not r.data['open']
    bd = tech.get('/api/v1/facility/breakdowns?open=1').data['items']
    assert len(bd) == 1 and bd[0]['canFix'] and 'Doors' in bd[0]['issue']  # failed check reached maintenance
    assert op.post(f"/api/v1/facility/breakdowns/{bd[0]['id']}/fix", {'actionTaken': 'x', 'expectedVersion': 1}, format='json').status_code == 403
    r = tech.post(f"/api/v1/facility/breakdowns/{bd[0]['id']}/fix", {'actionTaken': 'Door sensor cleaned', 'expectedVersion': 1}, format='json')
    assert r.status_code == 200 and r.data['status'] == 'fixed'


def test_ticket_counter_short_and_verify(client_for):
    fac = setup_facility(client_for)
    col, _ = person('TICKET_COLLECTOR', 'tc.one')
    chk, _ = person('TICKET_CHECKER', 'tc.check')
    r = col.post('/api/v1/facility/ticket-shifts', {'facilityId': fac['id'], 'openingNo': 1000}, format='json')
    assert r.status_code == 201, r.data
    r = col.post(f"/api/v1/facility/ticket-shifts/{r.data['id']}/close", {'closingNo': 1100, 'cash': '900', 'upi': '50', 'expectedVersion': 1}, format='json')
    assert r.status_code == 200 and r.data['tickets'] == 100 and r.data['expected'] == '1000.00' and r.data['short'] == '50.00'
    assert not r.data['canVerify']  # collector never verifies own cash
    # next shift cannot reuse ticket numbers
    assert col.post('/api/v1/facility/ticket-shifts', {'facilityId': fac['id'], 'openingNo': 1050}, format='json').status_code == 422
    sa = client_for('superadmin')
    r = sa.post(f"/api/v1/facility/ticket-shifts/{r.data['id']}/verify", {'expectedVersion': 2}, format='json')
    assert r.status_code == 200 and r.data['status'] == 'verified'
    r = chk.post('/api/v1/facility/ticket-checks', {'facilityId': fac['id'], 'checked': 80, 'withoutTicket': 3, 'fine': '150'}, format='json')
    assert r.status_code == 201
    assert chk.post('/api/v1/facility/ticket-shifts', {'facilityId': fac['id'], 'openingNo': 1100}, format='json').status_code == 422


def test_mess_and_designation_modules(client_for):
    from iam import job_profiles as jp
    chef, u = person('MESS_INCHARGE', 'chef.one')
    r = chef.post('/api/v1/facility/mess', {'meal': 'lunch', 'menu': 'Dal chawal', 'headcount': 40, 'cost': '2000'}, format='json')
    assert r.status_code == 201 and r.data['perHead'] == '50.00'
    assert chef.get('/api/v1/facility/mess').data['week']['plates'] == 40
    assert jp.auto('Lift Operator') == 'lift_operator' and jp.auto('Ticket Collector') == 'ticket_collector' and jp.auto('Chef') == 'chef'
    assert jp.auto('Maintenance Engineer') == 'maintenance'
    assert jp.PROFILE_MODULES['lift_operator'] == {'facility', 'hr'}
