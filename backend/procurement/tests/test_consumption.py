"""PR-20 acceptance: WBS consumption = posted issues − posted returns; inter-store transfers and in-transit stock are never
consumption; variance against the frozen estimate splits into consumption and price; approved estimates are frozen and a new
approved revision supersedes the old one."""
import uuid
from decimal import Decimal

import pytest

from core.models import Project
from procurement.models import MaterialEstimate
from procurement.tests.test_issues import demand, it, reserve
from procurement.tests.test_stock import opening
from procurement.tests.test_transfers import dispatched

pytestmark = pytest.mark.django_db


def _sky():
    return Project.objects.get(code='SKY')


def _line(line, qty='20', rate='90'):
    return {'wbsId': str(line.wbs_id), 'itemId': str(line.item_id), 'qty': qty, 'rate': rate, 'norm': 'Pier P3 cage per BBS'}


def _estimate(client_for, lines, basis='Bar bending schedule rev A'):
    p = _sky();pl, pm = client_for('planner.sky'), client_for('pm.sky')
    r = pl.post(f'/api/v1/projects/{p.pk}/material-estimates', {'basis': basis, 'lines': lines}, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert r.status_code == 201, r.data
    r = pl.post(f"/api/v1/material-estimates/{r.data['id']}/transitions", {'action': 'submit', 'expectedVersion': r.data['version']}, format='json')
    assert r.status_code == 200, r.data
    r = pm.post(f"/api/v1/material-estimates/{r.data['id']}/transitions", {'action': 'approve', 'expectedVersion': r.data['version'], 'note': 'Baseline agreed'}, format='json')
    assert r.status_code == 200, r.data
    return r.data


def _issue(client_for, lot, line, qty):
    i = reserve(client_for, lot, line, qty);assert i.status_code == 201, i.data
    r = it(client_for('eng.sky'), i.data, 'confirm');assert r.status_code == 200, r.data
    return r.data


def _report(c, **q):
    return c.get(f'/api/v1/projects/{_sky().pk}/consumption?' + '&'.join(f'{k}={v}' for k, v in q.items()))


def test_transfers_and_transit_are_not_consumption(seeded, client_for):
    lot = opening(client_for);_, line = demand(client_for)
    _estimate(client_for, [_line(line)])
    dispatched(client_for, lot)  # 20 in transit to MET, never received
    _issue(client_for, lot, line, '15')
    d = _report(client_for('pm.sky')).data
    row = next(r for r in d['rows'] if r['itemId'] == str(line.item_id))
    assert row['netQty'] == '15' and row['issuedQty'] == '15' and row['status'] == 'within' and row['usagePct'] == '75.00'
    pos = next(p for p in d['items'] if p['itemId'] == str(line.item_id))
    assert pos['consumed'] == '15' and pos['transferredOut'] == '20' and pos['inTransitOut'] == '20'
    assert pos['onHand'] == '65'


def test_variance_splits_into_consumption_and_price(seeded, client_for):
    lot = opening(client_for);_, line = demand(client_for)
    est = _estimate(client_for, [_line(line, '20', '90')])
    issue = _issue(client_for, lot, line, '25')  # lot valued at 100 / unit
    d = _report(client_for('pm.sky')).data
    row = next(r for r in d['rows'] if r['itemId'] == str(line.item_id))
    # actual 25 × 100 = 2500 vs estimate 20 × 90 = 1800 → consumption (25−20)×90 = 450, price (100−90)×25 = 250
    assert row['actualCost'] == '2500.00' and row['estAmount'] == '1800.00'
    assert row['consumptionVariance'] == '450.00' and row['priceVariance'] == '250.00' and row['totalVariance'] == '700.00'
    assert row['status'] == 'over' and d['totals']['over'] == 1 and d['estimate']['id'] == est['id']
    # a return reduces consumption at its posted value
    s = client_for('store.sky');cur = s.get(f"/api/v1/material-issues/{issue['id']}").data
    ret = s.post(f"/api/v1/material-issues/{issue['id']}/returns", {'expectedVersion': cur['version'], 'qty': '5', 'condition': 'accepted', 'reason': 'Unused'},
                 format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert ret.status_code == 201, ret.data
    ok = client_for('checker.sky').post(f"/api/v1/material-returns/{ret.data['id']}/transitions", {'action': 'approve', 'expectedVersion': ret.data['version'], 'note': 'Inspected'}, format='json')
    assert ok.status_code == 200, ok.data
    row = next(r for r in _report(client_for('pm.sky')).data['rows'] if r['itemId'] == str(line.item_id))
    assert row['netQty'] == '20' and row['returnedQty'] == '5' and row['consumptionVariance'] == '0.00' and row['priceVariance'] == '200.00'


def test_approved_estimate_is_frozen_and_superseded(seeded, client_for):
    _, line = demand(client_for)
    first = _estimate(client_for, [_line(line, '20', '90')])
    pl = client_for('planner.sky')
    frozen = pl.patch(f"/api/v1/material-estimates/{first['id']}", {'expectedVersion': first['version'], 'basis': 'x', 'lines': [_line(line, '1', '1')]}, format='json')
    assert frozen.status_code in (403, 409)
    p = _sky()
    draft = pl.post(f'/api/v1/projects/{p.pk}/material-estimates', {'basis': 'Design change DC-04'}, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert draft.status_code == 201, draft.data
    assert draft.data['revision'] == first['revision'] + 1 and len(draft.data['lines']) == 1  # copied from the approved revision
    again = pl.post(f'/api/v1/projects/{p.pk}/material-estimates', {'basis': 'dup'}, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert again.status_code == 409 and again.data['code'] == 'OPEN_REVISION'
    upd = pl.patch(f"/api/v1/material-estimates/{draft.data['id']}", {'expectedVersion': draft.data['version'], 'basis': 'Design change DC-04',
                                                                     'lines': [_line(line, '30', '95')]}, format='json')
    assert upd.status_code == 200 and upd.data['total'] == '2850.00'
    r = pl.post(f"/api/v1/material-estimates/{draft.data['id']}/transitions", {'action': 'submit', 'expectedVersion': upd.data['version']}, format='json')
    assert pl.post(f"/api/v1/material-estimates/{draft.data['id']}/transitions", {'action': 'approve', 'expectedVersion': r.data['version']}, format='json').status_code in (403, 409)
    r = client_for('pm.sky').post(f"/api/v1/material-estimates/{draft.data['id']}/transitions", {'action': 'approve', 'expectedVersion': r.data['version'], 'note': 'DC-04'}, format='json')
    assert r.status_code == 200 and r.data['status'] == 'approved'
    old = MaterialEstimate.objects.get(pk=first['id'])
    assert old.status == 'superseded' and old.total == Decimal('1800.00') and old.lines.get().qty == Decimal('20')
    d = _report(client_for('pm.sky')).data
    assert d['estimate']['id'] == draft.data['id'] and len(d['revisions']) == 2
    hist = _report(client_for('pm.sky'), estimate=first['id']).data
    assert hist['estimate']['revision'] == first['revision'] and hist['rows'][0]['estQty'] == '20'
    untouched = d['rows'][0]  # nothing issued yet: balance to consume, never a "saving"
    assert untouched['status'] == 'not_started' and untouched['consumptionVariance'] is None and untouched['balanceQty'] == '30'
    assert d['totals']['notStarted'] == 1 and d['totals']['consumptionVariance'] == '0.00'


def test_scope_and_export(seeded, client_for):
    lot = opening(client_for);_, line = demand(client_for)
    _estimate(client_for, [_line(line)])
    _issue(client_for, lot, line, '10')
    p = _sky()
    assert _report(client_for('vendor.ganesh')).status_code == 404
    assert _report(client_for('store.met')).status_code == 404
    assert client_for('store.met').get(f'/api/v1/projects/{p.pk}/material-estimates').status_code == 404
    assert _report(client_for('auditor')).status_code == 200
    resp = client_for('pm.sky').get(f'/api/v1/projects/{p.pk}/consumption/export')
    assert resp.status_code == 200
    text = b''.join(resp.streaming_content).decode('utf-8-sig')
    assert 'Net consumed qty' in text and 'transfers and in-transit stock are not consumption' in text
    assert client_for('pm.sky').get(f'/api/v1/projects/{p.pk}/consumption?dateFrom=2030-01-02&dateTo=2030-01-01').status_code == 422
