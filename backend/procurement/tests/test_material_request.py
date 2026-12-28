"""PR-01 + Phase A exit criteria (QA-02, API-03, WF-02, ORG-04)."""
import pytest

from core.models import AuditEvent, Project
from masters.models import Item, Uom
from projects.models import WbsNode
from procurement.models import MaterialRequest

pytestmark = pytest.mark.django_db


def _payload(project_code="SKY", qty="20.000"):
    p = Project.objects.get(code=project_code)
    item = Item.objects.get(code="CEM-OPC53")
    return p, {"siteId": str(p.sites.first().pk), "needBy": "2026-12-20", "purpose": "Slab casting",
               "lines": [{"itemId": str(item.pk), "uomId": str(item.base_uom_id),
                          "wbsId": str(WbsNode.objects.get(project=p, code="1.2").pk), "qty": qty}]}


def _create(c, project_code="SKY", key="k1", **kw):
    p, body = _payload(project_code, **kw)
    return c.post(f"/api/v1/projects/{p.pk}/material-requests", body, format="json", HTTP_IDEMPOTENCY_KEY=key)


def _t(c, mr_id, action, version, note=""):
    return c.post(f"/api/v1/material-requests/{mr_id}/transitions",
                  {"action": action, "expectedVersion": version, "note": note}, format="json")


def test_qa02_full_approval_journey(client_for):
    eng, pm, other_pm = client_for("eng.sky"), client_for("pm.sky"), client_for("pm.met")
    r = _create(eng)
    assert r.status_code == 201, r.data
    mr = r.data
    assert mr["status"] == "draft" and mr["version"] == 1 and "submit" in mr["permittedTransitions"]

    r = _t(eng, mr["id"], "submit", 1)
    assert r.status_code == 200 and r.data["status"] == "in_review" and r.data["documentNo"].startswith("MR/APC/")

    # enters PM queue; PM of another project cannot retrieve it
    assert any(i["recordId"] == mr["id"] for i in pm.get("/api/v1/me/approvals").data["items"])
    assert other_pm.get(f"/api/v1/material-requests/{mr['id']}").status_code == 404
    assert other_pm.get("/api/v1/me/approvals").data["items"] == []

    # return needs a note
    assert _t(pm, mr["id"], "return", 2).status_code == 422
    r = _t(pm, mr["id"], "return", 2, "Quantity too high")
    assert r.data["status"] == "returned"

    # engineer edits returned revision and resubmits
    p, body = _payload(qty="15.000")
    r = eng.patch(f"/api/v1/material-requests/{mr['id']}", {"expectedVersion": 3, "lines": body["lines"]}, format="json")
    assert r.status_code == 200 and r.data["lines"][0]["qty"] == "15.000"
    r = _t(eng, mr["id"], "submit", 4)
    assert r.data["status"] == "in_review"

    r = _t(pm, mr["id"], "approve", 5)
    assert r.data["status"] == "approved"
    line = r.data["lines"][0]
    assert line["approvedQty"] == "15.000" and line["toProcure"] == "15.000"
    hist = eng.get(f"/api/v1/material-requests/{mr['id']}/history").data
    assert [i["status"] for i in hist["approvals"]] == ["returned", "approved"]
    assert AuditEvent.objects.filter(object_id=mr["id"], action="workflow.approve").exists()


def test_idempotent_create(client_for):
    eng = client_for("eng.sky")
    a, b = _create(eng, key="same"), _create(eng, key="same")
    assert a.status_code == b.status_code == 201 and a.data["id"] == b.data["id"]
    assert MaterialRequest.objects.count() == 1
    c = _create(eng, key="same", qty="99.000")
    assert c.status_code == 409 and c.data["code"] == "IDEMPOTENCY_CONFLICT"


def test_stale_version_conflict(client_for):
    eng = client_for("eng.sky")
    mr = _create(eng).data
    assert _t(eng, mr["id"], "submit", 1).status_code == 200
    r = _t(eng, mr["id"], "submit", 1)
    assert r.status_code == 409 and r.data["code"] == "STALE_VERSION" and r.data["traceId"]


