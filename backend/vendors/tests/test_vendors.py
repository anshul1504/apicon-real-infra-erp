"""VN-01 acceptance: onboard → review → active; duplicates; blocked vendors not award-eligible; checked bank changes."""
import pytest

from core.models import LegalEntity
from vendors.models import Vendor

pytestmark = pytest.mark.django_db


def _payload(**kw):
    e1 = LegalEntity.objects.get(code="APC")
    body = {"entityId": str(e1.pk), "legalName": "Narmada Formwork Systems", "vendorType": "supplier",
            "pan": "AAHFN1111A", "gstin": "27AAHFN1111A1Z2", "city": "Pune", "pincode": "411001",
            "bankAccountName": "Narmada Formwork", "bankAccountNo": "123456789012", "bankIfsc": "SBIN0001234",
            "contacts": [{"name": "Kunal Shah", "phone": "9876543210", "email": "kunal@example.com", "isPrimary": True}]}
    body.update(kw)
    return body


def _t(c, vid, action, note=""):
    v = c.get(f"/api/v1/vendors/{vid}").data["version"]
    return c.post(f"/api/v1/vendors/{vid}/transitions", {"action": action, "expectedVersion": v, "note": note}, format="json")


def test_onboarding_review_and_activation(seeded, client_for):
    va, ap = client_for("vendor.admin"), client_for("proc.approver")
    r = va.post("/api/v1/vendors", _payload(), format="json")
    assert r.status_code == 201 and r.data["status"] == "draft" and not r.data["awardEligible"]
    vid = r.data["id"]
    assert ap.post(f"/api/v1/vendors/{vid}/transitions", {"action": "submit", "expectedVersion": r.data["version"]},
                   format="json").status_code == 403  # checker cannot submit
    s = _t(va, vid, "submit")
    assert s.status_code == 200 and s.data["status"] == "in_review" and s.data["documentNo"].startswith("VND/APC/")
    assert "approve" not in s.data["permittedTransitions"]  # maker cannot approve
    assert _t(ap, vid, "return").status_code == 422  # return needs a note
    assert _t(ap, vid, "return", "Upload cancelled cheque").data["status"] == "returned"
    assert _t(va, vid, "submit").data["status"] == "in_review"
    a = _t(ap, vid, "approve")
    assert a.data["status"] == "active" and a.data["awardEligible"]


def test_duplicate_pan_or_gstin_rejected(seeded, client_for):
    va = client_for("vendor.admin")
    assert va.post("/api/v1/vendors", _payload(), format="json").status_code == 201
    dup = va.post("/api/v1/vendors", _payload(legalName="Narmada Formwork (Pune)", gstin=""), format="json")
    assert dup.status_code == 409 and dup.data["code"] == "DUPLICATE_VENDOR"
    d = va.get("/api/v1/vendors/dedupe", {"name": "Narmada Formwork Systems Pvt Ltd"}).data
    assert d["similar"] and d["similar"][0]["legalName"] == "Narmada Formwork Systems"


def test_identity_validation(seeded, client_for):
    va = client_for("vendor.admin")
    bad = va.post("/api/v1/vendors", _payload(pan="ABC", gstin="27AAHFN2222A1Z2", bankIfsc="SBI123"), format="json")
    assert bad.status_code == 422 and {"pan", "bankIfsc"} <= set(bad.data["fieldErrors"])
    mismatch = va.post("/api/v1/vendors", _payload(gstin="27AAHFN2222A1Z2"), format="json")
    assert mismatch.status_code == 422 and "gstin" in mismatch.data["fieldErrors"]  # GSTIN must embed the PAN
    no_id = va.post("/api/v1/vendors", _payload(pan="", gstin="", contacts=[]), format="json")
    assert no_id.status_code == 201
    assert _t(va, no_id.data["id"], "submit").status_code == 422  # PAN/GSTIN + contact required before review


