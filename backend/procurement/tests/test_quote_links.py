"""Vendor quote links: publishing an RFQ emails each invited vendor a signed link; the vendor quotes without a login,
the bid lands sealed in the RFQ (via=link) for comparison, the buyer is notified, and rotated / forged links fail."""
import re
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from notify.models import Notification
from procurement import tasks
from procurement.models import Quotation, RfqInvite
from procurement.tests.test_rfq import _act, _approved_indent, _rfq
from vendors.models import Vendor, VendorContact

pytestmark = pytest.mark.django_db


@pytest.fixture
def inline_tasks(monkeypatch):
    monkeypatch.setattr(tasks.send_quote_links, "delay", lambda *a, **k: tasks.send_quote_links(*a, **k))


def _token(msg):
    return re.search(r"/quote/([^\s\"'<>]+)", msg.body).group(1)


def test_emailed_link_quote_lands_sealed_and_notifies_buyer(seeded, client_for, inline_tasks, django_capture_on_commit_callbacks):
    ganesh = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    VendorContact.objects.create(vendor=ganesh, name="Sales desk", email="sales@ganeshsteel.in", is_primary=True)
    buyer = client_for("buyer")
    rid = _rfq(buyer, _approved_indent(client_for, key="ql1"), [ganesh]).data["id"]
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        pub = _act(buyer, rid, "publish").data
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["sales@ganeshsteel.in"]
    assert pub["documentNo"] in mail.outbox[0].subject
    token = _token(mail.outbox[0])

    anon = APIClient()
    page = anon.get(f"/api/v1/public/quote/{token}")
    assert page.status_code == 200 and page.data["accepting"] and page.data["vendor"]["name"] == ganesh.legal_name
    assert page.data["myQuotes"] == [] and len(page.data["rfq"]["lines"]) == 1
    assert RfqInvite.objects.get(rfq_id=rid, vendor=ganesh).link_opened_at is not None
    line = page.data["rfq"]["lines"][0]["id"]
    bad = anon.post(f"/api/v1/public/quote/{token}", {"lines": [{"rfqLineId": line, "rate": "400"}]}, format="json")
    assert bad.status_code == 422  # the submitter's name is required
    ok = anon.post(f"/api/v1/public/quote/{token}", {"name": "R. Agarwal", "validityDays": 45, "lines": [
        {"rfqLineId": line, "rate": "405", "taxPct": "28", "freight": "1200", "leadTimeDays": 4}]}, format="json")
    assert ok.status_code == 201 and ok.data["inviteStatus"] == "quoted" and ok.data["myQuotes"][0]["lines"][0]["rate"] == "405"
    q = Quotation.objects.get(rfq_id=rid, vendor=ganesh)
    assert q.via == "link" and q.submitted_by_id is None and q.submitted_name == "R. Agarwal"

    d = buyer.get(f"/api/v1/rfqs/{rid}").data
    assert d["bids"][0]["sealed"] and "lines" not in d["bids"][0] and d["bids"][0]["via"] == "link"  # sealed until opening
    assert d["invites"][0]["link"]["sentTo"] == "sales@ganeshsteel.in"
    assert Notification.objects.filter(user__username="buyer", source_key=f"rfqquote:{q.pk}").exists()


def test_forged_rotated_and_demo_links(seeded, client_for, inline_tasks, django_capture_on_commit_callbacks):
    ganesh = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    VendorContact.objects.create(vendor=ganesh, name="Sales", email="sales@ganeshsteel.in", is_primary=True)
    western = Vendor.objects.get(legal_name="Western Crane & Launcher Hire")
    VendorContact.objects.create(vendor=western, name="Demo", email="ops@western.demo")
    buyer = client_for("buyer")
    rid = _rfq(buyer, _approved_indent(client_for, key="ql2"), [ganesh, western]).data["id"]
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        _act(buyer, rid, "publish")
    assert [m.to for m in mail.outbox] == [["sales@ganeshsteel.in"]]  # demo domains are never mailed
    old = _token(mail.outbox[0])
    anon = APIClient()
    assert anon.get(f"/api/v1/public/quote/{old[:-3]}abc").status_code == 404  # forged signature
    # buyer reports + rotates; the old link stops working
    res = buyer.post(f"/api/v1/rfqs/{rid}/send-links", {"rotate": True}, format="json")
    rows = {r["vendor"]: r for r in res.data["items"]}
    assert rows[ganesh.legal_name]["sent"] and not rows[western.legal_name]["sent"] and "demo" in rows[western.legal_name]["reason"]
    assert anon.get(f"/api/v1/public/quote/{old}").status_code == 404
    assert anon.get(f"/api/v1/public/quote/{_token(mail.outbox[-1])}").status_code == 200
    # copy-link for WhatsApp etc. is audited and only for staff with RFQ rights
    link = buyer.post(f"/api/v1/rfqs/{rid}/quote-link", {"vendorId": str(western.pk)}, format="json")
    assert {"phone", "documentNo", "title", "deadline"} <= set(link.data)  # WhatsApp button on the vendor card
    assert link.status_code == 200 and "/quote/" in link.data["url"]
    assert client_for("vendor.ganesh").post(f"/api/v1/rfqs/{rid}/quote-link", {"vendorId": str(western.pk)}, format="json").status_code in (403, 404)
    # the vendor can decline from its link
    wt = link.data["url"].rsplit("/quote/", 1)[1]
    assert anon.post(f"/api/v1/public/quote/{wt}/decline", {"reason": "No stock"}, format="json").status_code == 200
    assert RfqInvite.objects.get(rfq_id=rid, vendor=western).status == "declined"


