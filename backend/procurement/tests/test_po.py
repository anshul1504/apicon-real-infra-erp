"""PR-05 acceptance: concurrent PO releases cannot overcommit the same awarded quantity; release reserves the
commitment atomically; amendments are versioned and cannot exceed the award; vendors see only signed revisions."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from freezegun import freeze_time

from core.models import Project
from procurement.models import AwardLine, Commitment
from procurement.tests.test_award import _award, _cmp, _offer, _opened, _t
from procurement.tests.test_rfq import _act

pytestmark = pytest.mark.django_db
LATER = timedelta(days=4)


def _approved_award(client_for, key):
    ind, pub, g, w, _ = _opened(client_for, key)
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    rid = pub["id"]
    with freeze_time(timezone.now() + LATER):
        _act(buyer, rid, "open")
        cmp = _cmp(buyer, rid).data
        lw, lg = _offer(cmp, w), _offer(cmp, g)
        a = _award(buyer, rid, [{"quoteLineId": lw["quoteLineId"], "qty": "60"},
                                {"quoteLineId": lg["quoteLineId"], "qty": "40", "reason": "Second source"}], "Pour window").data
        _t(buyer, a["id"], "submit")
        _t(ap, a["id"], "approve")
    return a, g, w


def _po(buyer, award, vendor, qty="60", lots=None):
    p = Project.objects.get(code="SKY")
    src = buyer.get(f"/api/v1/projects/{p.pk}/po-sources").data
    aw = next(x for x in src["awards"] if x["id"] == award["id"])
    v = next(x for x in aw["vendors"] if x["id"] == str(vendor.pk))
    d = timezone.localdate()
    lots = lots or [(d + timedelta(days=10), Decimal(qty) / 2), (d + timedelta(days=20), Decimal(qty) / 2)]
    return buyer.post(f"/api/v1/projects/{p.pk}/purchase-orders", {
        "awardId": award["id"], "vendorId": str(vendor.pk), "shipTo": "Skyway site store, Pier P3 yard",
        "placeOfSupply": src["defaults"]["placeOfSupply"] or "Maharashtra", "paymentTerms": "30 days after GRN",
        "retentionPct": "5", "ldClause": "0.5% per week of delay, max 10%", "inspection": "third_party",
        "lines": [{"awardLineId": v["lines"][0]["awardLineId"], "qty": qty,
                   "schedule": [{"date": dd.isoformat(), "qty": str(q)} for dd, q in lots]}]}, format="json")


def _pt(c, pid, action, note=""):
    v = c.get(f"/api/v1/purchase-orders/{pid}").data["version"]
    return c.post(f"/api/v1/purchase-orders/{pid}/transitions", {"action": action, "expectedVersion": v, "note": note}, format="json")


def _committed(pid):
    return sum((c.amount for c in Commitment.objects.filter(source_id=pid)), Decimal("0"))


def test_po_release_commitment_and_vendor_view(seeded, client_for):
    award, g, w = _approved_award(client_for, "p1")
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    bad = _po(buyer, award, w, qty="60", lots=[(timezone.localdate() + timedelta(days=5), Decimal("50"))])
    assert bad.status_code == 422 and "add up" in str(bad.data)
    assert _po(buyer, award, w, qty="61").status_code == 422  # beyond the award
    r = _po(buyer, award, w)
    assert r.status_code == 201, r.data
    po = r.data
    assert Decimal(po["total"]) == Decimal(po["subtotal"]) + Decimal(po["cgst"]) + Decimal(po["sgst"]) + Decimal(po["igst"]) + Decimal(po["freight"])
    assert Decimal(po["subtotal"]) == Decimal("60") * Decimal(po["lines"][0]["rate"])
    sub = _pt(buyer, po["id"], "submit")
    assert sub.data["documentNo"].startswith("PO/APC/") and "approve" not in sub.data["permittedActions"]
    rel = _pt(ap, po["id"], "approve")
    assert rel.status_code == 200 and rel.data["status"] == "released" and rel.data["revisions"][0]["revision"] == 0
    assert AwardLine.objects.get(pk=po["lines"][0]["awardLineId"]).ordered_qty == 60
    assert _committed(po["id"]) == Decimal(po["total"])
    vw, vg = client_for("vendor.western"), client_for("vendor.ganesh")
    assert [x["id"] for x in vw.get("/api/v1/portal/purchase-orders").data["items"]] == [po["id"]]
    assert vg.get(f"/api/v1/portal/purchase-orders/{po['id']}").status_code == 404
    ack = vw.post(f"/api/v1/portal/purchase-orders/{po['id']}/acknowledge")
    assert ack.status_code == 200 and ack.data["acknowledgedAt"]
    disp = buyer.post(f"/api/v1/purchase-orders/{po['id']}/dispatch", {"via": "email", "to": "sales@western.example"}, format="json")
    assert disp.status_code == 200 and disp.data["dispatches"][0]["via"] == "email"


def test_concurrent_releases_cannot_overcommit(seeded, client_for):
    award, g, w = _approved_award(client_for, "p2")
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    a, b = _po(buyer, award, w).data, _po(buyer, award, w).data  # both drafts fit the open award alone
    _pt(buyer, a["id"], "submit")
    _pt(buyer, b["id"], "submit")
    assert _pt(ap, a["id"], "approve").data["status"] == "released"
    second = _pt(ap, b["id"], "approve")
    assert second.status_code == 409 and second.data["code"] == "OVERCOMMIT"
    assert AwardLine.objects.get(pk=a["lines"][0]["awardLineId"]).ordered_qty == 60


def test_amendment_versioning_and_cancel(seeded, client_for):
    award, g, w = _approved_award(client_for, "p3")
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    po = _po(buyer, award, w).data
    _pt(buyer, po["id"], "submit")
    rel = _pt(ap, po["id"], "approve").data
    line = rel["lines"][0]
    assert _pt(buyer, po["id"], "amend").data["status"] == "amending"
    d = timezone.localdate() + timedelta(days=15)
    over = buyer.patch(f"/api/v1/purchase-orders/{po['id']}", {"expectedVersion": buyer.get(f"/api/v1/purchase-orders/{po['id']}").data["version"],
                       "lines": [{"lineId": line["id"], "qty": "70", "schedule": [{"date": d.isoformat(), "qty": "70"}]}]}, format="json")
    assert over.status_code == 422 and "fresh award" in str(over.data)
    cur = buyer.get(f"/api/v1/purchase-orders/{po['id']}").data
    ok = buyer.patch(f"/api/v1/purchase-orders/{po['id']}", {"expectedVersion": cur["version"], "amendmentReason": "Pier P4 redesign reduces steel",
                     "lines": [{"lineId": line["id"], "qty": "50", "schedule": [{"date": d.isoformat(), "qty": "50"}]}]}, format="json")
    assert ok.status_code == 200 and ok.data["lines"][0]["qty"] == "50"
    assert client_for("vendor.western").get(f"/api/v1/portal/purchase-orders/{po['id']}").data["lines"][0]["qty"] == "60"  # signed rev only
    _pt(buyer, po["id"], "submit")
    r1 = _pt(ap, po["id"], "approve").data
    assert r1["status"] == "released" and r1["revision"] == 1 and len(r1["revisions"]) == 2
    assert AwardLine.objects.get(pk=line["awardLineId"]).ordered_qty == 50
    assert _committed(po["id"]) == Decimal(r1["total"])
    # rejected amendment restores the released revision
    _pt(buyer, po["id"], "amend")
    cur = buyer.get(f"/api/v1/purchase-orders/{po['id']}").data
    buyer.patch(f"/api/v1/purchase-orders/{po['id']}", {"expectedVersion": cur["version"], "amendmentReason": "x",
                "lines": [{"lineId": line["id"], "qty": "55", "schedule": [{"date": d.isoformat(), "qty": "55"}]}]}, format="json")
    _pt(buyer, po["id"], "submit")
    rej = _pt(ap, po["id"], "reject", "Not needed").data
    assert rej["status"] == "released" and rej["lines"][0]["qty"] == "50" and rej["revision"] == 1
    assert _pt(buyer, po["id"], "cancel").status_code == 422  # note required
    c = _pt(buyer, po["id"], "cancel", "Vendor plant shutdown")
    assert c.data["status"] == "cancelled" and _committed(po["id"]) == 0
    assert AwardLine.objects.get(pk=line["awardLineId"]).ordered_qty == 0


def test_released_po_vendor_link_view_and_accept(seeded, client_for):
    """Released PO gets a short vendor link; vendor opens it without login and accepts; buyer hears it."""
    from rest_framework.test import APIClient
    from notify.models import Notification
    from procurement.models import PurchaseOrder
    award, g, w = _approved_award(client_for, "p9")
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    po = _po(buyer, award, w).data
    _pt(buyer, po["id"], "submit")
    assert _pt(ap, po["id"], "approve").data["status"] == "released"
    p = PurchaseOrder.objects.get(pk=po["id"])
    assert p.share_code and len(p.share_code) <= 16
    link = buyer.post(f"/api/v1/purchase-orders/{po['id']}/vendor-link", {}, format="json")
    assert link.status_code == 200 and link.data["url"].endswith(f"/po/{p.share_code}")
    assert {"emails", "phone", "documentNo"} <= set(link.data)  # Send to vendor box: copy / email / WhatsApp
    wa = buyer.post(f"/api/v1/purchase-orders/{po['id']}/dispatch", {"via": "whatsapp", "to": link.data["phone"], "note": "PO link shared"}, format="json")
    assert wa.status_code in (200, 201), wa.data
    assert p.dispatches.filter(via="whatsapp").exists()
    anon = APIClient()
    v = anon.get(f"/api/v1/public/po/{p.share_code}")
    assert v.status_code == 200 and v.data["documentNo"] == p.document_no and not v.data["acceptedAt"]
    ok = anon.post(f"/api/v1/public/po/{p.share_code}", {"name": "R. Agarwal"}, format="json")
    assert ok.status_code == 200 and ok.data["acceptedAt"]
    assert Notification.objects.filter(source_key__startswith=f"poack:{p.pk}:").exists()
    assert anon.get("/api/v1/public/po/nope").status_code == 404


def test_cancelled_po_reactivates_and_vendor_remark(seeded, client_for):
    """Client: a cancelled PO can be made active again (status follows each step); vendor accepts with a remark."""
    from django.db.models import Sum
    from rest_framework.test import APIClient
    from procurement.models import AwardLine, Commitment, PurchaseOrder
    award, g, w = _approved_award(client_for, "p10")
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    po = _po(buyer, award, w).data
    _pt(buyer, po["id"], "submit")
    assert _pt(ap, po["id"], "approve").data["status"] == "released"
    p = PurchaseOrder.objects.get(pk=po["id"])
    ordered = {l.award_line_id: AwardLine.objects.get(pk=l.award_line_id).ordered_qty for l in p.lines.all()}
    c = _pt(buyer, po["id"], "cancel", "Vendor asked to hold")
    assert c.data["status"] == "cancelled" and "reactivate" in c.data["permittedActions"]
    assert _pt(buyer, po["id"], "reactivate").status_code == 422  # reason needed
    r = _pt(buyer, po["id"], "reactivate", "Vendor confirmed again")
    assert r.status_code == 200 and r.data["status"] == "draft" and "submit" in r.data["permittedActions"]
    assert "cancel" in r.data["permittedActions"]  # can still be cancelled as a draft
    _pt(buyer, po["id"], "submit")
    rel = _pt(ap, po["id"], "approve").data
    assert rel["status"] == "released" and rel["revision"] == 1
    for al_id, q in ordered.items():
        assert AwardLine.objects.get(pk=al_id).ordered_qty == q  # drawn again exactly once
    net = Commitment.objects.filter(source_id=p.pk).aggregate(t=Sum("amount"))["t"]
    assert net == PurchaseOrder.objects.get(pk=p.pk).total
    code = PurchaseOrder.objects.get(pk=p.pk).share_code
    ok = APIClient().post(f"/api/v1/public/po/{code}", {"name": "R. Agarwal", "remark": "Dispatch on 5 Jan, MTC with lot"}, format="json")
    assert ok.status_code == 200 and ok.data["remark"] == "Dispatch on 5 Jan, MTC with lot"
    assert buyer.get(f"/api/v1/purchase-orders/{po['id']}").data["vendorRemark"] == "Dispatch on 5 Jan, MTC with lot"
    assert ok.data["acceptedName"] == "R. Agarwal"
    assert buyer.get(f"/api/v1/purchase-orders/{po['id']}").data["acknowledgedName"] == "R. Agarwal"  # who accepted is shown
