"""End-to-end procure-to-pay (client 2026-12-30): MR (2 items) → indent → RFQ with per-vendor item sets → one vendor
quotes → close bidding (other link refused) → comparison → Create PO from that bid for one item → award approval →
PO (that item only) → release → vendor dispatch from the PO link → gate + GRN → QC one-tap accept → QA approval → stock →
PO close → send for vendor payment with advance → Payments Due → vendor payment linked to the PO → paid."""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import Project
from masters.models import Item
from procurement.models import PurchaseOrder, QualityInspection
from procurement.receipts import balance
from procurement.tests.test_award import _cmp, _t as award_t
from procurement.tests.test_indent import _indent, _it
from procurement.tests.test_material_request import _t as mr_t
from procurement.tests.test_po import _pt
from procurement.tests.test_raw_quality import certificate, qt
from procurement.tests.test_receipts import arrival, rt
from procurement.tests.test_rfq import _act
from procurement.tests.test_third_party_inspection import decide
from projects.models import WbsNode
from vendors.models import Vendor

pytestmark = pytest.mark.django_db


def _mr(client_for):
    eng, pm = client_for("eng.sky"), client_for("pm.sky")
    p = Project.objects.get(code="SKY")
    wbs = str(WbsNode.objects.get(project=p, code="1.2").pk)
    lines = []
    for code, qty in (("CEM-OPC53", "100.000"), ("STL-TMT25", "20.000")):
        it = Item.objects.get(code=code)
        lines.append({"itemId": str(it.pk), "uomId": str(it.base_uom_id), "wbsId": wbs, "qty": qty})
    r = eng.post(f"/api/v1/projects/{p.pk}/material-requests", {"siteId": str(p.sites.first().pk), "needBy": "2026-12-20",
                 "purpose": "Pier P3 pile cap", "lines": lines}, format="json", HTTP_IDEMPOTENCY_KEY="e2e-mr")
    assert r.status_code == 201, r.data
    s = mr_t(eng, r.data["id"], "submit", r.data["version"])
    a = mr_t(pm, r.data["id"], "approve", s.data["version"])
    assert a.data["status"] == "approved", a.data
    return a.data