def test_cross_project_create_is_concealed(client_for):
    eng = client_for("eng.sky")
    assert _create(eng, project_code="MET").status_code == 404


def test_validation_rejects_nonpositive_qty_and_wrong_uom(client_for):
    eng = client_for("eng.sky")
    r = _create(eng, qty="0")
    assert r.status_code == 422
    p, body = _payload()
    body["lines"][0]["uomId"] = str(Uom.objects.get(code="MT").pk)
    r = eng.post(f"/api/v1/projects/{p.pk}/material-requests", body, format="json")
    assert r.status_code == 422 and "lines[0]" in r.data["fieldErrors"]


def test_self_approval_blocked(client_for, seeded):
    from iam.models import RoleAssignment, User
    pm = User.objects.get(username="pm.sky")
    p = Project.objects.get(code="SKY")
    a = RoleAssignment.objects.create(user=pm, role_id="SITE_ENGINEER", org_id=p.org_id, entity_id=p.entity_id)
    a.projects.set([p])
    c = client_for("pm.sky")
    mr = _create(c).data
    _t(c, mr["id"], "submit", 1)
    r = _t(c, mr["id"], "approve", 2)
    assert r.status_code == 403 and r.data["code"] == "SELF_APPROVAL"


def test_unauthenticated_and_qr(client_for):
    from rest_framework.test import APIClient
    anon = APIClient()
    assert anon.get("/api/v1/material-requests").status_code == 401
    assert anon.get("/api/v1/qr/APICON-MAIN").data["valid"] is True
    assert anon.get("/api/v1/qr/nope").data["valid"] is False
    eng = client_for("eng.sky")
    r = eng.get("/api/v1/qr/APICON-MAIN/actions").data
    keys = {a["key"] for a in r["actions"]}
    assert "mr_new" in keys and "approvals" not in keys
    assert [p["code"] for e in r["contexts"] for p in e["projects"]] == ["SKY"]
    assert "approvals" in {a["key"] for a in client_for("pm.sky").get("/api/v1/qr/APICON-MAIN/actions").data["actions"]}


def test_list_scoped(client_for):
    _create(client_for("eng.sky"), key="a")
    _create(client_for("eng.met"), project_code="MET", key="b")
    assert len(client_for("eng.sky").get("/api/v1/material-requests").data["items"]) == 1
    assert len(client_for("mgmt").get("/api/v1/material-requests").data["items"]) == 2


def test_patch_requires_version_and_rejects_foreign_project_site(client_for):
    eng = client_for("eng.sky")
    mr = _create(eng).data
    url = f"/api/v1/material-requests/{mr['id']}"
    missing = eng.patch(url, {"purpose": "No version"}, format="json")
    assert missing.status_code == 422 and "expectedVersion" in missing.data["fieldErrors"]
    other_site = Project.objects.get(code="MET").sites.first()
    wrong_site = eng.patch(url, {"expectedVersion": 1, "siteId": str(other_site.pk)}, format="json")
    assert wrong_site.status_code == 422
    assert eng.get(url).data["site"]["id"] == mr["site"]["id"]


def test_global_uom_conversion_is_accepted_and_foreign_items_rejected(client_for):
    from masters.models import UomConversion
    from core.models import Organisation
    from decimal import Decimal
    eng = client_for("eng.sky")
    project, body = _payload()
    item = Item.objects.get(code="CEM-OPC53")
    alternate = Uom.objects.create(org=project.org, code="PALLET", name="Pallet")
    UomConversion.objects.create(from_uom=alternate, to_uom=item.base_uom, item=None, factor=Decimal("40"))
    body["lines"][0]["uomId"] = str(alternate.pk)
    assert eng.post(f"/api/v1/projects/{project.pk}/material-requests", body, format="json").status_code == 201
    other = Organisation.objects.create(code="ALIEN", name="Other organisation")
    other_item = Item.objects.create(org=other, code="ALIEN-ITEM", name="Foreign", base_uom=item.base_uom)
    body["lines"][0]["itemId"] = str(other_item.pk)
    denied = eng.post(f"/api/v1/projects/{project.pk}/material-requests", body, format="json")
    assert denied.status_code == 422


