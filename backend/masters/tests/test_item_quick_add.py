"""New item asked from the material request form: it waits for stores approval (not in the catalogue), the request
cannot be approved until then, stores approve with a proper code or reject with a reason."""
import pytest

from core.models import Project
from masters.models import Item, Uom
from projects.models import WbsNode

pytestmark = pytest.mark.django_db


def _ask(c, name, uom):
    return c.post("/api/v1/items/quick", {"name": name, "uomId": str(uom.id)}, format="json")


def test_new_item_waits_for_stores_approval(client_for):
    eng, store = client_for("eng.sky"), client_for("store.sky")
    p = Project.objects.get(code="SKY")
    uom = Uom.objects.filter(org=p.org, is_active=True).first()
    r = _ask(eng, "MS  chequered plate 6mm", uom)
    assert r.status_code == 201, r.data
    assert r.data["code"].startswith("NEW-") and r.data["name"] == "MS chequered plate 6mm" and r.data["approval"] == "pending"
    it = Item.objects.get(pk=r.data["id"])
    assert not it.is_active and it.requested_by.username == "eng.sky"
    assert _ask(eng, "ms chequered PLATE 6mm", uom).data["id"] == r.data["id"]  # same name → same request
    assert _ask(client_for("eng.met"), "MS chequered plate 6mm", uom).status_code in (400, 409, 422)  # someone else: already asked
    # not in the item master list until approved
    assert all(x["id"] != r.data["id"] for x in store.get("/api/v1/item-master").data["items"])
    # the requester can use it on a request; approval of that request waits for the item
    wbs = WbsNode.objects.filter(project=p, parent__isnull=False, is_active=True).first()
    mr = eng.post(f"/api/v1/projects/{p.pk}/material-requests", {"needBy": "2030-01-10", "lines": [
        {"itemId": r.data["id"], "uomId": str(uom.id), "wbsId": str(wbs.pk), "qty": "4.000"}]}, format="json", HTTP_IDEMPOTENCY_KEY="new-item-mr-1")
    assert mr.status_code == 201, mr.data
    reqs = store.get("/api/v1/item-master/requests").data
    assert reqs["canDecide"] and any(x["id"] == r.data["id"] for x in reqs["items"])
    # its own row in Approvals for stores (not for the requester), and the review shows which request needs it and how much
    inbox = store.get("/api/v1/me/approvals").data["items"]
    assert any(x["resource"] == "item_request" and x["recordId"] == r.data["id"] and "id=" + r.data["id"] in x["link"] for x in inbox)
    assert not any(x["resource"] == "item_request" for x in eng.get("/api/v1/me/approvals").data["items"])
    one = store.get(f"/api/v1/item-master/requests?status=pending&id={r.data['id']}").data["items"]
    assert len(one) == 1 and one[0]["lines"] and one[0]["lines"][0]["project"] and one[0]["lines"][0]["qty"]
    assert eng.post(f"/api/v1/item-master/{r.data['id']}/approve", {}, format="json").status_code == 403  # requester cannot approve
    ok = store.post(f"/api/v1/item-master/{r.data['id']}/approve", {"name": "MS Chequered Plate 6 mm", "hsn": "7208"}, format="json")
    assert ok.status_code == 200, ok.data
    it.refresh_from_db()
    assert it.is_active and it.approval == "approved" and not it.code.startswith("NEW-") and it.name == "MS Chequered Plate 6 mm"
    assert store.post(f"/api/v1/item-master/{r.data['id']}/approve", {}, format="json").status_code == 409  # already decided


def test_rejected_item_cannot_be_used(client_for):
    eng, store = client_for("eng.sky"), client_for("store.sky")
    p = Project.objects.get(code="SKY")
    uom = Uom.objects.filter(org=p.org, is_active=True).first()
    r = _ask(eng, "Angle 50 x 50", uom)
    assert store.post(f"/api/v1/item-master/{r.data['id']}/reject", {}, format="json").status_code in (400, 422)  # reason needed
    assert store.post(f"/api/v1/item-master/{r.data['id']}/reject", {"note": "Use ISA 50X50X6"}, format="json").status_code == 200
    wbs = WbsNode.objects.filter(project=p, parent__isnull=False, is_active=True).first()
    mr = eng.post(f"/api/v1/projects/{p.pk}/material-requests", {"needBy": "2030-01-10", "lines": [
        {"itemId": r.data["id"], "uomId": str(uom.id), "wbsId": str(wbs.pk), "qty": "1.000"}]}, format="json", HTTP_IDEMPOTENCY_KEY="new-item-mr-2")
    assert mr.status_code in (400, 422)
