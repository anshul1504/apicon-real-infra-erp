"""Client free-issue material register: approved schedule, department vouchers into QC as client-owned zero-value stock,
separate valuation / FIFO, project-bound, returns to the department, position identity and frozen reconciliation
statements with permissible wastage and penal recovery."""
import uuid
from decimal import Decimal
from datetime import timedelta
from core.services import business_date

import pytest

from core.models import Project
from masters.models import Bin, Item
from procurement.models import FreeIssueSchedule, MaterialIssue, QualityInspection, StockEvent, StockLot
from procurement.receipts import balance
from procurement.tests.test_issues import demand, it, reserve
from procurement.tests.test_raw_quality import certificate, qt, save
from procurement.tests.test_stock import opening
from procurement.tests.test_transfers import create as transfer_create

pytestmark = pytest.mark.django_db
K = lambda: str(uuid.uuid4())


def _sky():
    return Project.objects.get(code='SKY')


def _steel():
    return Item.objects.get(code='STL-TMT25')


def _bin():
    return Bin.objects.get(warehouse__project__code='SKY', code='RECEIVING')


def _schedule(client_for, agreed='500', approve=True):
    p = _sky();pl, pm = client_for('planner.sky'), client_for('pm.sky')
    body = {'department': 'PWD NH Division-II', 'agreementRef': 'PWD/NH/2026/14', 'clause': 'GCC clause 42', 'depot': 'Divisional store, Sikar',
            'lines': [{'itemId': str(_steel().pk), 'agreedQty': agreed, 'issueRate': '60', 'wastagePct': '3', 'penalRate': '120'}]}
    r = pl.post(f'/api/v1/projects/{p.pk}/free-issue', body, format='json', HTTP_IDEMPOTENCY_KEY=K());assert r.status_code == 201, r.data
    if not approve:return r.data
    r = pl.post(f"/api/v1/free-issue/schedules/{r.data['id']}/transitions", {'action': 'submit', 'expectedVersion': r.data['version']}, format='json')
    assert r.status_code == 200, r.data
    r = pm.post(f"/api/v1/free-issue/schedules/{r.data['id']}/transitions", {'action': 'approve', 'expectedVersion': r.data['version'], 'note': 'Per agreement'}, format='json')
    assert r.status_code == 200 and r.data['status'] == 'approved', r.data
    return r.data


def _receive(client_for, fam, voucher='PWD/V-001', vq='100', rq='100', remarks=''):
    return client_for('store.sky').post(f'/api/v1/free-issue/agreements/{fam}/receipts',
        {'itemId': str(_steel().pk), 'voucherNo': voucher, 'voucherDate': str(business_date()-timedelta(days=1)), 'voucherQty': vq, 'receivedQty': rq,
         'binId': str(_bin().pk), 'batch': 'PWD-B1', 'heat': 'H-77', 'vehicle': 'RJ23GA1100', 'remarks': remarks},
        format='json', HTTP_IDEMPOTENCY_KEY=K())


def _accept(client_for, lot_id, qty):
    obj = QualityInspection.objects.get(lot_id=lot_id)
    assert obj.source_kind == 'free_issue'
    ins = client_for('qa.sky')
    assert save(ins, obj, acceptedQty=qty, rejectedQty='0', heldQty='0').status_code == 200
    certificate(client_for, obj)
    assert qt(ins, obj, 'submit').status_code == 200
    r = qt(client_for('qa.lead'), obj, 'approve');assert r.status_code == 200, r.data


def _issue(client_for, lot, line, qty):
    i = reserve(client_for, lot, line, qty);assert i.status_code == 201, i.data
    r = it(client_for('eng.sky'), i.data, 'confirm');assert r.status_code == 200, r.data
    return r.data


def _pos(c, fam):
    d = c.get(f'/api/v1/free-issue/agreements/{fam}').data
    return d, next(r for r in d['position'] if r['itemCode'] == 'STL-TMT25')


