"""MC-01–10 acceptance: one asset identity per owned machine, versioned specs never rewrite earlier logs, overlapping
confirmed bookings rejected, rental exception approval, heavy-lift certificates block booking, negative meter delta needs a
reviewed reset (service due recomputed openly), open breakdown excludes dispatch, fuel issue = one inventory debit (no
quarantine stock), repair closes only with a permitted verifier + readiness, work order close creates one cost event."""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from core.models import OutboxEvent, Project
from core.services import business_date
from iam.models import User
from plant.models import Machine, MachineLog, MachineBooking
from procurement.models import StockEvent
from vendors.models import Vendor

pytestmark = pytest.mark.django_db
TODAY = business_date()
NOW = timezone.now()


def key(): return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}
def sky(): return Project.objects.get(code='SKY')
def iso(dt): return dt.isoformat()


def go(c, path, d, action, note='', expect=200, **extra):
    cur = c.get(f'/api/v1/{path}/{d["id"]}').data
    r = c.post(f'/api/v1/{path}/{d["id"]}/transitions', {'expectedVersion': cur['version'], 'action': action, 'note': note, **extra}, format='json')
    assert r.status_code == expect, r.data
    return r.data


def machine(client_for, code='EX-01', category='excavator', ownership='owned', asset=None, activate=True, expect=201, **extra):
    p = sky(); c = client_for('plant.sky')
    body = {'entityId': str(p.entity_id), 'projectId': str(p.pk), 'code': code, 'name': f'{code} machine', 'category': category, 'ownership': ownership,
            'currentMeter': '1200', 'serviceIntervalHours': 250, 'serviceIntervalDays': 90, 'insuranceValidTo': str(TODAY + timedelta(days=300)), **extra}
    if ownership == 'owned' and asset is not None: body['assetId'] = asset['id']
    if ownership == 'rented':
        v = Vendor.objects.filter(entity_id=p.entity_id, status='active').first()
        body.update({'vendorId': str(v.pk), 'agreementRef': 'HO/PL/2026/77', 'rentalFrom': str(TODAY - timedelta(days=10)), 'rentalTo': str(TODAY + timedelta(days=20)),
                     'rentalRate': '2400', 'rateBasis': 'hour'})
    r = c.post('/api/v1/machines', body, format='json', **key())
    assert r.status_code == expect, r.data
    if expect != 201 or not activate: return r.data
    go(c, 'machines', r.data, 'submit')
    m = go(client_for('pm.sky'), 'machines', r.data, 'approve')
    assert m['status'] == 'active' and m['availability'] == 'available'
    return m


def owned_asset(client_for, tag):
    from assets.tests.test_assets import asset
    return asset(client_for, tag=tag, category='other', cost='4500000', commission=False)


def spec(client_for, m, norm='12', expect_status='active', **extra):
    c = client_for('plant.sky')
    r = c.post('/api/v1/machine-specs', {'machineId': m['id'], 'capacity': '0.9', 'capacityUnit': 'm³ bucket', 'fuelType': 'diesel', 'tankLitres': '300',
                                          'fuelNorm': norm, 'tolerancePct': '20', 'meterUnit': m['meterUnit'], **extra}, format='json', **key())
    assert r.status_code == 201, r.data
    go(c, 'machine-specs', r.data, 'submit')
    sp = go(client_for('maint.checker'), 'machine-specs', r.data, 'approve')
    assert sp['status'] == expect_status
    return sp


def booking(client_for, m, start, hours=8, user='plant.sky', **extra):
    c = client_for(user)
    r = c.post('/api/v1/machine-bookings', {'machineId': m['id'], 'projectId': str(sky().pk), 'activity': 'Pier P4 pile cap excavation',
                                             'startAt': iso(start), 'endAt': iso(start + timedelta(hours=hours)), **extra}, format='json', **key())
    assert r.status_code == 201, r.data
    return r.data