def test_mr_to_vendor_payment_end_to_end(seeded, client_for):
    from accounting.tests.test_ledger import code
    from accounting.tests.test_payments import act, ready
    from hr.tests.test_hr import go, key
    p = Project.objects.get(code="SKY")
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    g = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    w = Vendor.objects.get(legal_name="Western Crane & Launcher Hire")

    # 1 · MR (2 items) → approved → indent → approved
    mr = _mr(client_for)
    ind = _indent(buyer, [{"mrLineId": l["id"], "qty": l["qty"]} for l in mr["lines"]], key="e2e-ind")
    assert ind.status_code == 201, ind.data
    _it(buyer, ind.data["id"], "submit")
    assert _it(ap, ind.data["id"], "approve").data["status"] == "approved"
    ind = buyer.get(f"/api/v1/indents/{ind.data['id']}").data
    il = {l["item"]["code"] if isinstance(l.get("item"), dict) else l.get("itemCode"): l for l in ind["lines"]}
    cem, tmt = il["CEM-OPC53"]["id"], il["STL-TMT25"]["id"]

    # 2 · RFQ: Ganesh quotes both items, Western only TMT → publish
    r = buyer.post(f"/api/v1/projects/{p.pk}/rfqs", {"title": "Pier P3 materials", "bidDeadline": (timezone.now() + timedelta(days=3)).isoformat(),
                   "vendorIds": [str(g.pk), str(w.pk)], "vendorLines": {str(g.pk): [cem, tmt], str(w.pk): [tmt]},
                   "lines": [{"indentLineId": cem, "qty": "100"}, {"indentLineId": tmt, "qty": "20"}]}, format="json")
    assert r.status_code == 201, r.data
    rid = r.data["id"]
    rl = sorted(r.data["lines"], key=lambda x: x["lineNo"])
    assert _act(buyer, rid, "publish").data["status"] == "published"
    vg, vw = client_for("vendor.ganesh"), client_for("vendor.western")
    assert [x["id"] for x in vw.get(f"/api/v1/portal/rfqs/{rid}").data["lines"]] == [rl[1]["id"]]

    # 3 · Ganesh quotes; Western does not → buyer closes bidding → Western's quote refused
    q = vg.post(f"/api/v1/portal/rfqs/{rid}/quote", {"validityDays": 30, "lines": [
        {"rfqLineId": x["id"], "rate": rate, "taxPct": "18", "freight": "0", "leadTimeDays": 5} for x, rate in ((rl[0], "380"), (rl[1], "58000"))]}, format="json")
    assert q.status_code in (200, 201), q.data
    assert _act(buyer, rid, "close", note="Urgent pour — Ganesh rates acceptable").data["status"] == "opened"
    late = vw.post(f"/api/v1/portal/rfqs/{rid}/quote", {"validityDays": 30, "lines": [
        {"rfqLineId": rl[1]["id"], "rate": "57000", "taxPct": "18", "freight": "0", "leadTimeDays": 5}]}, format="json")
    assert late.status_code == 409

    # 4 · comparison: vendor summary and asked / missing per item
    c = _cmp(buyer, rid).data
    by = {ln["id"]: ln for ln in c["lines"]}
    assert by[rl[0]["id"]]["asked"] == 1 and by[rl[0]["id"]]["missing"] == []
    assert by[rl[1]["id"]]["asked"] == 2 and len(by[rl[1]["id"]]["offers"]) == 1
    vs = {v["vendor"]["id"]: v for v in c["vendors"]}
    assert (vs[str(g.pk)]["quoted"], vs[str(g.pk)]["asked"], vs[str(g.pk)]["l1"]) == (2, 2, 2)

    # 5 · Create PO from Ganesh's bid for the cement only → award approved → RFQ stays open, TMT still free
    oc = next(o for o in by[rl[0]["id"]]["offers"] if o["vendor"]["id"] == str(g.pk))
    vpo = buyer.post(f"/api/v1/rfqs/{rid}/vendor-po", {"vendorId": str(g.pk), "lines": [{"quoteLineId": oc["quoteLineId"], "qty": "100"}]}, format="json")
    assert vpo.status_code == 201, vpo.data
    aid = vpo.data["awardId"]
    if vpo.data["status"] != "approved":
        assert vpo.data["status"] == "in_review"
        assert award_t(ap, aid, "approve").data["status"] == "approved"
    d = buyer.get(f"/api/v1/rfqs/{rid}").data
    assert d["status"] == "opened" and d["vendorPicks"][0]["status"] == "approved" and d["vendorPicks"][0]["items"] == 1
    c2 = _cmp(buyer, rid).data
    assert {ln["id"]: ln["ordered"] for ln in c2["lines"]} == {rl[0]["id"]: "100", rl[1]["id"]: "0"}

    # 6 · PO for that award (cement only) → submit → approve = released → vendor link → vendor dispatch
    src = buyer.get(f"/api/v1/projects/{p.pk}/po-sources").data
    aw = next(x for x in src["awards"] if x["id"] == aid)
    av = next(x for x in aw["vendors"] if x["id"] == str(g.pk))
    assert len(av["lines"]) == 1
    day = timezone.localdate() + timedelta(days=7)
    po = buyer.post(f"/api/v1/projects/{p.pk}/purchase-orders", {
        "awardId": aid, "vendorId": str(g.pk), "shipTo": "Skyway site store, Pier P3 yard",
        "placeOfSupply": src["defaults"]["placeOfSupply"] or "Maharashtra", "paymentTerms": "30 days after GRN",
        "lines": [{"awardLineId": av["lines"][0]["awardLineId"], "qty": "100", "schedule": [{"date": day.isoformat(), "qty": "100"}]}]},
        format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert po.status_code == 201, po.data
    po = po.data
    assert len(po["lines"]) == 1
    _pt(buyer, po["id"], "submit")
    rel = _pt(ap, po["id"], "approve")
    assert rel.data["status"] == "released", rel.data
    buyer.post(f"/api/v1/purchase-orders/{po['id']}/vendor-link", {}, format="json")

    # 6b · advance: buyer asks ₹5000 → own approval refused → PO approver approves → Payments Due 'Advance' → paid
    acc, fin = ready(client_for)
    pay_c = client_for("accounts")

    def pay_through(p):
        go(pay_c, "vendor-payments", p, "submit")
        st = go(fin, "vendor-payments", p, "approve")
        if st["status"] == "in_review":
            st = go(client_for("admin"), "vendor-payments", p, "approve")
        assert st["status"] == "approved", st
        act(acc, p, "release", reference=f"UTR {p['id'][:6]}")
        assert act(acc, p, "outcome", outcome="paid")["status"] == "paid"

    adv = buyer.post(f"/api/v1/purchase-orders/{po['id']}/request-advance", {"amount": "5000", "note": "Mill booking"}, format="json")
    assert adv.status_code == 200, adv.data
    a = adv.data["advances"][0]
    assert a["status"] == "requested"
    assert any(x["taskId"] == f"poadv:{a['id']}" for x in ap.get("/api/v1/me/approvals").data["items"])
    assert buyer.post(f"/api/v1/purchase-orders/{po['id']}/advance-decision", {"advanceId": a["id"], "decision": "approve"}, format="json").status_code in (403, 409)
    due = lambda: client_for("mgmt").get("/api/v1/purchase-orders/payments-due").data["items"]
    assert not any(x.get("advanceId") == a["id"] for x in due())  # not payable before approval
    ok = ap.post(f"/api/v1/purchase-orders/{po['id']}/advance-decision", {"advanceId": a["id"], "decision": "approve"}, format="json")
    assert ok.status_code == 200 and ok.data["advances"][0]["status"] == "approved", ok.data
    arow = next(x for x in due() if x.get("advanceId") == a["id"])
    assert arow["kind"] == "advance" and arow["state"] == "pending" and Decimal(arow["amount"]) == 5000
    apay = pay_c.post("/api/v1/vendor-payments", {"entityId": str(PurchaseOrder.objects.get(pk=po["id"]).entity_id), "party": "supplier", "vendorId": str(g.pk),
                      "bankAccountId": code("3400"), "payDate": str(timezone.localdate()), "mode": "RTGS", "poId": po["id"], "advanceId": a["id"],
                      "onAccount": "5000", "onAccountReason": "Advance against PO (approved)"}, format="json", **key())
    assert apay.status_code == 201, apay.data
    pay_through(apay.data)
    assert next(x for x in due() if x.get("advanceId") == a["id"])["state"] == "paid"
    pobj = PurchaseOrder.objects.get(pk=po["id"])
    disp = APIClient().post(f"/api/v1/public/po/{pobj.share_code}/dispatch", {"senderName": "P. Jain", "vehicleNo": "MH12AB4321",
                            "challanNo": "CH-E2E", "lines": '[{"lineNo": 1, "qty": 100}]'})
    assert disp.status_code == 201, disp.data
    pobj.refresh_from_db()
    assert pobj.acknowledged_at

    # 7 · gate + GRN (counted) → store checker → (purchase verification if configured) → QC accept → QA approval → stock
    gate = arrival(client_for, {"id": po["id"]}, "CH-E2E")
    s = client_for("store.sky")
    srcs = s.get(f"/api/v1/goods-receipts/{gate['id']}/arrival-sources").data
    grn = s.post("/api/v1/goods-receipts", {"gateId": gate["id"], "exceptionReason": "Delivery verified",
                 "lines": [{"scheduleId": srcs["schedules"][0]["id"], "itemId": srcs["schedules"][0]["itemId"], "binId": srcs["bins"][0]["id"],
                            "qty": "100", "batch": "B-E2E", "heat": "H-E2E"}]}, format="json")
    assert grn.status_code == 201, grn.data
    grn = grn.data
    assert rt(s, grn, "submit").status_code == 200
    a1 = rt(client_for("checker.sky"), grn, "approve", "Counted 100 bags")
    assert a1.status_code == 200, a1.data
    if a1.data["status"] == "in_review":  # purchase verification stage
        a1 = rt(ap, grn, "approve", "Verified against PO")
        assert a1.status_code == 200, a1.data
    assert a1.data["status"] == "posted"
    qc = QualityInspection.objects.get(lot__receipt_line__receipt_id=grn["id"])
    ins = client_for("qa.sky")
    r = decide(ins, qc, "accept", mtcStatus="not_received")
    assert r.status_code == 200 and r.data["decision"] == "accept", r.data
    certificate(client_for, qc)
    assert qt(ins, qc, "submit").status_code == 200
    assert qt(client_for("qa.lead"), qc, "approve").status_code == 200
    qc.refresh_from_db()
    assert balance(qc.lot, "accepted") == qc.lot.receipt_line.base_qty and balance(qc.lot, "quarantine") == 0

    # 8 · PO close → send for payment with advance → Payments Due → vendor payment with poId → paid
    v = buyer.get(f"/api/v1/purchase-orders/{po['id']}").data["version"]
    cl = buyer.post(f"/api/v1/purchase-orders/{po['id']}/close", {"expectedVersion": v}, format="json")
    assert cl.status_code == 200 and cl.data["status"] == "closed", cl.data
    v = buyer.get(f"/api/v1/purchase-orders/{po['id']}").data["version"]
    sp = buyer.post(f"/api/v1/purchase-orders/{po['id']}/send-for-payment", {"expectedVersion": v,
                    "note": "All 100 bags received"}, format="json")  # paid advance is deducted automatically
    assert sp.status_code == 200, sp.data
    calc = sp.data["payment"]
    recv = Decimal(calc["receivedValue"])
    assert recv == Decimal(calc["poTotal"]) and Decimal(calc["balance"]) == recv - 5000
    row = next(x for x in client_for("mgmt").get("/api/v1/purchase-orders/payments-due").data["items"] if x["id"] == po["id"])
    assert row["state"] == "pending" and Decimal(row["calc"]["balance"]) == recv - 5000

    pay = pay_c.post("/api/v1/vendor-payments", {"entityId": str(pobj.entity_id), "party": "supplier", "vendorId": str(g.pk),
                     "bankAccountId": code("3400"), "payDate": str(timezone.localdate()), "mode": "RTGS", "poId": po["id"],
                     "onAccount": str(recv - 5000), "onAccountReason": f"Balance against {pobj.document_no}"}, format="json", **key())
    assert pay.status_code == 201, pay.data
    pay = pay.data
    row = next(x for x in client_for("mgmt").get("/api/v1/purchase-orders/payments-due").data["items"] if x["id"] == po["id"])
    assert row["state"] == "in_progress" and row["payment"]["id"] == pay["id"]
    go(pay_c, "vendor-payments", pay, "submit")
    st = go(fin, "vendor-payments", pay, "approve")
    if st["status"] == "in_review":
        st = go(client_for("admin"), "vendor-payments", pay, "approve")
    assert st["status"] == "approved", st
    act(acc, pay, "release", reference="UTR E2E 0001")
    paid = act(acc, pay, "outcome", outcome="paid")
    assert paid["status"] == "paid"
    row = next(x for x in client_for("accounts").get("/api/v1/purchase-orders/payments-due").data["items"] if x["id"] == po["id"])
    assert row["state"] == "paid"