def test_receipt_into_qc_separate_valuation_and_position(seeded, client_for):
    own = opening(client_for)  # purchased stock at ₹100, older than the client lot
    draft = _schedule(client_for, approve=False)
    fam = draft['family']
    assert _receive(client_for, fam).data['code'] == 'SCHEDULE_NOT_APPROVED'
    pl = client_for('planner.sky')
    r = pl.post(f"/api/v1/free-issue/schedules/{draft['id']}/transitions", {'action': 'submit', 'expectedVersion': draft['version']}, format='json')
    assert client_for('store.sky').post(f"/api/v1/free-issue/schedules/{draft['id']}/transitions", {'action': 'approve', 'expectedVersion': r.data['version']}, format='json').status_code in (403, 404)
    client_for('pm.sky').post(f"/api/v1/free-issue/schedules/{draft['id']}/transitions", {'action': 'approve', 'expectedVersion': r.data['version'], 'note': 'ok'}, format='json')
    # shortfall needs an explanation; voucher numbers are normalised for duplicates
    assert _receive(client_for, fam, rq='98').data['code'] == 'REMARKS_REQUIRED'
    assert _receive(client_for, fam, rq='101').data['code'] == 'OVER_VOUCHER'
    rec = _receive(client_for, fam, rq='98', remarks='2 bars short in transit, noted on voucher')
    assert rec.status_code == 201, rec.data
    assert rec.data['flags'] == ['SHORT_RECEIVED'] and rec.data['qcStatus'] == 'draft'
    dup = _receive(client_for, fam, voucher='pwd v 001');assert dup.status_code == 409 and dup.data['code'] == 'DUPLICATE_VOUCHER'
    lot = StockLot.objects.get(pk=rec.data['lotId'])
    assert lot.ownership == 'client' and balance(lot, 'quarantine') == 98 and balance(lot, 'accepted') == 0
    _accept(client_for, lot.pk, '98')
    # client stock is its own FIFO pool and is never averaged with purchased stock
    _, line = demand(client_for)
    issue = _issue(client_for, lot, line, '40')
    assert MaterialIssue.objects.get(pk=issue['id']).unit_cost == 0
    own_issue = _issue(client_for, own, line, '10')
    assert MaterialIssue.objects.get(pk=own_issue['id']).unit_cost == 100
    # project-bound: cannot be transferred to another project
    t = transfer_create(client_for, lot, '5');assert t.status_code in (400, 409, 422) and t.data['code'] == 'CLIENT_MATERIAL_PROJECT_BOUND'
    # unused material handed back to the department against its acknowledgement
    s = client_for('store.sky')
    body = {'lotId': str(lot.pk), 'qty': '10', 'condition': 'accepted', 'acknowledgementNo': 'PWD/ACK/9', 'returnDate': '2026-12-05', 'reason': 'Surplus after pier P4'}
    assert s.post(f'/api/v1/free-issue/agreements/{fam}/returns', {**body, 'qty': '59'}, format='json').data['code'] == 'INSUFFICIENT_STOCK'
    ret = s.post(f'/api/v1/free-issue/agreements/{fam}/returns', body, format='json', HTTP_IDEMPOTENCY_KEY=K());assert ret.status_code == 201, ret.data
    assert s.post(f'/api/v1/free-issue/agreements/{fam}/returns', {**body, 'lotId': str(own.pk)}, format='json').data['code'] == 'INVALID_SOURCE'
    d, row = _pos(client_for('pm.sky'), fam)
    assert (row['voucherQty'], row['receivedQty'], row['shortReceivedQty'], row['consumedQty'], row['returnedToClientQty'], row['onHandQty']) == ('100', '98', '2', '40', '10', '48')
    assert row['unaccountedQty'] == '0' and row['balanceToReceive'] == '402' and row['valueAtIssueRate'] == '2400.00'
    assert d['permissions']['receive'] is False  # PM reads; stores receive
    assert client_for('store.sky').get(f'/api/v1/free-issue/agreements/{fam}').data['permissions']['receive'] is True


