"""Purchase document chain: from a PO, every linked document (indent, RFQ, comparison, PO) is shown with links, and the
next step is offered only to who may do it; comparison approval tells the buyer to raise the PO."""
import pytest

from core.models import Project
from masters.models import Item
from vendors.models import Vendor

pytestmark = pytest.mark.django_db


def test_chain_from_po_shows_linked_documents(seeded, client_for):
    p = Project.objects.get(code="SKY")
    ap = client_for("proc.approver")
    v = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    item = Item.objects.filter(is_active=True).first()
    r = ap.post(f"/api/v1/projects/{p.pk}/direct-po", {"vendorId": str(v.pk), "reason": "Urgent", "paymentTerms": "30 days",
                "lines": [{"itemId": str(item.pk), "qty": "10", "rate": "250"}]}, format="json")
    assert r.status_code == 201, r.data
    c = ap.get(f"/api/v1/procurement/chain?type=purchase_order&id={r.data['id']}")
    assert c.status_code == 200, c.data
    got = {s["key"]: s["docs"] for s in c.data["stages"]}
    assert got["indent"] and got["rfq"] and got["award"] and got["purchase_order"][0]["current"]
    assert got["purchase_order"][0]["link"] == f"/procurement/purchase-orders/{r.data['id']}"
    ind = got["indent"][0]["id"]
    c2 = ap.get(f"/api/v1/procurement/chain?type=indent&id={ind}")
    assert any(d["id"] == r.data["id"] for s in c2.data["stages"] for d in s["docs"])
    assert client_for("eng.sky").get(f"/api/v1/procurement/chain?type=purchase_order&id={r.data['id']}").status_code == 404
    assert ap.get("/api/v1/procurement/chain?type=bogus&id=x").status_code == 404
