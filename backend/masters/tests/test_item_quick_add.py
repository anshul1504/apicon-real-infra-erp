"""Missing item added from the material request form: site engineer may add it, server gives the code, same name is reused."""
import pytest

from masters.models import Item, Uom

pytestmark = pytest.mark.django_db


def test_site_engineer_adds_missing_item_while_requesting(client_for):
    eng = client_for("eng.sky")
    uom = Uom.objects.filter(org__projects__code="SKY").first() or Uom.objects.first()
    r = eng.post("/api/v1/items/quick", {"name": "MS  chequered plate 6mm", "uomId": str(uom.id)}, format="json")
    assert r.status_code == 201, r.data
    assert r.data["code"].startswith("NEW-") and r.data["name"] == "MS chequered plate 6mm" and not r.data["existing"]
    again = eng.post("/api/v1/items/quick", {"name": "ms chequered PLATE 6mm", "uomId": str(uom.id)}, format="json")
    assert again.status_code == 200 and again.data["existing"] and again.data["id"] == r.data["id"]
    assert Item.objects.filter(name__iexact="ms chequered plate 6mm").count() == 1
    bad = eng.post("/api/v1/items/quick", {"name": "", "uomId": ""}, format="json")
    assert bad.status_code in (400, 422)
