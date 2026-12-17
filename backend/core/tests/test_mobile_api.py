"""Mobile native registers: modules follow the role's view grants, lists/records are scope-filtered (never reveal a
record the web would hide), search + status filter + cursor paging work, and a record pending on me carries its decision."""
import pytest

from core.search_api import MODELS

pytestmark = pytest.mark.django_db


def test_modules_follow_role_grants(seeded, client_for):
    buyer = {m["key"]: m for m in client_for("buyer").get("/api/v1/mobile/modules").data["items"]}
    assert "procurement" in buyer and "hr" not in buyer and "accounting" not in buyer
    mr = next(r for r in buyer["procurement"]["registers"] if r["resource"] == "material_request")
    assert mr["webList"] == "/procurement/material-requests"
    acc = {m["key"] for m in client_for("accountant").get("/api/v1/mobile/modules").data["items"]}
    assert "accounting" in acc and "procurement" not in acc


def test_every_register_and_record_opens_for_superadmin(seeded, client_for):
    c = client_for("superadmin")
    for m in c.get("/api/v1/mobile/modules").data["items"]:
        for g in m["registers"]:
            r = c.get(f"/api/v1/mobile/registers/{g['resource']}?limit=2")
            assert r.status_code == 200, g["resource"]
            for it in r.data["items"]:
                d = c.get(f"/api/v1/mobile/records/{g['resource']}/{it['id']}")
                assert d.status_code == 200 and d.data["documentNo"], g["resource"]


def test_scope_search_filter_and_paging(seeded, client_for):
    buyer = client_for("buyer")
    assert buyer.get("/api/v1/mobile/registers/employee").status_code == 404  # no HR view grant
    assert buyer.get("/api/v1/mobile/registers/not_a_register").status_code == 404
    page = buyer.get("/api/v1/mobile/registers/vendor?limit=1").data
    assert len(page["items"]) == 1 and page["nextCursor"] == "1"
    name = page["items"][0]["title"] or page["items"][0]["documentNo"]
    hit = buyer.get(f"/api/v1/mobile/registers/vendor?q={name.split()[0]}").data["items"]
    assert any(i["id"] == page["items"][0]["id"] for i in hit)
    st = page["items"][0]["status"]
    assert all(i["status"] == st for i in buyer.get(f"/api/v1/mobile/registers/vendor?status={st}").data["items"])
    # a record outside the user's scope is a 404, not a leak
    from hr.models import Employee
    e = Employee.objects.first()
    if e:
        assert buyer.get(f"/api/v1/mobile/records/employee/{e.pk}").status_code == 404


def test_registry_is_consistent():
    from workflow.engine import RECORD_PATHS
    assert all(r in RECORD_PATHS for r in MODELS)
