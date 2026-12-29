"""PR-03 RFQ / VN-04 portal acceptance: a vendor sees only its invitation and revisions; a late bid enters an
exception queue; bids stay sealed until authorised opening after the deadline."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from freezegun import freeze_time

from core.models import Project
from procurement.models import IndentLine
from procurement.tests.test_indent import _approved_mr, _indent, _it
from vendors.models import Vendor

pytestmark = pytest.mark.django_db


def _approved_indent(client_for, qty="100.000", key="r1"):
    m = _approved_mr(client_for, qty, key)
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    i = _indent(buyer, [{"mrLineId": m["lines"][0]["id"], "qty": qty}]).data
    _it(buyer, i["id"], "submit")
    _it(ap, i["id"], "approve")
    return buyer.get(f"/api/v1/indents/{i['id']}").data


def _rfq(buyer, indent, vendors, qty="100", deadline=None):
    p = Project.objects.get(code="SKY")
    deadline = deadline or timezone.now() + timedelta(days=3)
    return buyer.post(f"/api/v1/projects/{p.pk}/rfqs", {
        "title": "Cement for pier P3 pile cap", "bidDeadline": deadline.isoformat(), "deliveryTerms": "Ex-works, site unloading by vendor",
        "paymentTerms": "30 days after GRN", "vendorIds": [str(v.pk) for v in vendors],
        "lines": [{"indentLineId": indent["lines"][0]["id"], "qty": qty, "spec": "OPC 53, IS 269, MTC with each lot"}]}, format="json")


def _act(c, rid, action, **kw):
    v = c.get(f"/api/v1/rfqs/{rid}").data["version"]
    return c.post(f"/api/v1/rfqs/{rid}/actions", {"action": action, "expectedVersion": v, **kw}, format="json")


def _quote(c, rfq, rate="410"):
    return c.post(f"/api/v1/portal/rfqs/{rfq['id']}/quote", {"validityDays": 30, "lines": [
        {"rfqLineId": rfq["lines"][0]["id"], "rate": rate, "taxPct": "28", "freight": "1500", "leadTimeDays": 5}]}, format="json")


def test_sealed_bids_and_vendor_isolation(seeded, client_for):
    ind = _approved_indent(client_for)
    buyer = client_for("buyer")
    ganesh, western = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders"), Vendor.objects.get(legal_name="Western Crane & Launcher Hire")
    r = _rfq(buyer, ind, [ganesh])
    assert r.status_code == 201 and r.data["status"] == "draft"
    assert IndentLine.objects.get(pk=ind["lines"][0]["id"]).sourced_qty == 100  # balance held by the RFQ
    rid = r.data["id"]
    vg, vw = client_for("vendor.ganesh"), client_for("vendor.western")
    assert vg.get(f"/api/v1/portal/rfqs/{rid}").status_code == 404  # drafts are invisible to vendors
    pub = _act(buyer, rid, "publish")
    assert pub.data["status"] == "published" and pub.data["documentNo"].startswith("RFQ/APC/")
    assert [x["id"] for x in vg.get("/api/v1/portal/rfqs").data["items"]] == [rid]
    assert vw.get("/api/v1/portal/rfqs").data["items"] == []  # not invited
    assert vw.get(f"/api/v1/portal/rfqs/{rid}").status_code == 404
    assert _quote(vw, pub.data).status_code == 404
    assert _act(buyer, rid, "open").status_code == 403  # sealed until the deadline while an invited vendor has not answered
    q = _quote(vg, pub.data)
    assert q.status_code == 201 and q.data["myRevisions"] == 1 and q.data["myQuotes"][0]["lines"][0]["rate"] == "410"
    sealed = buyer.get(f"/api/v1/rfqs/{rid}").data
    assert sealed["bids"][0]["sealed"] and "lines" not in sealed["bids"][0]  # no rates before opening
    with freeze_time(timezone.now() + timedelta(days=4)):
        opened = _act(buyer, rid, "open")
        assert opened.status_code == 200 and opened.data["status"] == "opened"
        bid = opened.data["bids"][0]
        # landed = 410×100 + 28% tax + 1500 freight
        assert Decimal(bid["total"]) == Decimal("41000") + Decimal("11480") + Decimal("1500")


def test_late_bid_goes_to_exception_queue(seeded, client_for):
    ind = _approved_indent(client_for, key="r2")
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    ganesh = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    rid = _rfq(buyer, ind, [ganesh]).data["id"]
    pub = _act(buyer, rid, "publish").data
    vg = client_for("vendor.ganesh")
    with freeze_time(timezone.now() + timedelta(days=5)):
        late = _quote(vg, pub)
        assert late.status_code == 201
        d = buyer.get(f"/api/v1/rfqs/{rid}").data
        assert d["bids"][0]["isLate"] and d["bids"][0]["lateStatus"] == "pending" and not d["bids"][0]["countsInOpening"]
        qid = d["bids"][0]["id"]
        assert buyer.post(f"/api/v1/rfqs/{rid}/late/{qid}", {"accept": True, "note": "x"}, format="json").status_code == 403
        ok = ap.post(f"/api/v1/rfqs/{rid}/late/{qid}", {"accept": True, "note": "Courier delay, documented"}, format="json")
        assert ok.status_code == 200 and ok.data["bids"][0]["lateStatus"] == "accepted" and ok.data["bids"][0]["countsInOpening"]


def test_amendment_only_extends_deadline_and_is_audited(seeded, client_for):
    ind = _approved_indent(client_for, key="r3")
    buyer = client_for("buyer")
    ganesh = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    rid = _rfq(buyer, ind, [ganesh]).data["id"]
    pub = _act(buyer, rid, "publish").data
    earlier = (timezone.now() + timedelta(days=1)).isoformat()
    later = (timezone.now() + timedelta(days=7)).isoformat()
    assert _act(buyer, rid, "amend", bidDeadline=later).status_code == 422  # note required
    assert _act(buyer, rid, "amend", bidDeadline=earlier, note="pull in").status_code == 422  # cannot shorten
    a = _act(buyer, rid, "amend", bidDeadline=later, note="Spec clarified: MTC per lot")
    assert a.status_code == 200 and a.data["revision"] == 1 and a.data["bidDeadline"] > pub["bidDeadline"]
    assert client_for("vendor.ganesh").get(f"/api/v1/portal/rfqs/{rid}").data["revision"] == 1
    assert any(e["action"] == "rfq.amend" for e in buyer.get(f"/api/v1/rfqs/{rid}/history").data["audit"])


def test_eligibility_balance_and_cancel_release(seeded, client_for):
    ind = _approved_indent(client_for, qty="50.000", key="r4")
    buyer = client_for("buyer")
    blocked = Vendor.objects.get(legal_name="Deccan Bearings & Joints")
    ganesh = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    bad = _rfq(buyer, ind, [blocked], qty="50")
    assert bad.status_code == 422 and bad.data["code"] == "VENDOR_NOT_ELIGIBLE"
    assert _rfq(buyer, ind, [ganesh], qty="51").status_code == 422  # more than the indent balance
    rid = _rfq(buyer, ind, [ganesh], qty="50").data["id"]
    assert _rfq(buyer, ind, [ganesh], qty="1").status_code == 422  # already held by the first RFQ
    assert _act(buyer, rid, "cancel").data["status"] == "cancelled"
    assert IndentLine.objects.get(pk=ind["lines"][0]["id"]).to_source == 50  # released
    assert client_for("eng.sky").get(f"/api/v1/rfqs/{rid}").status_code == 404  # no rfq grant


def test_draft_rfq_edit_add_and_remove_vendors(seeded, client_for):
    # Live: a saved draft RFQ had no edit / add vendor option.
    ind = _approved_indent(client_for, key="draftedit")
    buyer = client_for("buyer")
    ganesh, western = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders"), Vendor.objects.get(legal_name="Western Crane & Launcher Hire")
    r = _rfq(buyer, ind, [ganesh]).data
    assert {"edit", "invite", "publish"} <= set(r["permittedActions"])
    added = _act(buyer, r["id"], "invite", vendorIds=[str(western.pk)])
    assert added.status_code == 200 and len(added.data["invites"]) == 2 and added.data["status"] == "draft"
    p = buyer.patch(f"/api/v1/rfqs/{r['id']}", {"expectedVersion": added.data["version"], "paymentTerms": "45 days", "vendorIds": [str(western.pk)]}, format="json")
    assert p.status_code == 200, p.data
    assert p.data["paymentTerms"] == "45 days" and [i["vendor"]["id"] for i in p.data["invites"]] == [str(western.pk)]
    pub = _act(buyer, r["id"], "publish")
    assert pub.data["status"] == "published" and "edit" not in pub.data["permittedActions"]
