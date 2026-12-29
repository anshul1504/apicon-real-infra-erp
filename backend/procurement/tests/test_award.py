"""PR-04 acceptance: a split award cannot exceed the indent balance; original quotations remain retrievable;
non-lowest/substitute awards need justification; currency and UOM are normalised before ranking."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from freezegun import freeze_time

from masters.models import Uom
from procurement.models import IndentLine
from procurement.tests.test_rfq import _act, _approved_indent, _quote, _rfq
from vendors.models import Vendor

pytestmark = pytest.mark.django_db


def _opened(client_for, key, extra_vendor=False, qty="100.000"):
    ind = _approved_indent(client_for, qty=qty, key=key)
    buyer = client_for("buyer")
    g = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    w = Vendor.objects.get(legal_name="Western Crane & Launcher Hire")
    vendors = [g, w]
    third = None
    if extra_vendor:
        third = Vendor.objects.filter(status="active").exclude(pk__in=[g.pk, w.pk]).first()
        vendors.append(third)
    rfq = _rfq(buyer, ind, vendors, qty=str(Decimal(qty).normalize())).data
    pub = _act(buyer, rfq["id"], "publish").data
    _quote(client_for("vendor.ganesh"), pub, rate="410")
    _quote(client_for("vendor.western"), pub, rate="400")
    return ind, pub, g, w, third


def _cmp(c, rid):
    return c.get(f"/api/v1/rfqs/{rid}/comparison")


def _offer(cmp, vendor):
    return next(o for o in cmp["lines"][0]["offers"] if o["vendor"]["id"] == str(vendor.pk))


def _award(c, rid, lines, justification="", version=None):
    body = {"lines": lines, "justification": justification}
    if version is not None:
        body["expectedVersion"] = version
    return c.post(f"/api/v1/rfqs/{rid}/award", body, format="json")


def _t(c, aid, action, note=""):
    v = c.get(f"/api/v1/awards/{aid}").data["version"]
    return c.post(f"/api/v1/awards/{aid}/transitions", {"action": action, "expectedVersion": v, "note": note}, format="json")


def test_split_award_rules_and_approval(seeded, client_for):
    ind, pub, g, w, _ = _opened(client_for, "a1")
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    rid = pub["id"]
    assert _cmp(buyer, rid).status_code == 403  # sealed until opened
    with freeze_time(timezone.now() + timedelta(days=4)):
        _act(buyer, rid, "open")
        cmp = _cmp(buyer, rid).data
        lw, lg = _offer(cmp, w), _offer(cmp, g)
        assert (lw["rank"], lg["rank"]) == (1, 2) and cmp["canAward"]
        # non-lowest without reason
        bad = _award(buyer, rid, [{"quoteLineId": lg["quoteLineId"], "qty": "100"}])
        assert bad.status_code == 422 and "L2" in str(bad.data)
        # split beyond the indent balance
        over = _award(buyer, rid, [{"quoteLineId": lw["quoteLineId"], "qty": "70"},
                                   {"quoteLineId": lg["quoteLineId"], "qty": "40", "reason": "Second source for pour P4"}], "Two sources")
        assert over.status_code == 422 and "exceeds" in str(over.data)
        # split without justification
        nojust = _award(buyer, rid, [{"quoteLineId": lw["quoteLineId"], "qty": "60"},
                                     {"quoteLineId": lg["quoteLineId"], "qty": "40", "reason": "Second source"}])
        assert nojust.status_code == 422 and "justification" in nojust.data["fieldErrors"]
        ok = _award(buyer, rid, [{"quoteLineId": lw["quoteLineId"], "qty": "60"},
                                 {"quoteLineId": lg["quoteLineId"], "qty": "40", "reason": "Second source for pour P4"}],
                    "Single vendor cannot supply 100 MT within the pour window")
        assert ok.status_code == 200 and ok.data["status"] == "draft" and len(ok.data["vendors"]) == 2
        assert _award(buyer, rid, [{"quoteLineId": lw["quoteLineId"], "qty": "100"}]).data["code"] == "AWARD_EXISTS"
        aid = ok.data["id"]
        sub = _t(buyer, aid, "submit")
        assert sub.status_code == 200 and sub.data["documentNo"].startswith("AWD/APC/")
        assert "approve" not in sub.data["permittedActions"]  # buyer cannot approve own award
        assert _t(buyer, aid, "approve").status_code in (403, 409)
        done = _t(ap, aid, "approve")
        assert done.status_code == 200 and done.data["status"] == "approved"
        r = buyer.get(f"/api/v1/rfqs/{rid}").data
        assert r["status"] == "awarded" and r["award"]["status"] == "approved"
        assert len(r["bids"]) == 2 and all("lines" in b for b in r["bids"])  # original quotations retrievable
        assert IndentLine.objects.get(pk=ind["lines"][0]["id"]).to_source == 0  # fully awarded
        assert _act(buyer, rid, "cancel", note="x").status_code == 409


def test_partial_award_releases_balance_and_return_flow(seeded, client_for):
    ind, pub, g, w, _ = _opened(client_for, "a2")
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    rid = pub["id"]
    with freeze_time(timezone.now() + timedelta(days=4)):
        _act(buyer, rid, "open")
        lw = _offer(_cmp(buyer, rid).data, w)
        a = _award(buyer, rid, [{"quoteLineId": lw["quoteLineId"], "qty": "60"}]).data
        _t(buyer, a["id"], "submit")
        assert _t(ap, a["id"], "return").status_code == 422  # note required
        ret = _t(ap, a["id"], "return", "Confirm whether 60 MT covers the pier cap")
        assert ret.data["status"] == "returned"
        again = _award(buyer, rid, [{"quoteLineId": lw["quoteLineId"], "qty": "60"}], version=ret.data["version"])
        assert again.status_code == 200
        _t(buyer, a["id"], "submit")
        assert _t(ap, a["id"], "approve").data["status"] == "approved"
        assert IndentLine.objects.get(pk=ind["lines"][0]["id"]).to_source == 40  # unawarded qty back to indent


def test_currency_and_uom_normalised_before_ranking(seeded, client_for):
    ind, pub, g, w, third = _opened(client_for, "a3", extra_vendor=True)
    buyer = client_for("buyer")
    rid = pub["id"]
    bag = Uom.objects.exclude(code=pub["lines"][0]["uom"]).first()
    # offline quote: USD 50 per pack of 10 units at ₹83/USD → ₹415 per RFQ unit
    rec = buyer.post(f"/api/v1/rfqs/{rid}/quotes", {"vendorId": str(third.pk), "currency": "USD", "fxRate": "83", "lines": [
        {"rfqLineId": pub["lines"][0]["id"], "rate": "50", "quoteUomId": str(bag.pk), "uomFactor": "10", "taxPct": "28",
         "freight": "0", "offeredItem": "PPC equivalent"}]}, format="json")
    assert rec.status_code == 200
    bad = buyer.post(f"/api/v1/rfqs/{rid}/quotes", {"vendorId": str(third.pk), "currency": "INR", "fxRate": "2", "lines": [
        {"rfqLineId": pub["lines"][0]["id"], "rate": "50"}]}, format="json")
    assert bad.status_code == 422
    with freeze_time(timezone.now() + timedelta(days=4)):
        _act(buyer, rid, "open")
        cmp = _cmp(buyer, rid).data
        t = _offer(cmp, third)
        assert t["unitRateInr"] == "415" and t["substitute"] and t["rank"] == 2  # landed/unit: W 527 < this 531.20 < G 539.80
        sub = _award(buyer, rid, [{"quoteLineId": t["quoteLineId"], "qty": "100"}])
        assert sub.status_code == 422 and "substitute" in str(sub.data)


def test_vendor_alternative_can_be_awarded_and_reaches_po(seeded, client_for):
    """A vendor's alternative ("if not this, take this") is its own awardable offer; it needs a justification; the award
    carries its rate and description and the PO line says what is actually supplied."""
    from procurement.models import AwardLine, QuotationLine
    from procurement.tests.test_po import _po, _pt
    ind, pub, g, w, _ = _opened(client_for, "a9")
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    rid = pub["id"]
    ql = QuotationLine.objects.get(quotation__rfq_id=rid, quotation__vendor=g, quotation__is_current=True)
    ql.alternatives = [{"description": "TMT 500D from secondary mill", "make": "Kamdhenu", "rate": "395", "taxPct": "18", "leadTimeDays": 3}]
    ql.save(update_fields=["alternatives"])
    with freeze_time(timezone.now() + timedelta(days=4)):
        assert _act(ap, rid, "open").status_code == 200
        offers = _cmp(buyer, rid).data["lines"][0]["offers"]
        alt = next(o for o in offers if o["altIndex"] == 0)
        assert alt["quoteLineId"] == f"{ql.pk}:alt0" and alt["rank"] is None and Decimal(alt["unitRateInr"]) == Decimal("395")
        assert _award(buyer, rid, [{"quoteLineId": alt["quoteLineId"], "qty": "100"}]).status_code == 422  # justify
        r = _award(buyer, rid, [{"quoteLineId": alt["quoteLineId"], "qty": "100", "reason": "Faster delivery, same grade"}])
        assert r.status_code in (200, 201), r.data
        al = AwardLine.objects.get(award_id=r.data["id"])
        assert al.alt_index == 0 and al.rate == Decimal("395") and "Kamdhenu" in al.offered
        assert r.data["lines"][0]["quoteLineId"] == f"{ql.pk}:alt0"
        assert _t(buyer, r.data["id"], "submit").status_code == 200
        assert _t(ap, r.data["id"], "approve").status_code == 200
        po = _po(buyer, r.data, g, qty="100")
        assert po.status_code == 201, po.data
        assert po.data["lines"][0]["spec"].startswith("Alternative: TMT 500D") and Decimal(po.data["lines"][0]["rate"]) == Decimal("395")
