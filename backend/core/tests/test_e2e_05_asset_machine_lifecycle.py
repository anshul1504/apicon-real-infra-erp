"""E2E-05 Asset / machine lifecycle: finance-verified asset → owned machine linked to the same asset identity → approved spec →
booked slot confirmed → dispatched with meter → daily log (meter + fuel) → fuel issued from accepted store stock (one inventory
debit) → breakdown blocks dispatch → repair approved, completed, verified by maintenance checker → back to available →
eligible depreciation posts once to the books. Fuel issued vs consumed is reconciled separately from stock."""
from datetime import timedelta
from decimal import Decimal

import pytest

from accounting.models import SourceEvent
from accounting.tests.test_ledger import ent
from accounting.tests.test_payments import ready
from iam.models import User
from procurement.models import StockEvent

pytestmark = pytest.mark.django_db


def test_e2e05_asset_machine_booking_fuel_breakdown_repair_and_depreciation(client_for):
    from plant.tests.test_plant import NOW, TODAY, booking, go, key, log, machine, owned_asset, spec
    from procurement.tests.test_stock import opening
    acc, fin = ready(client_for)
    a = owned_asset(client_for, 'PL-E2E-05')
    m = machine(client_for, 'EX-E2E', asset=a)
    assert m['asset']['tag'] == 'PL-E2E-05'
    machine(client_for, 'EX-E2E-B', asset=a, expect=409)  # one asset → one machine identity
    spec(client_for, m)
    p = client_for('plant.sky')
    b = booking(client_for, m, NOW - timedelta(hours=1), hours=10)
    go(p, 'machine-bookings', b, 'confirm')
    clash = booking(client_for, m, NOW + timedelta(hours=1))
    assert go(p, 'machine-bookings', clash, 'confirm', expect=409)['code'] == 'SLOT_OVERLAP'
    assert go(p, 'machine-bookings', b, 'dispatch', meter='1200')['status'] == 'dispatched'
    lg = log(client_for, m, '1200', '1208', '90')
    # fuel from accepted diesel stock: one inventory debit, reconciled against the logged consumption
    lot = opening(client_for, '500')
    s = client_for('store.sky')
    f = s.post('/api/v1/machine-fuel', {'machineId': m['id'], 'lotId': str(lot.pk), 'qty': '100', 'issueDate': str(TODAY),
                                        'receiverId': str(User.objects.get(username='operator.sky').pk)}, format='json', **key()).data
    go(s, 'machine-fuel', f, 'submit'); assert go(client_for('checker.sky'), 'machine-fuel', f, 'approve')['status'] == 'posted'
    assert StockEvent.objects.filter(source_key=f"fuel:{f['id']}").count() == 1
    rec = next(x for x in p.get('/api/v1/machine-fuel/reconcile').data['items'] if x['machine'] == 'EX-E2E')
    assert rec['issued'] == '100.00'
    # breakdown → repair → verified → available again
    op = client_for('operator.sky')
    dt = op.post('/api/v1/machine-downtime', {'machineId': m['id'], 'fault': 'Hydraulic pump failure', 'severity': 'breakdown', 'cause': 'hydraulic'}, format='json', **key()).data
    assert p.get(f"/api/v1/machines/{m['id']}").data['availability'] == 'breakdown'
    later = booking(client_for, m, NOW + timedelta(days=4))
    assert go(p, 'machine-bookings', later, 'confirm', expect=409)['code'] == 'MACHINE_DOWN'
    r = p.post('/api/v1/machine-repairs', {'machineId': m['id'], 'downtimeId': dt['id'], 'fault': 'Pump replacement', 'estimateParts': '60000', 'estimateLabour': '8000'},
               format='json', **key()).data
    go(p, 'machine-repairs', r, 'submit'); go(client_for('pm.sky'), 'machine-repairs', r, 'approve')
    go(p, 'machine-repairs', r, 'complete', workDone='Pump replaced, pressure tested', labourCost='7500', readiness='fit')
    assert go(p, 'machine-repairs', r, 'verify', expect=403)
    assert go(client_for('maint.checker'), 'machine-repairs', r, 'verify', note='Trial run OK')['status'] == 'closed'
    assert p.get(f"/api/v1/machines/{m['id']}").data['availability'] in ('available', 'dispatched')
    # eligible depreciation of the asset behind the machine posts once and reaches the books
    c = client_for('asset.sky')
    cur = c.get(f"/api/v1/assets/{a['id']}").data
    if cur['availability'] == 'not_commissioned':
        r = c.post(f"/api/v1/assets/{a['id']}/commission", {'expectedVersion': cur['version'], 'putToUseOn': str(TODAY - timedelta(days=60))}, format='json')
        assert r.status_code == 200, r.data
    body = {'entityId': str(ent().pk), 'periodStart': str(TODAY - timedelta(days=60)), 'periodEnd': str(TODAY - timedelta(days=1))}
    run = acc.post('/api/v1/asset-depreciation', body, format='json', **key()).data
    assert any(l['tag'] == 'PL-E2E-05' and Decimal(l['charge']) > 0 for l in acc.get(f"/api/v1/asset-depreciation/{run['id']}").data['lines'])
    go(acc, 'asset-depreciation', run, 'submit'); assert go(fin, 'asset-depreciation', run, 'approve')['status'] == 'posted'
    fin.post('/api/v1/ledger/sync', {'entityId': str(ent().pk)}, format='json'); fin.post('/api/v1/ledger/sync', {'entityId': str(ent().pk)}, format='json')
    se = SourceEvent.objects.filter(source_type='assets', status='posted')
    assert se.exists() and all(x.voucher.debit_total == x.voucher.credit_total for x in se)
    assert len({x.source_key for x in se}) == se.count()