def log(client_for, m, start, end, fuel, user='operator.sky', expect=201, day=TODAY):
    r = client_for(user).post('/api/v1/machine-logs', {'machineId': m['id'], 'logDate': str(day), 'startMeter': str(start), 'endMeter': str(end),
                                                       'fuelLitres': str(fuel), 'activity': 'Excavation'}, format='json', **key())
    assert r.status_code == expect, r.data
    return r.data


def test_owned_machine_keeps_one_asset_identity_and_rental_needs_evidence(client_for):
    a = owned_asset(client_for, 'PL-EX-01')
    m = machine(client_for, 'EX-01', asset=a)
    assert m['asset']['tag'] == 'PL-EX-01' and m['meterUnit'] == 'hours'
    dup = machine(client_for, 'EX-02', asset=a, expect=409)
    assert dup['code'] in ('DUPLICATE', 'VALIDATION') or 'already machine' in str(dup)
    assert machine(client_for, 'EX-03', expect=422)['code'] == 'ASSET_REQUIRED'  # owned without asset
    r = client_for('plant.sky').post('/api/v1/machines', {'entityId': str(sky().entity_id), 'projectId': str(sky().pk), 'code': 'RT-00', 'name': 'Hired',
                                                          'category': 'excavator', 'ownership': 'rented'}, format='json', **key())
    assert r.status_code == 422 and 'vendorId' in r.data['fieldErrors']
    rt = machine(client_for, 'RT-01', ownership='rented')
    assert rt['ownership'] == 'rented' and len(client_for('plant.sky').get(f"/api/v1/machines/{rt['id']}").data['rentals']) == 1
    # Renewal appends history, earlier agreement kept.
    d = client_for('plant.sky').get(f"/api/v1/machines/{rt['id']}").data
    r = client_for('plant.sky').post(f"/api/v1/machines/{rt['id']}/renew", {'expectedVersion': d['version'], 'agreementRef': 'HO/PL/2026/77-R1',
                                                                            'rentalTo': str(TODAY + timedelta(days=90)), 'rentalRate': '2300'}, format='json')
    assert r.status_code == 200, r.data
    assert [x['kind'] for x in r.data['rentals']] == ['renewal', 'initial'] and r.data['rentalRate'] == '2300.00'
    # Heavy-lift category forces load test; RTO vehicle forces fitness.
    cr = machine(client_for, 'CR-01', category='crane', ownership='rented', activate=False)
    assert cr['loadTestRequired'] is True
    tm = machine(client_for, 'TM-01', category='transit_mixer', ownership='rented', activate=False)
    assert tm['fitnessRequired'] is True and tm['meterUnit'] == 'km'


def test_spec_revision_does_not_rewrite_logs_and_unit_change_needs_conversion(client_for):
    m = machine(client_for, 'EX-11', asset=owned_asset(client_for, 'PL-EX-11'))
    spec(client_for, m, norm='12')
    l = log(client_for, m, '1200', '1208', '120')  # 15 L/h vs norm 12 ±20 % → high consumption
    assert l['norm'] == '12.00' and l['efficiency'] == '15.000' and 'high_consumption' in l['flags']
    go(client_for('operator.sky'), 'machine-logs', l, 'submit')
    assert go(client_for('eng.sky'), 'machine-logs', l, 'approve', expect=422)['code'] == 'REVIEW_NOTE_REQUIRED'
    go(client_for('eng.sky'), 'machine-logs', l, 'approve', note='Hard strata at P4 — accepted')
    sp2 = spec(client_for, m, norm='16')
    assert sp2['revision'] == 2
    assert client_for('eng.sky').get(f"/api/v1/machine-logs/{l['id']}").data['norm'] == '12.00'  # earlier log untouched
    revs = client_for('plant.sky').get(f"/api/v1/machines/{m['id']}").data['specs']
    assert {x['revision']: x['status'] for x in revs} == {2: 'active', 1: 'superseded'}
    r = client_for('plant.sky').post('/api/v1/machine-specs', {'machineId': m['id'], 'fuelType': 'diesel', 'fuelNorm': '0.3', 'meterUnit': 'km'}, format='json', **key())
    assert r.status_code == 422 and r.data['code'] == 'CONVERSION_REQUIRED'