def test_statement_recovery_frozen_stale_and_incremental(seeded, client_for):
    fam = _schedule(client_for)['family']
    rec = _receive(client_for, fam).data
    lot = StockLot.objects.get(pk=rec['lotId']);_accept(client_for, lot.pk, '100')
    _, line = demand(client_for)
    _issue(client_for, lot, line, '60')
    pl, pm = client_for('planner.sky'), client_for('pm.sky')
    st = pl.post(f'/api/v1/free-issue/agreements/{fam}/statements', {'asOf': str(business_date()), 'basis': 'RA bill 05 — measured to date',
                 'lines': [{'itemId': str(_steel().pk), 'theoreticalQty': '50', 'norm': '120 kg/cum pier concrete'}]}, format='json', HTTP_IDEMPOTENCY_KEY=K())
    assert st.status_code == 201, st.data
    ln = st.data['lines'][0]
    # allowable 50 × 1.03 = 51.5; excess 60 − 51.5 = 8.5; recovery 8.5 × 120 = 1020
    assert (ln['allowableQty'], ln['excessQty'], ln['recovery'], st.data['totalRecovery']) == ('51.5', '8.5', '1020.00', '1020.00')
    sub = pl.post(f"/api/v1/free-issue/statements/{st.data['id']}/transitions", {'action': 'submit', 'expectedVersion': st.data['version']}, format='json')
    assert sub.status_code == 200 and sub.data['frozen'] and sub.data['fingerprint'], sub.data
    assert pl.patch(f"/api/v1/free-issue/statements/{st.data['id']}", {'expectedVersion': sub.data['version'], 'basis': 'x'}, format='json').status_code == 409
    _issue(client_for, lot, line, '5')  # stock moved after submission
    stale = pm.post(f"/api/v1/free-issue/statements/{st.data['id']}/transitions", {'action': 'approve', 'expectedVersion': sub.data['version'], 'note': 'ok'}, format='json')
    assert stale.status_code == 409 and stale.data['code'] == 'STALE_STATEMENT'
    back = pm.post(f"/api/v1/free-issue/statements/{st.data['id']}/transitions", {'action': 'return', 'expectedVersion': sub.data['version'], 'note': 'Re-submit with current issues'}, format='json')
    assert back.status_code == 200, back.data
    assert back.data['lines'][0]['excessQty'] == '13.5'  # live again while returned
    sub = pl.post(f"/api/v1/free-issue/statements/{st.data['id']}/transitions", {'action': 'submit', 'expectedVersion': back.data['version']}, format='json')
    ok = pm.post(f"/api/v1/free-issue/statements/{st.data['id']}/transitions", {'action': 'approve', 'expectedVersion': sub.data['version'], 'note': 'Recover in RA 05'}, format='json')
    assert ok.status_code == 200 and ok.data['status'] == 'approved' and ok.data['totalRecovery'] == '1620.00', ok.data
    # a stock count loss is unaccounted and recovered at penal rate; the next statement recovers only the increment
    StockEvent.objects.create(lot=lot, condition='accepted', qty=-5, unit_cost=0, source_key='adjustment:test-loss', actor=lot.created_by)
    assert pl.post(f'/api/v1/free-issue/agreements/{fam}/statements', {'asOf': str(business_date()-timedelta(days=6)), 'basis': 'Backdated', 'lines': [{'itemId': str(_steel().pk), 'theoreticalQty': '60'}]},
                   format='json').data['code'] == 'BACKDATED_STATEMENT'
    st2 = pl.post(f'/api/v1/free-issue/agreements/{fam}/statements', {'asOf': str(business_date()), 'basis': 'RA bill 06', 'lines': [{'itemId': str(_steel().pk), 'theoreticalQty': '60'}]},
                  format='json', HTTP_IDEMPOTENCY_KEY=K()).data
    l2 = st2['lines'][0]
    # allowable 61.8 → excess 3.2; unaccounted 5 → (3.2 + 5) × 120 = 984 total, increment 984 − 1620 = −636 (credit)
    assert (l2['excessQty'], l2['unaccountedQty'], st2['totalRecovery'], st2['previousRecovery'], st2['incrementalRecovery']) == ('3.2', '5', '984.00', '1620.00', '-636.00')
    assert 'UNACCOUNTED' in l2['flags'] and 'EXCESS_CONSUMPTION' in l2['flags']
    exp = client_for('auditor').get(f"/api/v1/free-issue/statements/{ok.data['id']}/export")
    text = b''.join(exp.streaming_content).decode('utf-8-sig')
    assert exp.status_code == 200 and '1620.00' in text and 'GCC' not in text and ok.data['documentNo'] in text


