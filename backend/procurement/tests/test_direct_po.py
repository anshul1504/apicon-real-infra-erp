"""Direct PO: the purchase manager orders straight from a vendor; the PO keeps the normal chain underneath (approved
indent, awarded RFQ, approved award) marked "Direct PO" with the reason; others cannot."""
from decimal import Decimal

import pytest

from core.models import Project
from masters.models import Item
from procurement.models import Award, Indent, PurchaseOrder, Rfq
from vendors.models import Vendor

pytestmark = pytest.mark.django_db


def test_direct_po_skips_the_chain_and_keeps_reason(seeded, client_for):
    p = Project.objects.get(code="SKY")
    ap, eng = client_for("proc.approver"), client_for("eng.sky")
    url = f"/api/v1/projects/{p.pk}/direct-po"
    chk = ap.get(url).data
    assert chk["allowed"] and chk["vendors"]
    v = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    item = Item.objects.filter(is_active=True).first()
    body = {"vendorId": str(v.pk), "reason": "", "paymentTerms": "30 days", "lines": [{"itemId": str(item.pk), "qty": "10", "rate": "250", "spec": "Grade Fe500D · 12 mm"}]}
    assert ap.post(url, body, format="json").status_code == 422  # reason required
    body["reason"] = "Urgent — pour tomorrow"
    r = ap.post(url, body, format="json")
    assert r.status_code == 201, r.data
    po = PurchaseOrder.objects.get(pk=r.data["id"])
    assert po.status == "draft" and po.vendor == v and po.subtotal == Decimal("2500.00") and "Direct PO" in po.notes
    assert po.award.status == Award.Status.APPROVED and po.award.rfq.status == Rfq.Status.AWARDED
    assert Indent.objects.filter(status=Indent.Status.APPROVED, notes__contains="Urgent").exists()
    assert client_for("buyer").get(url).data["allowed"]  # buyer may make a direct PO too
    assert eng.get(url).status_code in (200, 404) and not (eng.get(url).data or {}).get("allowed")
    assert eng.post(url, body, format="json").status_code in (403, 404)


def test_po_issued_from_chosen_company(seeded, client_for):
    """Client: choose which company the PO is issued in (letterhead, GSTIN, number series); other orgs' companies refused."""
    from core.models import LegalEntity, Organisation
    p = Project.objects.get(code="SKY")
    other = LegalEntity.objects.create(org_id=p.org_id, code="APJV", name="Apicon JV Infra", gstin="23ABCDE1234F1Z5", state="Madhya Pradesh")
    ap = client_for("proc.approver")
    url = f"/api/v1/projects/{p.pk}/direct-po"
    chk = ap.get(url).data
    assert chk["entities"][0]["id"] == str(p.entity_id) and any(e["id"] == str(other.pk) for e in chk["entities"])
    v = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    item = Item.objects.filter(is_active=True).first()
    body = {"vendorId": str(v.pk), "reason": "Urgent", "issuingEntityId": str(other.pk),
            "lines": [{"itemId": str(item.pk), "qty": "1", "rate": "100"}]}
    r = ap.post(url, body, format="json")
    assert r.status_code == 201, r.data
    assert r.data["billTo"]["name"] == "Apicon JV Infra" and r.data["issuingEntity"]["code"] == "APJV"
    assert r.data["placeOfSupply"] == "Madhya Pradesh"
    po = PurchaseOrder.objects.get(pk=r.data["id"])
    assert po.entity_id == p.entity_id  # project's books / access unchanged
    b = client_for("buyer")
    v2 = b.get(f"/api/v1/purchase-orders/{po.pk}").data["version"]
    s = b.post(f"/api/v1/purchase-orders/{po.pk}/transitions", {"action": "submit", "expectedVersion": v2}, format="json")
    assert s.status_code == 200 and "/APJV/" in s.data["documentNo"]
    stranger = LegalEntity.objects.create(org=Organisation.objects.create(name="Other Co"), code="OTH", name="Other")
    body["issuingEntityId"] = str(stranger.pk)
    assert ap.post(url, body, format="json").status_code == 404