def test_unit_picked_on_request_with_its_size_becomes_item_conversion(client_for):
    from masters.models import UomConversion
    eng = client_for("eng.sky")
    p, body = _payload()
    mt = Uom.objects.get(code="MT")
    body["lines"][0].update(uomId=str(mt.pk), factor="20", qty="2.000")
    r = eng.post(f"/api/v1/projects/{p.pk}/material-requests", body, format="json", HTTP_IDEMPOTENCY_KEY="u1")
    assert r.status_code == 201, r.data
    item = Item.objects.get(code="CEM-OPC53")
    assert UomConversion.objects.filter(item=item, from_uom=mt, to_uom=item.base_uom, factor=20).exists()
    units = {u["code"]: u["factor"] for u in next(i for i in eng.get("/api/v1/items").data if i["code"] == "CEM-OPC53")["units"]}
    assert units["MT"] == "20" and units[item.base_uom.code] == "1"


def test_wbs_is_optional_and_books_to_general(client_for):
    from procurement.models import MaterialRequestLine
    eng = client_for("eng.sky")
    p = Project.objects.get(code="SKY")
    it = Item.objects.filter(org=p.org, is_active=True).first()
    r = eng.post(f"/api/v1/projects/{p.pk}/material-requests", {"needBy": "2030-01-10", "lines": [{"itemId": str(it.pk), "uomId": str(it.base_uom_id), "qty": "5.000"}]},
                 format="json", HTTP_IDEMPOTENCY_KEY="wbs-optional-1")
    assert r.status_code == 201, r.data
    ln = MaterialRequestLine.objects.get(request_id=r.data["id"])
    assert ln.wbs.code == "GEN" and ln.wbs.project_id == p.pk


def test_line_wise_approval_keeps_unticked_lines_waiting(client_for):
    from procurement.models import MaterialRequestLine
    eng, pm = client_for("eng.sky"), client_for("pm.sky")
    p = Project.objects.get(code="SKY")
    a, b = Item.objects.filter(org=p.org, is_active=True, approval="approved").order_by("code")[:2]
    r = eng.post(f"/api/v1/projects/{p.pk}/material-requests", {"needBy": "2030-01-10", "lines": [
        {"itemId": str(a.pk), "uomId": str(a.base_uom_id), "qty": "10.000"}, {"itemId": str(b.pk), "uomId": str(b.base_uom_id), "qty": "4.000"}]},
        format="json", HTTP_IDEMPOTENCY_KEY="line-wise-1")
    assert r.status_code == 201, r.data
    mr = _t(eng, r.data["id"], "submit", 1).data
    l1, l2 = mr["lines"]
    # approver ticks only line 1, and cuts it to 6
    bad = pm.post(f"/api/v1/material-requests/{mr['id']}/transitions", {"action": "approve", "expectedVersion": mr["version"], "lines": []}, format="json")
    assert bad.status_code == 422  # nothing ticked
    less = pm.post(f"/api/v1/material-requests/{mr['id']}/transitions", {"action": "approve", "expectedVersion": mr["version"],
                                                                         "lines": [{"id": l1["id"], "approvedQty": "6"}]}, format="json")
    assert less.status_code == 422  # less than asked needs a reason
    ok = pm.post(f"/api/v1/material-requests/{mr['id']}/transitions", {"action": "approve", "expectedVersion": mr["version"],
                                                                        "lines": [{"id": l1["id"], "approvedQty": "6", "note": "Only 6 needed this week"}, {"id": l2["id"], "action": "hold", "note": "Next month"}]}, format="json")
    assert ok.status_code == 200, ok.data
    got = {x["id"]: x for x in ok.data["lines"]}
    assert got[l1["id"]]["decision"] == "approved" and float(got[l1["id"]]["approvedQty"]) == 6
    assert got[l2["id"]]["decision"] == "waiting" and float(got[l2["id"]]["approvedQty"]) == 0 and got[l2["id"]]["decisionNote"] == "Next month"
    assert ok.data["status"] == "approved" and ok.data["permissions"]["decideLines"]
    from notify.models import Notification
    n = Notification.objects.filter(user__username="eng.sky", source_key__startswith=f"mr-dec:{mr['id']}").first()
    assert n and "Only 6 needed this week" in n.body and "later" in n.body
    # the waiting line stays in the approver's Approvals
    assert any(x["taskId"] == f"mrl:{mr['id']}" for x in pm.get("/api/v1/me/approvals").data["items"])
    assert eng.post(f"/api/v1/material-requests/{mr['id']}/decide-lines", {"expectedVersion": ok.data["version"], "lines": [{"id": l2["id"], "action": "approve"}]}, format="json").status_code in (403, 404)
    rej = pm.post(f"/api/v1/material-requests/{mr['id']}/decide-lines", {"expectedVersion": ok.data["version"], "lines": [{"id": l2["id"], "action": "reject"}]}, format="json")
    assert rej.status_code == 422  # reason needed
    done = pm.post(f"/api/v1/material-requests/{mr['id']}/decide-lines", {"expectedVersion": ok.data["version"], "lines": [{"id": l2["id"], "action": "approve", "approvedQty": "4"}]}, format="json")
    assert done.status_code == 200, done.data
    assert MaterialRequestLine.objects.get(pk=l2["id"]).approved_qty == 4 and MaterialRequestLine.objects.get(pk=l2["id"]).decision == "approved"
    assert not any(x["taskId"] == f"mrl:{mr['id']}" for x in pm.get("/api/v1/me/approvals").data["items"])


