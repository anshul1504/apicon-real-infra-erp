"""PR-02 Indent acceptance: two requests merged into one indent retain individual fulfilment balances."""
from decimal import Decimal

import pytest

from core.models import Project
from procurement.models import MaterialRequestLine
from procurement.tests.test_material_request import _create, _t

pytestmark = pytest.mark.django_db


def _approved_mr(client_for, qty, key, project="SKY"):
    eng, pm = client_for("eng.sky" if project == "SKY" else "eng.met"), client_for("pm.sky" if project == "SKY" else "pm.met")
    r = _create(eng, project, key=key, qty=qty)
    s = _t(eng, r.data["id"], "submit", r.data["version"])
    a = _t(pm, r.data["id"], "approve", s.data["version"])
    assert a.data["status"] == "approved"
    return a.data


def _indent(c, allocs, project="SKY", key=None):
    p = Project.objects.get(code=project)
    body = {"requiredBy": "2026-12-28", "budgetCode": "SKY-FDN", "allocations": allocs}
    kw = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
    return c.post(f"/api/v1/projects/{p.pk}/indents", body, format="json", **kw)


def _it(c, iid, action, note=""):
    v = c.get(f"/api/v1/indents/{iid}").data["version"]
    return c.post(f"/api/v1/indents/{iid}/transitions", {"action": action, "expectedVersion": v, "note": note}, format="json")


def test_two_requests_merge_and_keep_individual_balances(seeded, client_for):
    m1, m2 = _approved_mr(client_for, "100.000", "a"), _approved_mr(client_for, "60.000", "b")
    l1, l2 = m1["lines"][0]["id"], m2["lines"][0]["id"]
    buyer = client_for("buyer")
    p = Project.objects.get(code="SKY")
    queue = buyer.get(f"/api/v1/projects/{p.pk}/indent-demand").data["items"]
    assert {q["mrLineId"] for q in queue} == {l1, l2}
    r = _indent(buyer, [{"mrLineId": l1, "qty": "70"}, {"mrLineId": l2, "qty": "60"}])
    assert r.status_code == 201
    assert len(r.data["lines"]) == 1 and Decimal(r.data["lines"][0]["qty"]) == 130  # same item → one consolidated line
    allocs = {a["documentNo"]: a for a in r.data["lines"][0]["allocations"]}
    assert Decimal(allocs[m1["documentNo"]]["qty"]) == 70 and Decimal(allocs[m1["documentNo"]]["requestOpen"]) == 30
    assert Decimal(allocs[m2["documentNo"]]["qty"]) == 60 and Decimal(allocs[m2["documentNo"]]["requestOpen"]) == 0
    # already-sourced quantity is excluded from the queue and from a second indent
    queue = buyer.get(f"/api/v1/projects/{p.pk}/indent-demand").data["items"]
    assert [(q["mrLineId"], Decimal(q["open"])) for q in queue] == [(l1, Decimal(30))]
    over = _indent(buyer, [{"mrLineId": l1, "qty": "31"}])
    assert over.status_code == 422 and "allocations[0]" in over.data["fieldErrors"]
    # approve → allocations locked
    iid = r.data["id"]
    assert _it(buyer, iid, "submit").data["status"] == "in_review"
    assert "approve" not in buyer.get(f"/api/v1/indents/{iid}").data["permittedTransitions"]  # maker cannot approve
    ap = client_for("proc.approver")
    assert _it(ap, iid, "approve").data["status"] == "approved"
    v = buyer.get(f"/api/v1/indents/{iid}").data["version"]
    locked = buyer.patch(f"/api/v1/indents/{iid}", {"expectedVersion": v, "allocations": []}, format="json")
    assert locked.status_code == 409 and locked.data["code"] == "NOT_EDITABLE"