def test_link_stops_taking_bids_once_opened(seeded, client_for, inline_tasks, django_capture_on_commit_callbacks):
    from freezegun import freeze_time
    ganesh = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    VendorContact.objects.create(vendor=ganesh, name="Sales", email="sales@ganeshsteel.in", is_primary=True)
    buyer = client_for("buyer")
    rid = _rfq(buyer, _approved_indent(client_for, key="ql3"), [ganesh]).data["id"]
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        _act(buyer, rid, "publish")
    token = _token(mail.outbox[0])
    with freeze_time(timezone.now() + timedelta(days=4)):
        _act(buyer, rid, "open")
        page = APIClient().get(f"/api/v1/public/quote/{token}")
        assert page.status_code == 200 and not page.data["accepting"]


def test_vendor_offers_different_spec_and_grade(seeded, client_for, inline_tasks, django_capture_on_commit_callbacks):
    """Vendor sees grade apart from size, may offer another spec / grade, and purchase + management get the notice;
    the comparison shows the offer as a different spec (justify before award)."""
    from procurement.models import RfqLine
    from procurement.rfq_api import split_grade
    assert split_grade("Grade Fe500D · 12 mm · IS 1786") == {"grade": "Fe500D", "size": "12 mm · IS 1786"}
    assert split_grade("OPC 53") == {"grade": "", "size": "OPC 53"}
    ganesh = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    VendorContact.objects.create(vendor=ganesh, name="Sales desk", email="sales@ganeshsteel.in", is_primary=True)
    buyer = client_for("buyer")
    rid = _rfq(buyer, _approved_indent(client_for, key="ql9"), [ganesh]).data["id"]
    RfqLine.objects.filter(rfq_id=rid).update(spec="Grade 53 · OPC, IS 269")
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        _act(buyer, rid, "publish")
    token = _token(mail.outbox[0])
    anon = APIClient()
    ln = anon.get(f"/api/v1/public/quote/{token}").data["rfq"]["lines"][0]
    assert ln["grade"] == "53" and ln["size"] == "OPC, IS 269"
    ok = anon.post(f"/api/v1/public/quote/{token}", {"name": "R. Agarwal", "validityDays": 30, "paymentTerms": "30 days credit", "lines": [
        {"rfqLineId": ln["id"], "rate": "390", "leadTimeDays": 5, "offeredGrade": "43", "offeredSpec": "OPC, IS 8112"}]}, format="json")
    assert ok.status_code == 201
    mine = ok.data["myQuotes"][0]
    assert mine["lines"][0]["offeredGrade"] == "43" and mine["lines"][0]["offeredSpec"] == "OPC, IS 8112" and mine["paymentTerms"] == "30 days credit"
    q = Quotation.objects.get(rfq_id=rid, vendor=ganesh)
    assert Notification.objects.filter(user__username="mgmt", source_key__startswith=f"rfqquote:{q.pk}").exists()


