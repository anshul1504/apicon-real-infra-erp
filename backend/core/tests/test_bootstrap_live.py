"""Live bootstrap: an empty database gets roles, approval templates, QR routes and one super admin — and no demo data."""
import pytest
from django.core.management import call_command

from core.models import LegalEntity, Organisation, Project
from iam.models import RoleAssignment, RoleGrant, User
from workflow.models import ApprovalTemplate

pytestmark = pytest.mark.django_db


def test_bootstrap_live_is_clean_and_idempotent(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "Str0ng-Live-Pass!")
    args = dict(admin_email="it@apicon.in", entity_code="APC", entity_name="Apicon Real Infra Pvt. Ltd.")
    call_command("bootstrap_live", **args, verbosity=0)
    call_command("bootstrap_live", **args, verbosity=0)  # re-run after an upgrade
    assert Organisation.objects.count() == 1 and LegalEntity.objects.count() == 1
    assert not Project.objects.exists()
    assert User.objects.count() == 1 and not User.objects.filter(email__endswith=".demo").exists()
    u = User.objects.get()
    assert u.check_password("Str0ng-Live-Pass!") and u.is_superuser
    assert RoleAssignment.objects.filter(user=u, role_id="SUPER_ADMIN").count() == 1
    assert RoleGrant.objects.filter(role_id="SUPER_ADMIN").count() > 100
    assert ApprovalTemplate.objects.filter(doc_type__in=["MR", "PO", "GRN", "CB"]).count() == 4


def test_bootstrap_live_refuses_weak_or_demo_input(monkeypatch):
    from django.core.management.base import CommandError
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "short")
    with pytest.raises(CommandError):
        call_command("bootstrap_live", admin_email="it@apicon.in", entity_code="APC", entity_name="X")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "Str0ng-Live-Pass!")
    with pytest.raises(CommandError):
        call_command("bootstrap_live", admin_email="x@apicon.demo", entity_code="APC", entity_name="X")


def test_sync_roles_installs_structure_design_engineer(db):
    """New role templates reach a live database through sync_roles on deploy (no users or data touched)."""
    from django.core.management import call_command
    from iam.models import Role, RoleGrant
    call_command("sync_roles")
    r = Role.objects.get(code="STRUCTURAL_DESIGN_ENGINEER")
    acts = set(RoleGrant.objects.filter(role=r, resource="drawing").values_list("action", flat=True))
    assert r.name == "Structure design engineer" and {"create_draft", "submit"} <= acts and "approve" not in acts and "issue" not in acts
    po = set(RoleGrant.objects.filter(role=r, resource="purchase_order").values_list("action", flat=True))
    assert po == {"list", "view"}  # site paperwork reads purchase bills; buying stays with procurement
    ra = set(RoleGrant.objects.filter(role=r, resource="ra_bill").values_list("action", flat=True))
    assert "create_draft" in ra and "submit" not in ra and "dispatch" not in ra
    assert {"create_draft", "submit"} <= set(RoleGrant.objects.filter(role=r, resource="bridge_quality_plan").values_list("action", flat=True))
    a = set(RoleGrant.objects.filter(role_id="ASSISTANT_STRUCTURAL_DESIGNER", resource="drawing").values_list("action", flat=True))
    assert "create_draft" in a and "submit" not in a
    call_command("sync_roles")  # idempotent
    assert Role.objects.filter(code="STRUCTURAL_DESIGN_ENGINEER").count() == 1