def test_revision_rules_and_scope(seeded, client_for):
    sch = _schedule(client_for);fam = sch['family']
    rec = _receive(client_for, fam, vq='120', rq='120').data
    pl, pm = client_for('planner.sky'), client_for('pm.sky')
    rev = pl.post(f"/api/v1/free-issue/schedules/{sch['id']}/revise", {}, format='json', HTTP_IDEMPOTENCY_KEY=K())
    assert rev.status_code == 201 and rev.data['revision'] == 1 and rev.data['family'] == fam, rev.data
    again = pl.post(f"/api/v1/free-issue/schedules/{sch['id']}/revise", {}, format='json', HTTP_IDEMPOTENCY_KEY=K())
    assert again.data['code'] == 'OPEN_REVISION'
    line = {'itemId': str(_steel().pk), 'issueRate': '60', 'wastagePct': '3', 'penalRate': '120'}
    bad = pl.patch(f"/api/v1/free-issue/schedules/{rev.data['id']}", {'expectedVersion': rev.data['version'], 'lines': [{**line, 'agreedQty': '100'}]}, format='json')
    assert bad.data['code'] == 'AGREED_BELOW_RECEIVED'
    cement = Item.objects.exclude(pk=_steel().pk).filter(org=_steel().org).first()
    drop = pl.patch(f"/api/v1/free-issue/schedules/{rev.data['id']}", {'expectedVersion': rev.data['version'],
                    'lines': [{**line, 'itemId': str(cement.pk), 'agreedQty': '10'}]}, format='json')
    assert drop.data['code'] == 'RECEIVED_MATERIAL_DROPPED'
    up = pl.patch(f"/api/v1/free-issue/schedules/{rev.data['id']}", {'expectedVersion': rev.data['version'], 'lines': [{**line, 'agreedQty': '650'}]}, format='json')
    assert up.status_code == 200, up.data
    s = pl.post(f"/api/v1/free-issue/schedules/{rev.data['id']}/transitions", {'action': 'submit', 'expectedVersion': up.data['version']}, format='json')
    pm.post(f"/api/v1/free-issue/schedules/{rev.data['id']}/transitions", {'action': 'approve', 'expectedVersion': s.data['version'], 'note': 'Supplementary agreement 1'}, format='json')
    assert FreeIssueSchedule.objects.get(pk=sch['id']).status == 'superseded'
    _, row = _pos(pm, fam);assert row['agreedQty'] == '650' and row['receivedQty'] == '120'
    # duplicate agreement on the same project must be revised, not re-created
    dup = pl.post(f'/api/v1/projects/{_sky().pk}/free-issue', {'department': 'PWD', 'agreementRef': 'pwd/nh/2026/14', 'lines': [{**line, 'agreedQty': '5'}]}, format='json')
    assert dup.data['code'] == 'DUPLICATE_AGREEMENT'
    # scope: other project PM, vendor and outsiders see nothing; auditor reads and exports
    assert client_for('pm.met').get(f'/api/v1/free-issue/agreements/{fam}').status_code == 404
    assert client_for('vendor.ganesh').get(f'/api/v1/projects/{_sky().pk}/free-issue').status_code == 404
    assert client_for('pm.met').get(f'/api/v1/free-issue/schedules/{sch["id"]}').status_code == 404
    assert client_for('auditor').get(f'/api/v1/projects/{_sky().pk}/free-issue').status_code == 200
    exp = client_for('auditor').get(f'/api/v1/free-issue/agreements/{fam}/export')
    assert exp.status_code == 200 and 'STL-TMT25' in b''.join(exp.streaming_content).decode('utf-8-sig')
    assert client_for('store.sky').get(f'/api/v1/free-issue/agreements/{fam}/export').status_code == 404
    reg = client_for('mgmt').get(f'/api/v1/projects/{_sky().pk}/free-issue').data
    assert reg['agreements'][0]['revision'] == 1 and reg['permissions']['create'] is False
    assert rec['lotNo']