def test_overlap_rejected_rental_exception_and_heavy_lift_certificate(client_for):
    m = machine(client_for, 'EX-21', asset=owned_asset(client_for, 'PL-EX-21'))
    start = NOW + timedelta(days=1)
    b1 = booking(client_for, m, start)
    assert go(client_for('plant.sky'), 'machine-bookings', b1, 'confirm')['status'] == 'confirmed'
    b2 = booking(client_for, m, start + timedelta(hours=4), user='eng.sky')
    assert go(client_for('plant.sky'), 'machine-bookings', b2, 'confirm', expect=409)['code'] == 'SLOT_OVERLAP'
    b3 = booking(client_for, m, start + timedelta(hours=8))  # back-to-back is fine
    assert go(client_for('plant.sky'), 'machine-bookings', b3, 'confirm')['status'] == 'confirmed'
    # Rented machine outside agreement → exception approval by PM.
    rt = machine(client_for, 'RT-21', ownership='rented')
    late = booking(client_for, rt, NOW + timedelta(days=25))
    assert go(client_for('plant.sky'), 'machine-bookings', late, 'confirm', expect=409)['code'] == 'RENTAL_EXCEPTION_REQUIRED'
    x = go(client_for('plant.sky'), 'machine-bookings', late, 'confirm', note='Agreement extension under process — deck slab pour')
    assert x['status'] == 'in_review' and x['outsideRental'] is True
    assert go(client_for('pm.sky'), 'machine-bookings', late, 'approve')['status'] == 'confirmed'
    # Crane without valid load test cannot be booked.
    cr = machine(client_for, 'CR-21', category='crane', ownership='rented', loadTestValidTo=str(TODAY - timedelta(days=1)), loadTestCert='LT/88')
    assert 'load_test_expired' in cr['flags']
    cb = booking(client_for, cr, NOW + timedelta(days=2))
    assert go(client_for('plant.sky'), 'machine-bookings', cb, 'confirm', expect=409)['code'] == 'LOAD_TEST_EXPIRED'


