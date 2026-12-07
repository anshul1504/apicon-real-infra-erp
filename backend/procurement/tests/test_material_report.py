"""PR-18 acceptance: purchases bought in another UOM convert with the snapshot frozen at GRN posting; draft movements are
excluded; internal transfers stay distinct from purchases and consumption; every row balances; scope limits rows."""
import csv
import io
from decimal import Decimal

import pytest

from core.models import Project
from masters.models import Uom, UomConversion
from procurement.models import GoodsReceiptLine, StockEvent
from procurement.tests.test_issues import demand, it, reserve
from procurement.tests.test_receipts import released, receipt, rt
from procurement.tests.test_stock import opening
from procurement.tests.test_transfers import dispatched, post_receipt, receipt as transfer_receipt

pytestmark = pytest.mark.django_db


def _get(c, **q):
    p = Project.objects.get(code='SKY')
    q = {'entity': str(p.entity_id), **q}
    return c.get('/api/v1/material-report?' + '&'.join(f'{k}={v}' for k, v in q.items()))


def _row(data, item_id, project_code):
    return next(r for r in data['rows'] if r['itemId'] == str(item_id) and r['project'] == project_code)


def test_purchase_uom_uses_frozen_conversion_snapshot(seeded, client_for):
    p = released(client_for, 'uom-snapshot')
    r = receipt(client_for, p, 'DC-UOM', '2500').data
    ln = GoodsReceiptLine.objects.get(receipt_id=r['id'])
    kg = Uom.objects.get(org=ln.item.org, code='KG')
    conv = UomConversion.objects.create(item=ln.item, from_uom=kg, to_uom=ln.item.base_uom, factor=Decimal('0.001'))
    GoodsReceiptLine.objects.filter(pk=ln.pk).update(uom=kg)  # bought in KG, stocked in the item base UOM (MT)
    rt(client_for('store.sky'), r, 'submit')
    assert rt(client_for('checker.sky'), r, 'approve', 'Counted by weighbridge slip').status_code == 200
    ln.refresh_from_db()
    assert ln.base_factor == Decimal('0.001') and ln.base_qty == Decimal('2.5')
    store = client_for('store.sky')
    before = _get(store, item=ln.item_id).data
    row = _row(before, ln.item_id, 'SKY')
    assert row['uom'] == ln.item.base_uom.code and Decimal(row['purchase']) == Decimal('2.5') and row['balanced']
    assert not [e for e in before['exceptions'] if e['type'] == 'conversion_changed']
    # Master conversion edited later: history keeps the snapshot and the change is surfaced as an exception.
    conv.factor = Decimal('0.002');conv.save(update_fields=['factor'])
    after = _get(store, item=ln.item_id).data
    assert Decimal(_row(after, ln.item_id, 'SKY')['purchase']) == Decimal('2.5')
    ex = [e for e in after['exceptions'] if e['type'] == 'conversion_changed']
    assert len(ex) == 1 and ex[0]['documentNo'] == r['documentNo'] and ex[0]['link'] == f"/procurement/grn/{r['id']}"
    mv = [m for m in after['movements'] if m['category'] == 'purchase']
    assert mv and Decimal(mv[0]['qty']) == Decimal('2.5')


def test_transfers_stay_distinct_drafts_excluded_and_rows_balance(seeded, client_for):
    lot = opening(client_for)  # 100 accepted at SKY via approved count adjustment
    m, line = demand(client_for)
    issue = reserve(client_for, lot, line, '15').data
    assert it(client_for('eng.sky'), issue, 'confirm').status_code == 200
    draft = reserve(client_for, lot, line, '5').data  # reserved only: never a movement
    assert draft['status'] == 'reserved'
    obj = dispatched(client_for, lot)  # 20 dispatched to MET
    post_receipt(client_for, transfer_receipt(client_for, obj).data)  # 18 received, 2 in transit
    buyer = client_for('buyer')
    d = _get(buyer, item=lot.item_id).data
    sky, met = _row(d, lot.item_id, 'SKY'), _row(d, lot.item_id, 'MET')
    assert Decimal(sky['adjustment']) == 100 and Decimal(sky['issue']) == -15 and Decimal(sky['transfer_out']) == -20
    assert Decimal(sky['purchase']) == 0 and Decimal(sky['closing']) == 65 and Decimal(sky['inTransitOut']) == 2
    assert Decimal(sky['reserved']) == 5 and Decimal(sky['available']) == 60
    assert Decimal(met['transfer_in']) == 18 and Decimal(met['purchase']) == 0 and Decimal(met['issue']) == 0 and Decimal(met['closing']) == 18
    assert all(r['balanced'] for r in d['rows'])
    total = next(u for u in d['totals']['units'] if u['uom'] == sky['uom'])
    assert Decimal(total['transfer_in']) + Decimal(total['transfer_out']) == -2  # net of the inter-site move = goods still in transit
    cats = {x['category'] for x in d['movements']}
    assert {'adjustment', 'issue', 'transfer_out', 'transfer_in'} <= cats and 'qc' not in cats
    # Period: from tomorrow onwards everything is opening; nothing moves in the window.
    from core.services import business_date
    today = business_date().isoformat()
    window = _get(buyer, item=lot.item_id, dateFrom=today, dateTo=today).data
    assert Decimal(_row(window, lot.item_id, 'SKY')['opening']) == 0
    assert _get(buyer, dateFrom=today, dateTo='2000-01-01').status_code == 422
    # Export carries the identical rows, formula-safe.
    resp = buyer.get(f"/api/v1/material-report/export?entity={d['filters']['entity']}&item={lot.item_id}")
    assert resp.status_code == 200
    text = b''.join(resp.streaming_content).decode('utf-8-sig')
    body = list(csv.reader(io.StringIO('Item group,' + text.split('\nItem group,', 1)[1])))[1:]
    assert len(body) == len(d['rows'])
    assert all(not cell.startswith('=') for line in csv.reader(io.StringIO(text)) for cell in line)


def test_scope_and_access(seeded, client_for):
    lot = opening(client_for)
    obj = dispatched(client_for, lot)
    post_receipt(client_for, transfer_receipt(client_for, obj).data)
    # Store keeper of SKY sees SKY rows only, never MET stock.
    sky = _get(client_for('store.sky')).data
    assert sky['rows'] and all(r['project'] == 'SKY' for r in sky['rows'])
    assert all(o['label'].startswith('SKY') for o in sky['options']['sites'])
    # Roles without the grant (QA inspector, vendor) get 404.
    assert _get(client_for('qa.sky')).status_code == 404
    assert _get(client_for('vendor.ganesh')).status_code == 404
    # Auditor sees both projects.
    assert {r['project'] for r in _get(client_for('auditor')).data['rows']} >= {'SKY', 'MET'}
    assert StockEvent.objects.filter(source_key__startswith='transfer_in:').exists()