def test_purchase_asks_change_and_approver_decides(client_for):
    from procurement.models import MaterialRequestLine
    eng, pm, buyer = client_for("eng.sky"), client_for("pm.sky"), client_for("buyer")
    p = Project.objects.get(code="SKY")
    a = Item.objects.filter(org=p.org, is_active=True, approval="approved").order_by("code").first()
    r = eng.post(f"/api/v1/projects/{p.pk}/material-requests", {"needBy": "2030-01-10", "lines": [
        {"itemId": str(a.pk), "uomId": str(a.base_uom_id), "qty": "10.000", "spec": "12 m"}]}, format="json", HTTP_IDEMPOTENCY_KEY="chg-1")
    mr = _t(eng, r.data["id"], "submit", 1).data
    l1 = mr["lines"][0]
    # project in-charge edits spec and qty while approving
    ok = pm.post(f"/api/v1/material-requests/{mr['id']}/transitions", {"action": "approve", "expectedVersion": mr["version"],
                                                                        "lines": [{"id": l1["id"], "approvedQty": "8", "spec": "6 m", "note": "8 enough for pier P3"}]}, format="json").data
    assert ok["lines"][0]["approvedSpec"] == "6 m" and float(ok["lines"][0]["approvedQty"]) == 8 and ok["lines"][0]["decidedBy"]
    assert not eng.get(f"/api/v1/material-requests/{mr['id']}").data["permissions"]["proposeChange"]
    b = buyer.get(f"/api/v1/material-requests/{mr['id']}").data
    assert b["permissions"]["proposeChange"], b["permissions"]
    assert buyer.post(f"/api/v1/material-requests/{mr['id']}/propose-change", {"expectedVersion": b["version"], "lineId": l1["id"], "qty": "9", "spec": "5.5 m"}, format="json").status_code == 422  # note needed
    ch = buyer.post(f"/api/v1/material-requests/{mr['id']}/propose-change", {"expectedVersion": b["version"], "lineId": l1["id"], "qty": "9", "spec": "5.5 m", "note": "6 m not in stock at dealer"}, format="json")
    assert ch.status_code == 200, ch.data
    ln = ch.data["lines"][0]
    assert ln["decision"] == "waiting" and float(ln["approvedQty"]) == 0 and ln["proposal"]["spec"] == "5.5 m"
    assert any(x["taskId"] == f"mrl:{mr['id']}" for x in pm.get("/api/v1/me/approvals").data["items"])
    done = pm.post(f"/api/v1/material-requests/{mr['id']}/decide-lines", {"expectedVersion": ch.data["version"], "lines": [{"id": l1["id"], "action": "approve"}]}, format="json")
    assert done.status_code == 200, done.data
    x = MaterialRequestLine.objects.get(pk=l1["id"])
    assert x.approved_qty == 9 and x.approved_spec == "5.5 m" and x.decision == "approved" and x.proposed_qty is None