def test_short_link_make_model_and_alternative_offer(seeded, client_for, inline_tasks, django_capture_on_commit_callbacks):
    """Link is short (code, not a long signed token); vendor fills make / model / phase for a machine and offers an
    alternative machine; comparison data carries both."""
    from procurement.models import RfqLine
    ganesh = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    VendorContact.objects.create(vendor=ganesh, name="Sales desk", email="sales@ganeshsteel.in", is_primary=True)
    buyer = client_for("buyer")
    rid = _rfq(buyer, _approved_indent(client_for, key="ql10"), [ganesh]).data["id"]
    RfqLine.objects.filter(rfq_id=rid).update(spec="TMT cutting machine · 3 phase")
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        _act(buyer, rid, "publish")
    token = _token(mail.outbox[0])
    assert len(token) <= 16 and ":" not in token
    anon = APIClient()
    ln = anon.get(f"/api/v1/public/quote/{token}").data["rfq"]["lines"][0]
    assert ln["isMachine"]
    ok = anon.post(f"/api/v1/public/quote/{token}", {"name": "R. Agarwal", "validityDays": 30, "paymentTerms": "30 days", "lines": [
        {"rfqLineId": ln["id"], "rate": "98000", "offeredDetails": {"make": "Sumo", "model": "TC-42", "phase": "3 phase", "junk": "x"},
         "alternatives": [{"description": "Cutting machine 52 mm heavy duty", "make": "Kirloskar", "rate": "125000", "leadTimeDays": 10}]}]}, format="json")
    assert ok.status_code == 201, ok.data
    l = ok.data["myQuotes"][0]["lines"][0]
    assert l["offeredDetails"] == {"make": "Sumo", "model": "TC-42", "phase": "3 phase"}
    assert l["alternatives"][0]["make"] == "Kirloskar" and l["alternatives"][0]["rate"] == "125000.00"
    assert RfqInvite.objects.get(rfq_id=rid, vendor=ganesh).link_code == token


def test_bids_open_early_once_every_vendor_answered(seeded, client_for, inline_tasks, django_capture_on_commit_callbacks):
    ganesh = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    VendorContact.objects.create(vendor=ganesh, name="Sales desk", email="sales@ganeshsteel.in", is_primary=True)
    buyer = client_for("buyer")
    rid = _rfq(buyer, _approved_indent(client_for, key="ql11"), [ganesh]).data["id"]
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        _act(buyer, rid, "publish")
    token = _token(mail.outbox[0])
    anon = APIClient()
    ln = anon.get(f"/api/v1/public/quote/{token}").data["rfq"]["lines"][0]
    assert anon.post(f"/api/v1/public/quote/{token}", {"name": "R", "validityDays": 30, "paymentTerms": "30 days",
                     "lines": [{"rfqLineId": ln["id"], "rate": "390"}]}, format="json").status_code == 201
    assert Notification.objects.filter(source_key__startswith=f"rfqall:{rid}:").exists()
    detail = buyer.get(f"/api/v1/rfqs/{rid}").data
    assert "open" in detail["permittedActions"] or "open" in client_for("proc.approver").get(f"/api/v1/rfqs/{rid}").data["permittedActions"]


def test_vendor_quotes_only_an_alternative_instead_of_the_requested_item(seeded, client_for, inline_tasks, django_capture_on_commit_callbacks):
    """No rate for the requested item: the alternative stands in its place; buyer comparison shows asked vs offered."""
    from procurement.models import QuotationLine
    ganesh = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    VendorContact.objects.create(vendor=ganesh, name="Sales desk", email="sales@ganeshsteel.in", is_primary=True)
    buyer = client_for("buyer")
    rid = _rfq(buyer, _approved_indent(client_for, key="ql11"), [ganesh]).data["id"]
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        _act(buyer, rid, "publish")
    token = _token(mail.outbox[0])
    anon = APIClient()
    ln = anon.get(f"/api/v1/public/quote/{token}").data["rfq"]["lines"][0]
    bad = anon.post(f"/api/v1/public/quote/{token}", {"name": "R", "validityDays": 30, "paymentTerms": "30 days", "lines": [{"rfqLineId": ln["id"]}]}, format="json")
    assert bad.status_code == 422
    ok = anon.post(f"/api/v1/public/quote/{token}", {"name": "R. Agarwal", "validityDays": 30, "paymentTerms": "30 days", "lines": [
        {"rfqLineId": ln["id"], "rate": None,
         "alternatives": [{"description": "Fe550 TMT bar", "make": "Kamdhenu", "spec": "25 mm", "rate": "61", "taxPct": "18", "leadTimeDays": 5}]}]}, format="json")
    assert ok.status_code == 201, ok.data
    ql = QuotationLine.objects.get(quotation__rfq_id=rid)
    assert ql.instead and ql.rate == 61 and ql.offered_item == "Fe550 TMT bar" and ql.offered_details == {"make": "Kamdhenu"} and ql.lead_time_days == 5
    l = ok.data["myQuotes"][0]["lines"][0]
    assert l["instead"] is True