def test_negative_meter_needs_reviewed_reset_and_service_due_recomputes(client_for):
    m = machine(client_for, 'EX-31', asset=owned_asset(client_for, 'PL-EX-31'))
    spec(client_for, m)
    assert m['service']['nextMeter'] == '1450.0'
    bad = log(client_for, m, '1100', '1105', '40')
    assert go(client_for('operator.sky'), 'machine-logs', bad, 'submit', expect=409)['code'] == 'METER_RESET_REQUIRED'
    neg = client_for('operator.sky').post('/api/v1/machine-logs', {'machineId': m['id'], 'logDate': str(TODAY), 'startMeter': '1210', 'endMeter': '1205'}, format='json', **key())
    assert neg.status_code == 409 and neg.data['code'] == 'NEGATIVE_METER'
    jump = log(client_for, m, '1900', '1905', '40')
    assert go(client_for('operator.sky'), 'machine-logs', jump, 'submit', expect=409)['code'] == 'ABNORMAL_JUMP'
    r = client_for('operator.sky').post('/api/v1/machine-meter-resets', {'machineId': m['id'], 'kind': 'meter_replaced', 'readingDate': str(TODAY),
                                                                         'newReading': '0', 'reason': 'Hour meter replaced after cluster failure (job card 44)'}, format='json', **key())
    assert r.status_code == 201, r.data
    go(client_for('operator.sky'), 'machine-meter-resets', r.data, 'submit')
    assert go(client_for('operator.sky'), 'machine-meter-resets', r.data, 'approve', expect=403)
    rs = go(client_for('maint.checker'), 'machine-meter-resets', r.data, 'approve')
    assert rs['oldReading'] == '1200.0' and rs['dueBefore'] == '1450.0' and rs['dueAfter'] == '250.0'  # 250 h remaining is preserved
    ok = log(client_for, m, '0', '6', '60')
    go(client_for('operator.sky'), 'machine-logs', ok, 'submit')
    go(client_for('eng.sky'), 'machine-logs', ok, 'approve')
    mm = client_for('plant.sky').get(f"/api/v1/machines/{m['id']}").data
    assert mm['currentMeter'] == '6.0' and mm['service']['nextMeter'] == '250.0'
    # Service at current reading resets next due.
    ch = client_for('plant.sky').get('/api/v1/machine-services/choices').data
    cl = next(x for x in ch['machines'] if x['id'] == m['id'])['checklist']
    for x in cl: x['result'] = 'ok'
    cl[0].update(result='attention')
    sv = client_for('plant.sky').post('/api/v1/machine-services', {'machineId': m['id'], 'serviceType': '250-hour service', 'doneOn': str(TODAY), 'meterAtService': '6',
                                                                   'checklist': cl, 'cost': '8500'}, format='json', **key()).data
    assert go(client_for('plant.sky'), 'machine-services', sv, 'submit', expect=422)['fieldErrors']['checklist']
    cl[0]['remark'] = 'Oil topped up, leak at pump flange to watch'
    sv = client_for('plant.sky').patch(f"/api/v1/machine-services/{sv['id']}", {'expectedVersion': sv['version'], 'checklist': cl}, format='json').data
    go(client_for('plant.sky'), 'machine-services', sv, 'submit')
    done = go(client_for('maint.checker'), 'machine-services', sv, 'approve')
    assert done['status'] == 'closed' and done['nextMeter'] == '256.0'


def test_open_breakdown_blocks_dispatch_until_returned_to_service(client_for):
    m = machine(client_for, 'EX-41', asset=owned_asset(client_for, 'PL-EX-41'))
    b = booking(client_for, m, NOW - timedelta(hours=1), hours=10)
    go(client_for('plant.sky'), 'machine-bookings', b, 'confirm')
    later = booking(client_for, m, NOW + timedelta(days=2))
    go(client_for('plant.sky'), 'machine-bookings', later, 'confirm')
    r = client_for('operator.sky').post('/api/v1/machine-downtime', {'machineId': m['id'], 'fault': 'Swing motor hose burst', 'severity': 'breakdown', 'cause': 'hydraulic'},
                                        format='json', **key())
    assert r.status_code == 201, r.data
    dt = r.data
    assert dt['status'] == 'open' and {x['documentNo'] for x in dt['impacted']} == {b['documentNo'], later['documentNo']}
    assert client_for('plant.sky').get(f"/api/v1/machines/{m['id']}").data['availability'] == 'breakdown'
    assert go(client_for('plant.sky'), 'machine-bookings', b, 'dispatch', expect=409)['code'] == 'MACHINE_DOWN'
    nb = booking(client_for, m, NOW + timedelta(days=5))
    assert go(client_for('plant.sky'), 'machine-bookings', nb, 'confirm', expect=409)['code'] == 'MACHINE_DOWN'
    assert go(client_for('plant.sky'), 'machine-bookings', later, 'cancel', note='Machine down — released')['status'] == 'cancelled'
    second = client_for('operator.sky').post('/api/v1/machine-downtime', {'machineId': m['id'], 'fault': 'Again'}, format='json', **key())
    assert second.status_code == 409
    go(client_for('operator.sky'), 'machine-downtime', dt, 'restore', actionTaken='Hose replaced, pressure tested', endAt=iso(timezone.now()))
    closed = go(client_for('maint.checker'), 'machine-downtime', dt, 'approve')
    assert closed['status'] == 'closed'
    assert client_for('plant.sky').get(f"/api/v1/machines/{m['id']}").data['availability'] == 'available'
    assert go(client_for('plant.sky'), 'machine-bookings', b, 'dispatch', meter='1200')['status'] == 'dispatched'
    assert client_for('plant.sky').get(f"/api/v1/machines/{m['id']}").data['availability'] == 'dispatched'


