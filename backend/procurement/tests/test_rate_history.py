"""PR-19 acceptance: quoted, ordered and invoiced rates are kept separate per base UOM with the FX timestamp frozen;
quotes enter history only after bid opening; new rates (amendments, new quotes, master edits) never change history."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from freezegun import freeze_time

from core.models import Project
from masters.models import UomConversion
from procurement.models import MaterialRate, Quotation
from procurement.tests.test_award import _award, _cmp, _offer, _opened, _t
from procurement.tests.test_po import LATER, _approved_award, _po, _pt
from procurement.tests.test_rfq import _act
from procurement.tests.test_vendor_report import _trail

pytestmark = pytest.mark.django_db


def _get(c, **q):
    p = Project.objects.get(code='SKY')
    q = {'entity': str(p.entity_id), **q}
    return c.get('/api/v1/material-rates?' + '&'.join(f'{k}={v}' for k, v in q.items()))


def test_quotes_join_history_only_after_opening_and_kinds_stay_separate(seeded, client_for):
    ind, pub, g, w, _ = _opened(client_for, 'rate-open')
    rid = pub['id']
    assert not MaterialRate.objects.filter(kind='quoted', source_id=rid).exists()  # sealed bids never leak into history
    buyer, ap = client_for('buyer'), client_for('proc.approver')
    with freeze_time(timezone.now() + LATER):
        _act(buyer, rid, 'open')
        quoted = MaterialRate.objects.filter(kind='quoted', source_id=rid)
        assert quoted.count() == Quotation.objects.filter(rfq_id=rid, is_current=True).count() >= 2
        q = Quotation.objects.get(rfq_id=rid, vendor=w, is_current=True)
        qr = quoted.get(vendor=w)
        assert qr.fx_at == q.submitted_at and qr.currency == q.currency and qr.fx_rate == q.fx_rate
        _act(buyer, rid, 'open')  # replay: no duplicate rows
        assert MaterialRate.objects.filter(kind='quoted', source_id=rid).count() == quoted.count()
        cmp = _cmp(buyer, rid).data
        lw, lg = _offer(cmp, w), _offer(cmp, g)
        a = _award(buyer, rid, [{'quoteLineId': lw['quoteLineId'], 'qty': '60'},
                                {'quoteLineId': lg['quoteLineId'], 'qty': '40', 'reason': 'Second source'}], 'Pour window').data
        _t(buyer, a['id'], 'submit');_t(ap, a['id'], 'approve')
    po = _po(buyer, a, w).data
    _pt(buyer, po['id'], 'submit');rel = _pt(ap, po['id'], 'approve').data
    item = qr.item_id
    d = _get(buyer, item=item).data
    kinds = {e['kind'] for e in d['entries']}
    assert {'quoted', 'ordered'} <= kinds
    order = next(e for e in d['entries'] if e['kind'] == 'ordered' and e['documentNo'] == rel['documentNo'])
    assert order['revision'] == 0 and order['link'] == f"/procurement/purchase-orders/{po['id']}" and order['rateBase'] is not None
    assert d['stats']['quoted'] and d['stats']['ordered'] and d['stats']['quoted'] is not d['stats']['ordered']
    assert any(v['vendorId'] == str(w.pk) for v in d['vendorComparison'])
    assert _get(buyer, item=item, kind='quoted').data['entries'] and all(e['kind'] == 'quoted' for e in _get(buyer, item=item, kind='quoted').data['entries'])


def test_invoice_rate_is_matched_to_its_po_line(seeded, client_for):
    lot, bill = _trail(client_for)
    po = lot.receipt_line.receipt.gate.po
    ordered = MaterialRate.objects.get(kind='ordered', source_id=po.pk, revision=po.revision)
    d = _get(client_for('accounts'), item=lot.item_id).data
    inv = next(e for e in d['entries'] if e['kind'] == 'invoiced' and e['documentNo'] == bill['documentNo'])
    assert inv['orderedRate'] == f'{ordered.rate_base_inr.quantize(Decimal("0.01")):f}' and inv['varianceVsOrderPct'] is not None
    assert inv['currency'] == 'INR' and inv['fxAt'] and inv['link'] == f"/procurement/billing/{bill['id']}"


def test_new_rates_never_change_history(seeded, client_for):
    award, g, w = _approved_award(client_for, 'rate-amend')
    buyer, ap = client_for('buyer'), client_for('proc.approver')
    po = _po(buyer, award, w).data
    _pt(buyer, po['id'], 'submit');rel = _pt(ap, po['id'], 'approve').data
    ordered = MaterialRate.objects.get(kind='ordered', source_id=po['id'], revision=0)
    snap = (ordered.rate_base_inr, ordered.qty_base, ordered.base_factor, ordered.fx_at)
    # A master conversion added later and an amendment release add rows; the released revision never changes.
    UomConversion.objects.create(item=ordered.item, from_uom=ordered.item.base_uom, to_uom=ordered.item.base_uom, factor=Decimal('2'))
    assert _pt(buyer, po['id'], 'amend').data['status'] == 'amending'
    cur = buyer.get(f"/api/v1/purchase-orders/{po['id']}").data
    ln = cur['lines'][0];d = timezone.localdate() + timedelta(days=15)
    ok = buyer.patch(f"/api/v1/purchase-orders/{po['id']}", {'expectedVersion': cur['version'], 'amendmentReason': 'Pier P4 redesign reduces steel',
                     'lines': [{'lineId': ln['id'], 'qty': '50', 'schedule': [{'date': d.isoformat(), 'qty': '50'}]}]}, format='json')
    assert ok.status_code == 200, ok.data
    _pt(buyer, po['id'], 'submit');r1 = _pt(ap, po['id'], 'approve').data
    assert r1['revision'] == 1
    ordered.refresh_from_db()
    assert (ordered.rate_base_inr, ordered.qty_base, ordered.base_factor, ordered.fx_at) == snap
    revs = MaterialRate.objects.filter(kind='ordered', source_id=po['id']).order_by('revision')
    assert [r.revision for r in revs] == [0, 1] and revs[0].qty_base != revs[1].qty_base
    with pytest.raises(Exception):
        ordered.rate_base_inr = Decimal('1');ordered.save()


def test_scope_by_source_document(seeded, client_for):
    lot, bill = _trail(client_for)
    item = lot.item_id
    assert _get(client_for('store.sky'), item=item).status_code == 404
    assert _get(client_for('vendor.ganesh'), item=item).status_code == 404
    acc = _get(client_for('accounts'), item=item).data  # AP sees PO and invoice rates, never sealed-bid quotes it cannot open
    assert 'quoted' not in acc['visibleKinds'] and all(e['kind'] != 'quoted' for e in acc['entries'])
    assert {'ordered', 'invoiced'} <= {e['kind'] for e in acc['entries']}
    aud = _get(client_for('auditor'), item=item)
    assert aud.status_code == 200
    resp = client_for('buyer').get(f"/api/v1/material-rates/export?entity={acc['filters']['entity']}&item={item}")
    assert resp.status_code == 200
    text = b''.join(resp.streaming_content).decode('utf-8-sig')
    assert 'Rate per base UOM (INR)' in text and all(not cell.startswith('=') for cell in text.replace('\n', ',').split(','))
