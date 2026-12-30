"""MR edit by whoever the request is with (current approver) and by purchase — items, qty, usage, need-by."""
from decimal import Decimal

import pytest

from procurement.models import IndentLine, MaterialRequest
from procurement.tests.test_material_request import _create, _payload, _t

pytestmark = pytest.mark.django_db


def test_approver_and_purchase_can_edit_submitted_and_approved_request(client_for, settings):
    settings.AUTO_INDENT_ON_MR_APPROVAL = True
    eng, pm, buyer = client_for("eng.sky"), client_for("pm.sky"), client_for("buyer")
    mr = _create(eng).data
    mr = _t(eng, mr["id"], "submit", 1).data
    assert mr["status"] == "in_review"

    # requester can no longer change it; the approver it is with can, everything incl. consumable / non-consumable
    assert eng.get(f"/api/v1/material-requests/{mr['id']}").data["permissions"]["edit"] is False
    assert pm.get(f"/api/v1/material-requests/{mr['id']}").data["permissions"]["edit"] is True
    _, body = _payload(qty="12.000")
    body["lines"][0]["usage"] = "non_consumable"
    blocked = eng.patch(f"/api/v1/material-requests/{mr['id']}", {"expectedVersion": mr["version"], "lines": body["lines"]}, format="json")
    assert blocked.status_code in (403, 409)
    r = pm.patch(f"/api/v1/material-requests/{mr['id']}", {"expectedVersion": mr["version"], "lines": body["lines"], "notes": "Fixed by PM"}, format="json")
    assert r.status_code == 200, r.data
    assert r.data["status"] == "in_review" and r.data["lines"][0]["qty"] == "12.000" and r.data["lines"][0]["usage"] == "non_consumable"

    # purchase can edit while in review too
    assert buyer.get(f"/api/v1/material-requests/{mr['id']}").data["permissions"]["edit"] is True

    mr = _t(pm, mr["id"], "approve", r.data["version"]).data
    assert mr["status"] == "approved"
    obj = MaterialRequest.objects.get(pk=mr["id"])
    assert sum(il.qty for il in IndentLine.objects.filter(allocations__mr_line__request=obj)) == Decimal("12")

    # approved: approver no longer, purchase yes — indent rebuilt from the edited lines
    assert pm.get(f"/api/v1/material-requests/{mr['id']}").data["permissions"]["edit"] is False
    _, body = _payload(qty="18.000")
    r = buyer.patch(f"/api/v1/material-requests/{mr['id']}", {"expectedVersion": mr["version"], "lines": body["lines"]}, format="json")
    assert r.status_code == 200, r.data
    ln = r.data["lines"][0]
    assert r.data["status"] == "approved" and ln["qty"] == "18.000" and ln["approvedQty"] == "18.000"
    assert sum(il.qty for il in IndentLine.objects.filter(allocations__mr_line__request=obj)) == Decimal("18")

    # once RFQ/PO has taken indent qty, the approved request is locked
    IndentLine.objects.filter(allocations__mr_line__request=obj).update(sourced_qty=Decimal("1"))
    r = buyer.patch(f"/api/v1/material-requests/{mr['id']}", {"expectedVersion": r.data["version"], "lines": body["lines"]}, format="json")
    assert r.status_code == 409