def test_cancel_and_reject_release_demand(seeded, client_for):
    m = _approved_mr(client_for, "40.000", "c")
    ln = m["lines"][0]["id"]
    buyer, ap = client_for("buyer"), client_for("proc.approver")
    i1 = _indent(buyer, [{"mrLineId": ln, "qty": "40"}]).data["id"]
    assert MaterialRequestLine.objects.get(pk=ln).indented_qty == 40
    assert _it(buyer, i1, "cancel").data["status"] == "cancelled"  # draft cancel needs no note
    assert MaterialRequestLine.objects.get(pk=ln).indented_qty == 0
    i2 = _indent(buyer, [{"mrLineId": ln, "qty": "25"}]).data["id"]
    _it(buyer, i2, "submit")
    assert _it(ap, i2, "reject").status_code == 422  # note required
    assert _it(ap, i2, "reject", "Budget exhausted for this quarter").data["status"] == "rejected"
    assert MaterialRequestLine.objects.get(pk=ln).open_to_indent == 40


def test_only_approved_same_project_lines(seeded, client_for):
    eng = client_for("eng.sky")
    draft = _create(eng, "SKY", key="d").data
    other = _approved_mr(client_for, "10.000", "m", project="MET")
    buyer = client_for("buyer")
    r = _indent(buyer, [{"mrLineId": draft["lines"][0]["id"], "qty": "1"}, {"mrLineId": other["lines"][0]["id"], "qty": "1"}])
    assert r.status_code == 422 and {"allocations[0]", "allocations[1]"} <= set(r.data["fieldErrors"])


def test_scope_idempotency_and_stale_version(seeded, client_for):
    m = _approved_mr(client_for, "15.000", "e")
    ln = m["lines"][0]["id"]
    buyer = client_for("buyer")
    a = _indent(buyer, [{"mrLineId": ln, "qty": "5"}], key="ind-1")
    b = _indent(buyer, [{"mrLineId": ln, "qty": "5"}], key="ind-1")
    assert a.status_code == b.status_code == 201 and a.data["id"] == b.data["id"]
    assert MaterialRequestLine.objects.get(pk=ln).indented_qty == 5  # replay did not double-allocate
    stale = buyer.patch(f"/api/v1/indents/{a.data['id']}", {"expectedVersion": 99, "notes": "x"}, format="json")
    assert stale.status_code == 409 and stale.data["code"] == "STALE_VERSION"
    eng = client_for("eng.sky")  # no indent grant
    assert eng.get(f"/api/v1/indents/{a.data['id']}").status_code == 404
    assert _indent(eng, [{"mrLineId": ln, "qty": "1"}]).status_code == 404


def test_different_sizes_of_one_item_stay_separate_and_reach_rfq(seeded, client_for):
    m1, m2 = _approved_mr(client_for, "10.000", "spec-a"), _approved_mr(client_for, "20.000", "spec-b")
    l1, l2 = m1["lines"][0]["id"], m2["lines"][0]["id"]
    MaterialRequestLine.objects.filter(pk=l1).update(spec="Size (A × B × Thick mm) 50 × 50 × 6", grade="E250 (IS 2062)")
    MaterialRequestLine.objects.filter(pk=l2).update(spec="Size (A × B × Thick mm) 65 × 65 × 8")
    buyer = client_for("buyer")
    p = Project.objects.get(code="SKY")
    demand = {q["mrLineId"]: q for q in buyer.get(f"/api/v1/projects/{p.pk}/indent-demand").data["items"]}
    assert demand[l1]["spec"] == "Grade E250 (IS 2062) · Size (A × B × Thick mm) 50 × 50 × 6"
    r = _indent(buyer, [{"mrLineId": l1, "qty": "10"}, {"mrLineId": l2, "qty": "20"}], key="spec-indent")
    assert r.status_code == 201, r.data
    assert sorted(ln["spec"] for ln in r.data["lines"]) == ["Grade E250 (IS 2062) · Size (A × B × Thick mm) 50 × 50 × 6", "Size (A × B × Thick mm) 65 × 65 × 8"]


def test_indent_list_shows_how_far_quotation_has_gone(seeded, client_for):
    m = _approved_mr(client_for, "40.000", "src")
    buyer = client_for("buyer")
    iid = _indent(buyer, [{"mrLineId": m["lines"][0]["id"], "qty": "40"}]).data["id"]
    _it(buyer, iid, "submit")
    _it(client_for("proc.approver"), iid, "approve")
    row = next(r for r in buyer.get("/api/v1/indents").data["items"] if r["id"] == iid)
    assert row["sourcing"] == {"lines": 1, "toSource": 1, "sourced": 0}  # approved, RFQ still to make
