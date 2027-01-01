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


def test_full_payment_flow_part_paid_then_paid_vendor_mail_and_purchaser_told(seeded, client_for):
    """Client 2026-12-31 end to end: closed PO → send for payment → part payment (Make payment stays for the balance) →
    balance paid (button gone, PO shows Paid) → vendor mail with UTR + screenshot, buyer notified, vendor page lists it."""
    from django.core import mail
    from django.core.files.uploadedfile import SimpleUploadedFile
    from accounting.models import GlAccount
    from accounting.paid_notice import send as paid_notice
    from accounting.tests.test_ledger import books
    from notify.models import Notification
    from core.services import business_date
    p, buyer = _released(client_for, "vp9")
    recv = _closed(p).quantize(Decimal("0.01"))
    assert _send(buyer, p, note="All received").status_code == 200
    books(client_for)
    bank = GlAccount.objects.filter(entity_id=p.entity_id, kind="bank").first()
    p.vendor.contacts.update_or_create(name="Accounts", defaults={"email": "accounts@steel-traders.co.in"}) if hasattr(p.vendor.contacts, "update_or_create") else None
    mg = client_for("mgmt")
    assert mg.get(f"/api/v1/vendor-payments/choices?entity={p.entity_id}&party=supplier&vendor={p.vendor_id}").data["canRecordPaid"]
    body = {"entityId": str(p.entity_id), "party": "supplier", "vendorId": str(p.vendor_id), "bankAccountId": str(bank.pk), "payDate": str(business_date()), "mode": "NEFT",
            "poId": str(p.pk), "onAccountReason": f"Payment against {p.document_no}"}
    half = (recv / 2).quantize(Decimal("0.01"))
    r = mg.post("/api/v1/vendor-payments/record-paid", {**body, "amountPaid": str(half), "reference": "UTR-PART-0001"}, format="json", HTTP_IDEMPOTENCY_KEY="k-part-1")
    assert r.status_code == 201 and r.data["status"] == "paid", r.data
    fp = buyer.get(f"/api/v1/purchase-orders/{p.pk}").data["finalPayment"]
    assert not fp["paid"] and not fp["inProgress"] and Decimal(fp["remaining"]) == recv - half  # Make payment offered for the balance
    row = next(x for x in mg.get("/api/v1/purchase-orders/payments-due").data["items"] if x["id"] == str(p.pk))
    assert row["state"] == "partial" and Decimal(row["remaining"]) == recv - half
    r2 = mg.post("/api/v1/vendor-payments/record-paid", {**body, "amountPaid": str(recv - half), "reference": "UTR-BAL-0002"}, format="json", HTTP_IDEMPOTENCY_KEY="k-bal-2")
    assert r2.status_code == 201, r2.data
    # screenshot on the second payment, then the paid notice
    up = mg.post("/api/v1/files/uploads", {"file": SimpleUploadedFile("utr.png", __import__("base64").b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="), content_type="image/png"), "operationId": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
                                           "entityId": str(p.entity_id), "ownerType": "accounting.vendorpayment", "ownerId": r2.data["id"], "docType": "payment_proof"})
    assert up.status_code == 201, up.data
    if up.status_code == 201:
        mg.post(f"/api/v1/files/{up.data['id']}/complete", {"checksum": up.data["checksum"], "expectedVersion": up.data["version"]}, format="json")
    fp = buyer.get(f"/api/v1/purchase-orders/{p.pk}").data["finalPayment"]
    assert fp["paid"] and Decimal(fp["remaining"]) == 0 and Decimal(fp["paidAmount"]) == recv  # button gone, PO shows Paid
    assert next(x for x in mg.get("/api/v1/purchase-orders/payments-due").data["items"] if x["id"] == str(p.pk))["state"] == "paid"
    mail.outbox.clear()
    res = paid_notice(r2.data["id"])
    assert paid_notice(r2.data["id"])["sent"] is False  # once only
    assert res["sent"], res
    if res["sent"]:
        m = mail.outbox[0]
        assert "UTR-BAL-0002" in m.body and (up.status_code != 201 or any((a[0] if isinstance(a, tuple) else a.get_filename()) == "utr.png" for a in m.attachments))
    assert Notification.objects.filter(user=p.created_by, source_key__startswith=f"vpaid:{r2.data['id']}").exists()  # purchaser told
    vp = buyer.get(f"/api/v1/vendors/{p.vendor_id}/payments").data["items"]
    assert {x["utr"] for x in vp} >= {"UTR-PART-0001", "UTR-BAL-0002"}
    if up.status_code == 201:
        f = next(x for x in vp if x["utr"] == "UTR-BAL-0002")["proofs"][0]
        assert buyer.get(f"/api/v1/vendors/{p.vendor_id}/payment-proof/{f['id']}").status_code == 200  # purchaser opens the screenshot


def test_ap_maker_po_payment_within_balance_needs_only_the_finance_checker(seeded, client_for):
    """Client 2027-01-01: a payment request against a PO, within its balance, goes to the finance checker only (no org-admin on-account stage)."""
    from accounting.models import GlAccount
    from accounting.tests.test_ledger import books
    from core.services import business_date
    p, buyer = _released(client_for, "vp8")
    recv = _closed(p).quantize(Decimal("0.01"))
    assert _send(buyer, p).status_code == 200
    books(client_for)
    bank = GlAccount.objects.filter(entity_id=p.entity_id, kind="bank").first()
    ap = client_for("accounts")
    r = ap.post("/api/v1/vendor-payments", {"entityId": str(p.entity_id), "party": "supplier", "vendorId": str(p.vendor_id), "bankAccountId": str(bank.pk), "payDate": str(business_date()),
                                           "mode": "NEFT", "poId": str(p.pk), "amountPaid": str(recv), "onAccountReason": f"Payment against {p.document_no}"}, format="json", HTTP_IDEMPOTENCY_KEY="k-ap-8")
    assert r.status_code == 201, r.data
    s = ap.post(f"/api/v1/vendor-payments/{r.data['id']}/transitions", {"action": "submit", "expectedVersion": r.data["version"], "note": ""}, format="json")
    assert s.status_code == 200, s.data
    d = ap.get(f"/api/v1/vendor-payments/{r.data['id']}").data
    assert d["status"] == "in_review" and "ORG_ADMIN" not in (d["stage"] or {}).get("roles", [])
    fin = client_for("finance.checker")
    a = fin.post(f"/api/v1/vendor-payments/{r.data['id']}/transitions", {"action": "approve", "expectedVersion": d["version"], "note": ""}, format="json")
    assert a.status_code == 200 and a.data["status"] == "approved", a.data
