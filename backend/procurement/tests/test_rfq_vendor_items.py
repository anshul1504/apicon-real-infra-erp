"""RFQ with per-vendor item sets (overlap allowed): each vendor sees and quotes only its own items; comparison and
'Not quoted by' respect the sets; split award across vendors reaches one PO per vendor."""
from datetime import timedelta

import pytest
from django.utils import timezone
from freezegun import freeze_time

from procurement.models import RfqInvite
from procurement.tests.test_award import _award, _cmp, _t
from procurement.tests.test_po import _po
from procurement.tests.test_rfq import _act, _approved_indent
from projects.models import Project
from vendors.models import Vendor

pytestmark = pytest.mark.django_db


def _q(c, rid, line_ids, rate):
    return c.post(f"/api/v1/portal/rfqs/{rid}/quote", {"validityDays": 30, "lines": [
        {"rfqLineId": i, "rate": rate, "taxPct": "18", "freight": "0", "leadTimeDays": 5} for i in line_ids]}, format="json")


def test_per_vendor_items_end_to_end(seeded, client_for):
    i1, i2 = _approved_indent(client_for, key="vi1"), _approved_indent(client_for, key="vi2")
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    g = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    w = Vendor.objects.get(legal_name="Western Crane & Launcher Hire")
    l1, l2 = i1["lines"][0]["id"], i2["lines"][0]["id"]
    p = Project.objects.get(code="SKY")
    body = {"title": "Pier P3 materials", "bidDeadline": (timezone.now() + timedelta(days=3)).isoformat(),
            "vendorIds": [str(g.pk), str(w.pk)],
            "lines": [{"indentLineId": l1, "qty": "100"}, {"indentLineId": l2, "qty": "100"}]}
    # every invited vendor needs at least one item (items without a vendor are allowed — see test below)
    bad = buyer.post(f"/api/v1/projects/{p.pk}/rfqs", {**body, "vendorLines": {str(g.pk): [l1]}}, format="json")
    assert bad.status_code == 422
    # Ganesh quotes both items; Western only item 2 (overlap on item 2)
    r = buyer.post(f"/api/v1/projects/{p.pk}/rfqs", {**body, "vendorLines": {str(g.pk): [l1, l2], str(w.pk): [l2]}}, format="json")
    assert r.status_code == 201, r.data
    rid = r.data["id"]
    ln = sorted(r.data["lines"], key=lambda x: x["lineNo"])
    rl = {l1: ln[0]["id"], l2: ln[1]["id"]}  # lines keep the order given
    assert RfqInvite.objects.get(rfq_id=rid, vendor=w).lines.count() == 1
    assert RfqInvite.objects.get(rfq_id=rid, vendor=g).lines.count() == 0  # all items → no subset stored
    assert _act(buyer, rid, "publish").status_code == 200

    vg, vw = client_for("vendor.ganesh"), client_for("vendor.western")
    assert [x["id"] for x in vw.get(f"/api/v1/portal/rfqs/{rid}").data["lines"]] == [rl[l2]]
    assert len(vg.get(f"/api/v1/portal/rfqs/{rid}").data["lines"]) == 2
    assert _q(vw, rid, [rl[l1], rl[l2]], "400").status_code == 422  # cannot quote an item not asked
    assert _q(vg, rid, [rl[l1]], "410").status_code == 422  # must quote all its own items
    assert _q(vw, rid, [rl[l2]], "395").status_code in (200, 201)
    assert _q(vg, rid, [rl[l1], rl[l2]], "410").status_code in (200, 201)

    with freeze_time(timezone.now() + timedelta(days=4)):
        assert _act(ap, rid, "open").status_code == 200
        c = _cmp(buyer, rid).data
        byline = {ln["id"]: ln for ln in c["lines"]}
        a, b = byline[rl[l1]], byline[rl[l2]]
        assert a["asked"] == 1 and a["missing"] == [] and len(a["offers"]) == 1
        assert b["asked"] == 2 and [o["vendor"]["id"] for o in b["offers"] if o["rank"] == 1] == [str(w.pk)]
        vs = {v["vendor"]["id"]: v for v in c["vendors"]}
        assert (vs[str(g.pk)]["quoted"], vs[str(g.pk)]["asked"], vs[str(g.pk)]["l1"]) == (2, 2, 1)
        assert (vs[str(w.pk)]["quoted"], vs[str(w.pk)]["asked"], vs[str(w.pk)]["l1"]) == (1, 1, 1)

        picks = [{"quoteLineId": o["quoteLineId"], "qty": "100"} for ln in c["lines"] for o in ln["offers"] if o["rank"] == 1]
        aw = _award(buyer, rid, picks, justification="Item-wise L1 across two vendors")
        assert aw.status_code in (200, 201), aw.data
        assert _t(buyer, aw.data["id"], "submit").status_code == 200
        assert _t(ap, aw.data["id"], "approve").status_code == 200
        assert _po(buyer, aw.data, g, qty="100").status_code == 201
        assert _po(buyer, aw.data, w, qty="100").status_code == 201


