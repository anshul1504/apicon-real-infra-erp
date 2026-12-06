"""PR-17 acceptance: vendor totals drill to exactly the scoped records that contributed; PO currency is shown beside the
consolidated base currency with the stored rate basis; period and scope filters narrow both totals and rows."""
import csv
import io
from decimal import Decimal

import pytest

from core.models import Project
from core.services import business_date
from iam.models import RoleAssignment, User
from procurement.models import AwardLine, PurchaseOrder, Quotation
from procurement.tests.test_material_billing import attachment, invoice, act as bill_act
from procurement.tests.test_purchase_returns import approve_return, create_return, dispatch, inspected, make_pass, proof

pytestmark = pytest.mark.django_db


def _trail(client_for):
    """Released PO → posted GRN → QC with 6 rejected → posted invoice for 10 accepted → 5 rejected returned to vendor."""
    lot = inspected(client_for, 'vendor-report')
    bill = invoice(client_for, lot, '10', 'VR-INV-1').data
    attachment(client_for, bill)
    assert bill_act(client_for, bill, 'submit').status_code == 200
    posted = bill_act(client_for, bill, 'approve', 'finance.checker')
    assert posted.data['status'] == 'posted', posted.data
    ret = approve_return(client_for, create_return(client_for, lot).data)
    p = make_pass(client_for, ret).data
    proof(client_for, p)
    assert dispatch(client_for, p).status_code == 200
    return lot, posted.data


def _get(c, **q):
    p = Project.objects.get(code='SKY')
    q = {'entity': str(p.entity_id), **q}
    return c.get('/api/v1/vendor-report?' + '&'.join(f'{k}={v}' for k, v in q.items()))


def _sum(rows, key):
    return sum((Decimal(r['values'][key]) for r in rows if key in r['metrics']), Decimal('0'))


def test_totals_drill_to_contributing_records_and_show_currency_basis(seeded, client_for):
    lot, bill = _trail(client_for)
    po = lot.receipt_line.receipt.gate.po
    vendor = str(po.vendor_id)
    buyer = client_for('buyer')
    r = _get(buyer, vendor=vendor)
    assert r.status_code == 200, r.data
    d = r.data
    assert d['vendor']['vendorId'] == vendor and d['baseCurrency'] == 'INR'
    flat = [row for rows in d['rows'].values() for row in rows]
    assert all(row['vendorId'] == vendor for row in flat)
    # Every money total equals the sum of the rows tagged with it.
    for m in d['metrics']:
        if m['unit'] == 'money':
            assert Decimal(d['totals'][m['key']]) == _sum(flat, m['key']), m['key']
    assert Decimal(d['totals']['invoiced']) == Decimal(bill['gross'])
    assert Decimal(d['totals']['netPayable']) == Decimal(bill['netPayable'])
    assert d['totals']['rejectedLots'] >= 1 and Decimal(d['totals']['creditPending']) > 0
    assert Decimal(d['totals']['balance']) == Decimal(d['totals']['netPayable']) - Decimal(d['totals']['credited'])
    # Quantities stay per item and UOM.
    q = next(x for x in d['qualityByItem'] if x['item'] == lot.item.name)
    assert Decimal(q['accepted']) >= 21 and Decimal(q['rejected']) >= 6 and q['uom'] == lot.uom.code
    # PO row: source quotation currency + stored FX next to INR.
    order = next(x for x in d['rows']['orders'] if x['id'] == str(po.pk))
    assert order['link'] == f'/procurement/purchase-orders/{po.pk}' and order['currency']['rateBasis'] == 'Quotation FX at bid'
    quote = Quotation.objects.get(pk=AwardLine.objects.filter(po_lines__po=po).first().quote_line.quotation_id)
    assert order['currency']['code'] == quote.currency and Decimal(order['currency']['fxRate']) == quote.fx_rate
    assert Decimal(order['currency']['sourceValue']) == (Decimal(order['values']['ordered']) / quote.fx_rate).quantize(Decimal('0.01'))
    # Drill: metric filter returns exactly the contributing records, and their sum is the headline.
    drill = _get(buyer, vendor=vendor, metric='invoiced').data
    assert [x['id'] for x in drill['rows']['invoices']] == [bill['id']] and not drill['rows']['orders']
    rej = _get(buyer, vendor=vendor, metric='rejectedLots').data
    assert rej['rows']['quality'] and all(Decimal(x['qty']['rejected']) > 0 for x in rej['rows']['quality'])
    # Summary list totals per vendor agree with the vendor detail.
    summary = next(v for v in _get(buyer).data['vendors'] if v['vendorId'] == vendor)
    assert summary['totals']['invoiced'] == d['totals']['invoiced'] and summary['totals']['ordered'] == d['totals']['ordered']


def test_period_status_and_export_apply_identical_filters(seeded, client_for):
    lot, bill = _trail(client_for)
    vendor = str(lot.receipt_line.receipt.gate.po.vendor_id)
    buyer = client_for('buyer')
    today = business_date().isoformat()
    future = _get(buyer, vendor=vendor, dateFrom='2099-01-01').data
    assert future['filters']['dateTo'] is None and all(not rows for rows in future['rows'].values())
    assert _get(buyer, vendor=vendor, dateFrom=today, dateTo='2000-01-01').status_code == 422
    closed = _get(buyer, vendor=vendor, status='closed').data
    assert all(x['status'] == 'closed' for x in closed['rows']['orders'])
    live = _get(buyer, vendor=vendor, metric='netPayable').data
    resp = buyer.get(f"/api/v1/vendor-report/export?entity={live['filters']['entity']}&vendor={vendor}&metric=netPayable")
    assert resp.status_code == 200
    text = b''.join(resp.streaming_content).decode('utf-8-sig')
    rows = list(csv.reader(io.StringIO('Section,' + text.split('\nSection,', 1)[1])))[1:]
    assert {r[2] for r in rows} == {x['documentNo'] for v in live['rows'].values() for x in v}
    assert all(not cell.startswith('=') for line in csv.reader(io.StringIO(text)) for cell in line)


def test_scope_limits_rows_and_unauthorised_users_get_404(seeded, client_for):
    lot, _ = _trail(client_for)
    vendor = str(lot.receipt_line.receipt.gate.po.vendor_id)
    p = Project.objects.get(code='SKY')
    # Store keeper has no vendor-report grant.
    assert _get(client_for('store.sky'), vendor=vendor).status_code == 404
    # A project manager of another project sees the report but no SKY records.
    pm = client_for('pm.sky')
    own = _get(pm, vendor=vendor)
    assert own.status_code == 200 and own.data['rows']['orders']
    other = Project.objects.exclude(pk=p.pk).filter(entity=p.entity).first()
    ra = RoleAssignment.objects.get(user=User.objects.get(username='pm.sky'), role_id='PROJECT_MANAGER')
    ra.all_projects = False;ra.save(update_fields=['all_projects']);ra.projects.set([other])
    narrowed = _get(client_for('pm.sky'), vendor=vendor).data
    assert all(x['projectId'] != str(p.pk) for rows in narrowed['rows'].values() for x in rows)
    assert Decimal(narrowed['totals']['ordered']) == 0
    # Auditor (entity view) sees everything; vendor portal users never reach it.
    assert _get(client_for('auditor'), vendor=vendor).status_code == 200
    assert _get(client_for('vendor.ganesh'), vendor=vendor).status_code == 404
    assert PurchaseOrder.objects.filter(vendor_id=vendor).exists()