def test_blocked_vendor_not_award_eligible_but_readable(seeded, client_for):
    buyer = client_for("buyer")
    blocked = Vendor.objects.get(legal_name="Deccan Bearings & Joints")
    r = buyer.get(f"/api/v1/vendors/{blocked.pk}")
    assert r.status_code == 200 and r.data["status"] == "blocked" and not r.data["awardEligible"]
    assert r.data["blockReason"]
    ap = client_for("proc.approver")
    assert _t(ap, blocked.pk, "unblock").status_code == 422  # reason required
    assert _t(ap, blocked.pk, "unblock", "Corrective plan accepted").data["awardEligible"]


def test_bank_change_needs_independent_checker(seeded, client_for):
    va, ap = client_for("vendor.admin"), client_for("proc.approver")
    v = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    old = v.bank_account_no
    r = va.patch(f"/api/v1/vendors/{v.pk}", {"expectedVersion": v.version, "bankAccountNo": "999988887777",
                                             "bankIfsc": "ICIC0004321"}, format="json")
    assert r.status_code == 200 and r.data["bank"]["accountNo"] == old and r.data["pendingBank"]["ifsc"] == "ICIC0004321"
    assert "approve_bank" not in r.data["permittedTransitions"]  # requester cannot approve own change
    assert _t(va, v.pk, "approve_bank").status_code == 403
    done = _t(ap, v.pk, "approve_bank")
    assert done.status_code == 200 and done.data["pendingBank"] is None
    v.refresh_from_db()
    assert v.bank_account_no == "999988887777"
    # identity locked after approval
    lock = va.patch(f"/api/v1/vendors/{v.pk}", {"expectedVersion": v.version, "legalName": "Other"}, format="json")
    assert lock.status_code == 422 and lock.data["code"] == "IDENTITY_LOCKED"


def test_bank_masking_and_scope(seeded, client_for):
    v = Vendor.objects.get(legal_name="Shree Ganesh Steel Traders")
    assert client_for("buyer").get(f"/api/v1/vendors/{v.pk}").data["bank"]["accountNo"].startswith("XXXX")
    assert client_for("vendor.admin").get(f"/api/v1/vendors/{v.pk}").data["bank"]["accountNo"] == v.bank_account_no
    # site engineer has no vendor grant: list empty, record concealed
    eng = client_for("eng.sky")
    assert eng.get("/api/v1/vendors").data["items"] == []
    assert eng.get(f"/api/v1/vendors/{v.pk}").status_code == 404


def test_stale_version_and_idempotent_create(seeded, client_for):
    va = client_for("vendor.admin")
    r1 = va.post("/api/v1/vendors", _payload(), format="json", HTTP_IDEMPOTENCY_KEY="v-1")
    r2 = va.post("/api/v1/vendors", _payload(), format="json", HTTP_IDEMPOTENCY_KEY="v-1")
    assert r1.status_code == r2.status_code == 201 and r1.data["id"] == r2.data["id"]
    stale = va.patch(f"/api/v1/vendors/{r1.data['id']}", {"expectedVersion": 99, "city": "Mumbai"}, format="json")
    assert stale.status_code == 409 and stale.data["code"] == "STALE_VERSION"


def test_list_rows_carry_version_and_category_ids_for_bulk(seeded, client_for):
    """Bulk actions on the vendor list (add category, submit, block) send each row's version and keep its categories."""
    from masters.models import ItemCategory
    va = client_for("vendor.admin")
    cat = ItemCategory.objects.first()
    r = va.post("/api/v1/vendors", _payload(categoryIds=[str(cat.pk)]), format="json")
    assert r.status_code == 201, r.data
    row = next(x for x in va.get("/api/v1/vendors?limit=200").data["items"] if x["id"] == r.data["id"])
    assert row["version"] == r.data["version"] and row["categoryIds"] == [str(cat.pk)] and row["pan"] == "AAHFN1111A"
    p = va.patch(f"/api/v1/vendors/{row['id']}", {"categoryIds": row["categoryIds"], "expectedVersion": row["version"]}, format="json")
    assert p.status_code == 200, p.data