def test_close_bidding_and_create_po_from_one_vendor_bid(seeded, client_for):
    """Urgent: one vendor quoted, buyer closes bidding (others' links stop), orders 1 of 2 items from that bid;
    the other item stays open for another vendor's PO from the same RFQ."""
    i1, i2 = _approved_indent(client_for, key="cp1"), _approved_indent(client_for, key="cp2")
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    g = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    w = Vendor.objects.get(legal_name="Western Crane & Launcher Hire")
    p = Project.objects.get(code="SKY")
    r = buyer.post(f"/api/v1/projects/{p.pk}/rfqs", {"title": "Urgent", "bidDeadline": (timezone.now() + timedelta(days=3)).isoformat(),
                   "vendorIds": [str(g.pk), str(w.pk)], "lines": [{"indentLineId": i1["lines"][0]["id"], "qty": "100"},
                                                                  {"indentLineId": i2["lines"][0]["id"], "qty": "100"}]}, format="json")
    rid = r.data["id"]
    ln = sorted(r.data["lines"], key=lambda x: x["lineNo"])
    assert _act(buyer, rid, "publish").status_code == 200
    assert "close" not in buyer.get(f"/api/v1/rfqs/{rid}").data["permittedActions"]  # no quote yet
    assert _q(client_for("vendor.ganesh"), rid, [ln[0]["id"], ln[1]["id"]], "410").status_code in (200, 201)
    assert "close" in buyer.get(f"/api/v1/rfqs/{rid}").data["permittedActions"]
    assert _act(buyer, rid, "close").status_code == 422  # reason required
    assert _act(buyer, rid, "close", note="Urgent pour").status_code == 200
    assert _q(client_for("vendor.western"), rid, [ln[0]["id"], ln[1]["id"]], "390").status_code == 409  # link closed
    c = _cmp(buyer, rid).data
    o1 = next(o for o in c["lines"][0]["offers"] if o["vendor"]["id"] == str(g.pk))
    res = buyer.post(f"/api/v1/rfqs/{rid}/vendor-po", {"vendorId": str(g.pk), "lines": [{"quoteLineId": o1["quoteLineId"], "qty": "100"}]}, format="json")
    assert res.status_code == 201, res.data
    aid = res.data["awardId"]
    if res.data["status"] != "approved":
        assert _t(ap, aid, "approve").status_code == 200
    d = buyer.get(f"/api/v1/rfqs/{rid}").data
    assert d["status"] == "opened" and d["vendorPicks"][0]["vendor"]["id"] == str(g.pk) and d["award"] is None
    assert _po(buyer, {"id": aid}, g, qty="100").status_code == 201
    # same item cannot be ordered twice; the other item is still free
    assert buyer.post(f"/api/v1/rfqs/{rid}/vendor-po", {"vendorId": str(g.pk), "lines": [{"quoteLineId": o1["quoteLineId"], "qty": "1"}]}, format="json").status_code == 422
    o2 = next(o for o in c["lines"][1]["offers"] if o["vendor"]["id"] == str(g.pk))
    assert buyer.post(f"/api/v1/rfqs/{rid}/vendor-po", {"vendorId": str(g.pk), "lines": [{"quoteLineId": o2["quoteLineId"], "qty": "100"}]}, format="json").status_code == 201


def test_unassigned_items_stay_and_vendor_items_change_while_open(seeded, client_for):
    """All request items stay on the RFQ even if no vendor got them yet; while bidding is open the buyer invites another
    vendor for chosen items and changes an invited vendor's items — each vendor's link shows exactly its items."""
    ind = [_approved_indent(client_for, key=f"ui{n}") for n in range(3)]
    buyer = client_for("buyer")
    g = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    w = Vendor.objects.get(legal_name="Western Crane & Launcher Hire")
    il = [i["lines"][0]["id"] for i in ind]
    p = Project.objects.get(code="SKY")
    r = buyer.post(f"/api/v1/projects/{p.pk}/rfqs", {"title": "Deck plates", "bidDeadline": (timezone.now() + timedelta(days=3)).isoformat(),
                   "vendorIds": [str(g.pk)], "vendorLines": {str(g.pk): [il[0]]},
                   "lines": [{"indentLineId": x, "qty": "50"} for x in il]}, format="json")
    assert r.status_code == 201, r.data
    rid = r.data["id"]
    rl = [x["id"] for x in sorted(r.data["lines"], key=lambda x: x["lineNo"])]
    assert len(rl) == 3  # items 2 and 3 kept with no vendor yet
    inv = {i["vendor"]["id"]: i for i in r.data["invites"]}
    assert inv[str(g.pk)]["lineIds"] == [rl[0]]
    assert _act(buyer, rid, "publish").status_code == 200

    vg, vw = client_for("vendor.ganesh"), client_for("vendor.western")
    assert [x["id"] for x in vg.get(f"/api/v1/portal/rfqs/{rid}").data["lines"]] == [rl[0]]

    # invite another vendor for item 2 only
    assert _act(buyer, rid, "invite", vendorIds=[str(w.pk)], lineIds=[rl[1]]).status_code == 200
    assert [x["id"] for x in vw.get(f"/api/v1/portal/rfqs/{rid}").data["lines"]] == [rl[1]]

    # change Ganesh's items to 1 and 3
    assert _act(buyer, rid, "set_items", vendorIds=[str(g.pk)], lineIds=[rl[0], rl[2]]).status_code == 200
    assert sorted(x["id"] for x in vg.get(f"/api/v1/portal/rfqs/{rid}").data["lines"]) == sorted([rl[0], rl[2]])
    # all items → no subset stored, link shows everything
    assert _act(buyer, rid, "set_items", vendorIds=[str(g.pk)], lineIds=rl).status_code == 200
    assert RfqInvite.objects.get(rfq_id=rid, vendor=g).lines.count() == 0
    assert len(vg.get(f"/api/v1/portal/rfqs/{rid}").data["lines"]) == 3
    # nothing picked is refused
    assert _act(buyer, rid, "set_items", vendorIds=[str(g.pk)], lineIds=[]).status_code == 422
