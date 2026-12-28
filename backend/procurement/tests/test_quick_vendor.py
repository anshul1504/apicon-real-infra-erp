"""Buyer adds a vendor from the RFQ / Direct PO screen: active at once (invitable), KYC later; duplicates reuse."""
import pytest

from core.models import AuditEvent, Project
from notify.models import Notification
from vendors.models import Vendor

pytestmark = pytest.mark.django_db


def test_buyer_quick_adds_vendor_and_can_invite(seeded, client_for):
    p = Project.objects.get(code="SKY")
    buyer, eng = client_for("buyer"), client_for("eng.sky")
    url = f"/api/v1/projects/{p.pk}/rfq-vendors"
    r = buyer.post(url, {"name": "Narmada Hardware Mart", "phone": "9876543210", "email": "sales@narmadahw.in", "city": "Indore"}, format="json")
    assert r.status_code == 201, r.data
    v = Vendor.objects.get(pk=r.data["id"])
    assert v.status == Vendor.Status.ACTIVE and v.document_no and v.contacts.get().email == "sales@narmadahw.in"
    assert AuditEvent.objects.filter(object_id=str(v.pk), action="vendor.quick_add").exists()
    assert Notification.objects.filter(source_key__startswith=f"vendorquick:{v.pk}:").exists()
    src = buyer.get(f"/api/v1/projects/{p.pk}/rfq-sources").data
    assert any(x["id"] == str(v.pk) for x in src["vendors"])
    again = buyer.post(url, {"name": "Narmada Hardware Mart Pvt Ltd"}, format="json")  # same name → same vendor
    assert again.status_code == 201 and again.data["id"] == str(v.pk)
    assert buyer.post(url, {"name": ""}, format="json").status_code in (400, 422)
    assert eng.post(url, {"name": "X Traders"}, format="json").status_code == 404
