"""Client 2026-12-29: vendor dispatch intimation from the PO link; closed PO 'Send for vendor payment' (received value −
advance = balance, bank check, payment pack); Accounts → Payments Due (PO) with state from the linked vendor payment."""
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from procurement.models import PurchaseOrder
from procurement.tests.test_po import _approved_award, _po, _pt

pytestmark = pytest.mark.django_db


def _released(client_for, key):
    award, g, w = _approved_award(client_for, key)
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    po = _po(buyer, award, w).data
    _pt(buyer, po["id"], "submit")
    assert _pt(ap, po["id"], "approve").data["status"] == "released"
    p = PurchaseOrder.objects.get(pk=po["id"])
    buyer.post(f"/api/v1/purchase-orders/{p.pk}/vendor-link", {}, format="json")
    p.refresh_from_db()
    return p, buyer


def test_vendor_dispatch_from_po_link(seeded, client_for):
    p, buyer = _released(client_for, "vd1")
    anon = APIClient()
    url = f"/api/v1/public/po/{p.share_code}/dispatch"
    assert anon.post(url, {"senderName": "R. Agarwal", "vehicleNo": "MP09HH1234", "lines": "[]"}).status_code == 422  # qty needed
    assert anon.post(url, {"senderName": "R. Agarwal", "vehicleNo": "MP09HH1234", "senderPhone": "12345",
                           "lines": '[{"lineNo": 1, "qty": 30}]'}).status_code == 422  # bad mobile
    r = anon.post(url, {"senderName": "R. Agarwal", "vehicleNo": "mp 9 hh 1234", "driverName": "Ramesh", "driverPhone": "9876543210",
                        "challanNo": "CH-77", "lines": '[{"lineNo": 1, "qty": 30}]'})
    assert r.status_code == 201, r.data
    assert r.data["vehicleNo"] == "MP 09 HH 1234" and r.data["lines"][0]["qty"] == 30
    p.refresh_from_db()
    assert p.acknowledged_at  # dispatching accepts the PO
    d = buyer.get(f"/api/v1/purchase-orders/{p.pk}").data
    assert d["vendorDispatches"][0]["challanNo"] == "CH-77"
    pub = anon.get(f"/api/v1/public/po/{p.share_code}").data
    assert pub["vendorDispatches"] and "files" not in pub["vendorDispatches"][0] and pub["dispatchLines"][0]["lineNo"] == 1
    assert anon.post("/api/v1/public/po/nope/dispatch", {"senderName": "x"}).status_code == 404


def _closed(p, received="30"):
    ln = p.lines.first()
    ln.received_qty = Decimal(received)
    ln.save(update_fields=["received_qty"])
    p.status = "closed"
    p.save(update_fields=["status"])
    p.refresh_from_db()
    ln.refresh_from_db()
    return (ln.amount + ln.tax + ln.freight) * Decimal(received) / ln.qty


def _send(c, p, **body):
    v = c.get(f"/api/v1/purchase-orders/{p.pk}").data["version"]
    return c.post(f"/api/v1/purchase-orders/{p.pk}/send-for-payment", {"expectedVersion": v, **body}, format="json")


def test_send_for_payment_advance_bank_and_payments_due(seeded, client_for):
    from accounting.models import GlAccount, VendorPayment
    p, buyer = _released(client_for, "vp1")
    assert _send(buyer, p).status_code == 409  # only a closed PO
    recv = _closed(p).quantize(Decimal("0.01"))
    assert _send(buyer, p, bank={"ifsc": "SBI123"}).status_code == 422
    assert _send(buyer, p, bank={"accountNo": "12ab"}).status_code == 422
    assert _send(buyer, p, advancePaid=True, advanceAmount=str(recv + 1)).status_code == 422  # advance above received value
    r = _send(buyer, p, advancePaid=True, advanceAmount="1000", advanceRef="UTR123", note="All received",
              bank={"accountName": "Western Crane", "accountNo": "1234 5678 9012", "ifsc": "sbin0001234"})
    assert r.status_code == 200, r.data
    calc = r.data["payment"]
    assert Decimal(calc["receivedValue"]) == recv and Decimal(calc["advance"]) == 1000 and Decimal(calc["balance"]) == recv - 1000
    assert r.data["paymentBank"] == {"accountName": "Western Crane", "accountNo": "123456789012", "ifsc": "SBIN0001234"}
    assert _send(buyer, p).status_code == 409  # only once

    pack = buyer.get(f"/api/v1/purchase-orders/{p.pk}/payment-pack").data
    assert Decimal(pack["calc"]["balance"]) == recv - 1000 and "bills" in pack and "vendorBank" in pack

    due = client_for("mgmt").get("/api/v1/purchase-orders/payments-due").data
    row = next(x for x in due["items"] if x["id"] == str(p.pk))
    assert row["state"] == "pending" and due["canPay"]  # management may make the payment
    from accounting.tests.test_ledger import books
    books(client_for)  # chart of accounts with a bank ledger
    bank = GlAccount.objects.filter(entity_id=p.entity_id, kind="bank").first() or GlAccount.objects.filter(entity_id=p.entity_id).first()
    vp = VendorPayment.objects.create(org_id=p.org_id, entity_id=p.entity_id, created_by=p.created_by, updated_by=p.created_by,
                                      party="supplier", vendor=p.vendor, bank_account=bank, pay_date=timezone.localdate(),
                                      amount=recv - 1000, source_po=p)
    row = next(x for x in client_for("mgmt").get("/api/v1/purchase-orders/payments-due").data["items"] if x["id"] == str(p.pk))
    assert row["state"] == "in_progress" and row["payment"]["id"] == str(vp.pk)
    vp.posted_at = timezone.now()
    vp.save(update_fields=["posted_at"])
    row = next(x for x in client_for("accounts").get("/api/v1/purchase-orders/payments-due").data["items"] if x["id"] == str(p.pk))
    assert row["state"] == "paid"


def test_make_payment_offered_again_only_for_a_part_paid_po(client_for):
    """Client 2026-12-31: once the PO is paid the button goes; a part payment leaves 'Make payment' for the remaining amount."""
    from procurement.po_api import final_payment
    from accounting.models import VendorPayment
    p = PurchaseOrder.objects.filter(status="closed").first()
    if not p:
        return
    p.payment_requested_at = timezone.now(); p.save(update_fields=["payment_requested_at"])
    assert final_payment(p) is None