def test_fuel_issue_posts_one_inventory_debit_and_rejects_quarantine(client_for):
    from procurement.tests.test_stock import opening
    from procurement.stock import available
    lot = opening(client_for, '500')
    m = machine(client_for, 'EX-51', asset=owned_asset(client_for, 'PL-EX-51'))
    spec(client_for, m)
    s = client_for('store.sky')
    body = {'machineId': m['id'], 'lotId': str(lot.pk), 'qty': '150', 'issueDate': str(TODAY), 'receiverId': str(User.objects.get(username='operator.sky').pk)}
    r = s.post('/api/v1/machine-fuel', {**body, 'qty': '350'}, format='json', **key())
    assert r.status_code == 409 and r.data['code'] == 'OVER_TANK'
    f = s.post('/api/v1/machine-fuel', body, format='json', **key()).data
    go(s, 'machine-fuel', f, 'submit')
    assert available(lot) == Decimal('350')  # held while awaiting approval
    assert go(s, 'machine-fuel', f, 'approve', expect=403)
    posted = go(client_for('checker.sky'), 'machine-fuel', f, 'approve')
    assert posted['status'] == 'posted' and Decimal(posted['amount']) > 0
    assert StockEvent.objects.filter(source_key=f"fuel:{f['id']}").count() == 1 and available(lot) == Decimal('350')
    assert OutboxEvent.objects.filter(source_event_id=f"fuel:{f['id']}", topic='machine.fuel_issued').count() == 1
    # Quarantine-only lot cannot be issued.
    StockEvent.objects.create(lot=lot, condition='accepted', qty=-350, unit_cost=100, source_key='test:out', actor=lot.created_by)
    StockEvent.objects.create(lot=lot, condition='quarantine', qty=100, unit_cost=100, source_key='test:q', actor=lot.created_by)
    q = s.post('/api/v1/machine-fuel', {**body, 'qty': '10'}, format='json', **key())
    assert q.status_code == 409 and q.data['code'] == 'LOT_NOT_ACCEPTED'
    rec = client_for('plant.sky').get('/api/v1/machine-fuel/reconcile').data['items']
    assert next(x for x in rec if x['machine'] == 'EX-51')['issued'] == '150.00'


def test_repair_closes_only_with_permitted_verifier_and_readiness(client_for):
    from procurement.tests.test_stock import opening
    lot = opening(client_for, '20')
    m = machine(client_for, 'EX-61', asset=owned_asset(client_for, 'PL-EX-61'))
    dt = client_for('operator.sky').post('/api/v1/machine-downtime', {'machineId': m['id'], 'fault': 'Final drive noise', 'cause': 'mechanical'}, format='json', **key()).data
    p = client_for('plant.sky')
    r = p.post('/api/v1/machine-repairs', {'machineId': m['id'], 'downtimeId': dt['id'], 'fault': 'Final drive bearing replacement', 'estimateParts': '45000',
                                          'estimateLabour': '12000'}, format='json', **key()).data
    go(p, 'machine-repairs', r, 'submit')
    go(client_for('pm.sky'), 'machine-repairs', r, 'approve')
    part = go(client_for('store.sky'), 'machine-repairs', r, 'issue_part', lotId=str(lot.pk), qty='4')
    assert part['status'] == 'in_progress' and Decimal(part['totals']['partsIssued']) > 0
    assert StockEvent.objects.filter(source_key__startswith=f"repair:{r['id']}:").count() == 1
    assert go(p, 'machine-repairs', r, 'complete', workDone='Bearing and seals replaced', labourCost='11000', expect=422)['fieldErrors'].get('readiness')
    go(p, 'machine-repairs', r, 'complete', workDone='Bearing and seals replaced', labourCost='11000', readiness='fit')
    assert go(client_for('eng.sky'), 'machine-repairs', r, 'verify', expect=403)
    assert go(p, 'machine-repairs', r, 'verify', expect=403)  # completer cannot verify (and has no grant)
    done = go(client_for('maint.checker'), 'machine-repairs', r, 'verify', note='Trial run 30 min OK')
    assert done['status'] == 'closed' and done['readiness'] == 'fit'
    assert client_for('plant.sky').get(f"/api/v1/machine-downtime/{dt['id']}").data['status'] == 'closed'
    assert client_for('plant.sky').get(f"/api/v1/machines/{m['id']}").data['availability'] == 'available'
    assert OutboxEvent.objects.filter(source_event_id=f"mrj:{r['id']}:cost").count() == 1