def test_approved_request_goes_straight_to_quotation(client_for, settings):
    """Client flow: request approved → indent made and approved by itself → buyer sees it as an RFQ source; award goes to management too."""
    from procurement.models import Indent
    from workflow.models import ApprovalStage
    settings.AUTO_INDENT_ON_MR_APPROVAL = True
    eng, pm = client_for("eng.sky"), client_for("pm.sky")
    p = Project.objects.get(code="SKY")
    a = Item.objects.filter(org=p.org, is_active=True, approval="approved").order_by("code").first()
    r = eng.post(f"/api/v1/projects/{p.pk}/material-requests", {"needBy": "2030-01-10", "lines": [
        {"itemId": str(a.pk), "uomId": str(a.base_uom_id), "qty": "7.000"}]}, format="json", HTTP_IDEMPOTENCY_KEY="auto-ind-1")
    mr = _t(eng, r.data["id"], "submit", 1).data
    ok = _t(pm, mr["id"], "approve", mr["version"])
    assert ok.status_code == 200, ok.data
    ind = Indent.objects.filter(project=p, notes__contains=mr["documentNo"]).first()
    assert ind and ind.status == "approved" and ind.document_no and ind.lines.get().qty == 7
    from procurement.indent_api import buyer_label
    assert buyer_label(ind) == "Auto · from approved request"  # not the approver's name in the indent register
    from procurement.indent_api import decided_by, raised_by
    assert decided_by(ind)["action"] == "Approved" and decided_by(ind)["auto"] and raised_by(ind)
    from django.core.management import call_command
    call_command("sync_roles")
    assert {"MANAGEMENT_VIEWER", "SUPER_ADMIN"} <= set(ApprovalStage.objects.filter(template__doc_type="AWD").first().roles)


def test_approver_sees_stock_machines_and_last_purchase(client_for):
    """Insights per line: stock by store, same machines in the plant register (machine lines only), last purchases."""
    from plant.models import Machine
    from iam.models import User
    eng, pm = client_for("eng.sky"), client_for("pm.sky")
    p = Project.objects.get(code="SKY")
    it = Item.objects.filter(org=p.org, is_active=True, approval="approved").order_by("code").first()
    it.name = "TMT Bar Bending Machine"
    it.save(update_fields=["name"])
    u = User.objects.get(username="pm.sky")
    Machine.objects.create(org=p.org, entity=p.entity, project=p, code="BBM-01", name="Bar bending machine 32mm", category="other",
                           make="Kirloskar", availability="available", status="approved", created_by=u, updated_by=u)
    Machine.objects.create(org=p.org, entity=p.entity, project=p, code="DG-01", name="DG set 125 kVA", category="other",
                           created_by=u, updated_by=u, status="approved")
    r = eng.post(f"/api/v1/projects/{p.pk}/material-requests", {"needBy": "2030-01-10", "lines": [
        {"itemId": str(it.pk), "uomId": str(it.base_uom_id), "qty": "1.000"}]}, format="json", HTTP_IDEMPOTENCY_KEY="ins-1")
    assert r.status_code == 201, r.data
    x = pm.get(f"/api/v1/material-requests/{r.data['id']}/insights").data[r.data["lines"][0]["id"]]
    assert x["isMachine"] and [m["code"] for m in x["machines"]] == ["BBM-01"] and x["machines"][0]["make"] == "Kirloskar"
    assert x["stock"] == [] and x["lastPurchases"] == []