def test_work_order_books_slot_and_close_creates_one_cost_event(client_for):
    from projects.models import WbsNode
    m = machine(client_for, 'RT-71', ownership='rented')
    wbs = WbsNode.objects.filter(project=sky()).first()
    p = client_for('plant.sky')
    w = p.post('/api/v1/machine-work-orders', {'machineId': m['id'], 'projectId': str(sky().pk), 'wbsId': str(wbs.pk), 'jobType': 'operation', 'activity': 'P5 pile boring support',
                                               'plannedStart': iso(NOW - timedelta(hours=1)), 'plannedEnd': iso(NOW + timedelta(hours=9)), 'estQty': '10'}, format='json', **key()).data
    assert w['rate'] == '2400.00' and w['rateBasis'] == 'hour'
    go(p, 'machine-work-orders', w, 'submit')
    ap = go(client_for('pm.sky'), 'machine-work-orders', w, 'approve')
    assert ap['status'] == 'approved' and ap['booking']['status'] == 'confirmed'
    clash = booking(client_for, m, NOW + timedelta(hours=2))
    assert go(p, 'machine-bookings', clash, 'confirm', expect=409)['code'] == 'SLOT_OVERLAP'
    future = booking(client_for, m, NOW + timedelta(days=3))
    go(p, 'machine-bookings', future, 'confirm')
    go(p, 'machine-work-orders', w, 'dispatch', meter='1200')
    closed = go(p, 'machine-work-orders', w, 'close', actualQty='9.5', otherCharges='3000', chargesNote='Shifting from yard')
    assert closed['status'] == 'closed' and closed['cost'] == '25800.00' and closed['costPosted']
    assert OutboxEvent.objects.filter(topic='machine.work_cost', source_event_id=f"mwo:{w['id']}:cost").count() == 1
    assert go(p, 'machine-work-orders', w, 'close', actualQty='1', expect=409)
    assert MachineBooking.objects.get(pk=future['id']).status == 'confirmed'  # future bookings untouched
    assert MachineBooking.objects.get(pk=ap['booking']['id']).status == 'closed'


def test_assistant_search_plant_is_scoped_and_lists_due_machines(client_for):
    from assistant.tools import run
    m = machine(client_for, 'RT-81', ownership='rented', insuranceValidTo=str(TODAY + timedelta(days=5)))
    rows = run(User.objects.get(username='pm.sky'), 'search_plant', {'kind': 'machines', 'dueOnly': True})
    hit = next(r for r in rows if r['code'] == 'RT-81')
    assert 'insurance_due' in hit['flags'] and hit['ownership'] == 'rented' and hit['link'] == f"/plant/machines/{m['id']}"
    log(client_for, m, '1200', '1206', '60')
    assert run(User.objects.get(username='operator.sky'), 'search_plant', {'kind': 'logs', 'text': 'RT-81'})[0]['machine'] == 'RT-81'
    assert run(User.objects.get(username='labour.sky'), 'search_plant', {'kind': 'machines'}) == []
