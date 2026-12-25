from datetime import timedelta
from django.utils import timezone
from rest_framework.test import APIClient
import pytest

from core.models import AuditEvent, LegalEntity, Organisation, OutboxEvent, Project
from iam.authz import Authz
from iam.models import Delegation, RoleAssignment, User
from iam import risk

pytestmark = pytest.mark.django_db
BASE = "/api/v1/settings"


def test_admin_directory_and_roles_are_scoped(client_for):
    assert client_for("eng.sky").get(f"{BASE}/users").status_code == 403
    assert client_for("pm.sky").post(f"{BASE}/users", {}, format="json").status_code == 403
    roles = client_for("admin").get(f"{BASE}/roles")
    assert roles.status_code == 200 and len(roles.data["items"]) == 45  # + SECURITY_OFFICER, SECURITY_GUARD, RECEPTIONIST (SEC)
    assert any(r["grants"] for r in roles.data["items"])
    assert client_for("admin").post(f"{BASE}/roles", {}, format="json").status_code == 403
    org = Organisation.objects.create(code="OTHER", name="Other")
    foreign = User.objects.create_user(username="foreign", email="other@example.com", org=org)
    users = client_for("superadmin").get(f"{BASE}/users").data["items"]
    assert str(foreign.pk) not in {u["id"] for u in users}
    assert "password" not in users[0] and "is_superuser" not in users[0]


def test_company_project_site_create_version_audit_and_idempotency(client_for):
    c = client_for("superadmin")
    payload = {"code": "NEWCO", "name": "New Company", "base_currency": "INR"}
    a = c.post(f"{BASE}/entities", payload, format="json", HTTP_IDEMPOTENCY_KEY="company1")
    b = c.post(f"{BASE}/entities", payload, format="json", HTTP_IDEMPOTENCY_KEY="company1")
    assert a.status_code == b.status_code == 201 and a.data["id"] == b.data["id"]
    entity = a.data
    p = c.post(f"{BASE}/projects", {"entity": entity["id"], "code": "P1", "name": "Bridge One", "status": "active"}, format="json")
    assert p.status_code == 409 and p.data["code"] == "USE_PROJECT_LIFECYCLE"
    p = c.post(f"{BASE}/projects", {"entity": entity["id"], "code": "P1", "name": "Bridge One"}, format="json")
    assert p.status_code == 201, p.data
    site = c.post(f"{BASE}/sites", {"project": p.data["id"], "code": "S1", "name": "North site"}, format="json")
    assert site.status_code == 201, site.data
    edited = c.patch(f"{BASE}/entities/{entity['id']}", {"name": "Updated Company", "expectedVersion": 1}, format="json")
    assert edited.status_code == 200 and edited.data["version"] == 2
    stale = c.patch(f"{BASE}/entities/{entity['id']}", {"name": "Old", "expectedVersion": 1}, format="json")
    assert stale.status_code == 409 and stale.data["code"] == "STALE_VERSION"
    assert AuditEvent.objects.filter(object_id=entity["id"], action="settings.update").exists()
    assert OutboxEvent.objects.filter(source_event_id=f"settings:core.legalentity:{entity['id']}:2").exists()
    assert c.patch(f"{BASE}/projects/{p.data['id']}", {"end_date": "2026-01-01", "start_date": "2026-12-01", "expectedVersion": 1}, format="json").status_code == 422
    assert client_for("admin").patch(f"{BASE}/entities/{entity['id']}", {"name": "Intruder", "expectedVersion": 2}, format="json").status_code == 404


def _user(c, suffix="one"):
    r = c.post(f"{BASE}/users", {"username": f"new.{suffix}", "first_name": "New", "email": f"new.{suffix}@example.test"}, format="json")
    assert r.status_code == 201, r.data
    return r.data


def _assignment(c, user, role="SITE_ENGINEER", **extra):
    p = Project.objects.get(code="SKY")
    return c.post(f"{BASE}/assignments", {"user": user["id"], "role": role, "entity": str(p.entity_id), "projects": [str(p.pk)], **extra}, format="json")


def test_user_cannot_elevate_flags_and_self_deactivate(client_for):
    c = client_for("superadmin")
    assert c.post(f"{BASE}/users", {"username": "hack", "first_name": "Hack", "email": "hack@example.test", "is_superuser": True}, format="json").status_code == 422
    u = _user(c)
    assert not User.objects.get(pk=u["id"]).has_usable_password()
    own = User.objects.get(username="superadmin")
    assert c.patch(f"{BASE}/users/{own.pk}", {"expectedVersion": own.version, "is_active": False}, format="json").status_code == 422
    assert client_for("admin").patch(f"{BASE}/users/{own.pk}", {"expectedVersion": own.version, "first_name": "Hack"}, format="json").status_code == 403


def test_assignment_scope_duplicate_revoke_and_privileged_mfa(client_for):
    c = client_for("superadmin")
    user = _user(c)
    p2 = Project.objects.get(code="GRN")
    bad = _assignment(c, user, projects=[str(p2.pk)])
    assert bad.status_code == 422
    a = _assignment(c, user)
    assert a.status_code == 201, a.data
    assert _assignment(c, user).status_code == 409
    assert "SITE_ENGINEER" in Authz(User.objects.get(pk=user["id"])).roles()
    assert c.post(f"{BASE}/assignments/{a.data['id']}/revoke", {"expectedVersion": 1}, format="json").status_code == 422
    r = c.post(f"{BASE}/assignments/{a.data['id']}/revoke", {"expectedVersion": 1, "reason": "Moved off project"}, format="json")
    assert r.status_code == 200 and r.data["is_revoked"]
    assert "SITE_ENGINEER" not in Authz(User.objects.get(pk=user["id"])).roles()
    assert client_for("admin").post(f"{BASE}/assignments", {"user": user["id"], "role": "SUPER_ADMIN", "entity": str(Project.objects.get(code="SKY").entity_id), "all_projects": True}, format="json").status_code == 403
    privileged = _assignment(c, user, "ACCOUNTANT")
    assert privileged.status_code == 201
    u = User.objects.get(pk=user["id"])
    assert u.security_version == 2
    assert risk.assess(u, "trusted") == "privileged"


def test_delegation_bounds_revocation_and_live_scope(client_for):
    c = client_for("superadmin")
    p = Project.objects.get(code="SKY")
    original = User.objects.get(username="pm.sky")
    assignment = RoleAssignment.objects.get(user=original, role_id="PROJECT_MANAGER", entity=p.entity)
    assignment.amount_ceiling = 1000
    assignment.save()
    delegate = _user(c)
    today = timezone.localdate()
    body = {"assignment": str(assignment.pk), "delegate": delegate["id"], "valid_from": str(today), "valid_to": str(today + timedelta(days=2)), "amount_ceiling": "1001.00", "reason": "Leave cover"}
    assert c.post(f"{BASE}/delegations", body, format="json").status_code == 422
    body["amount_ceiling"] = "500.00"
    d = c.post(f"{BASE}/delegations", body, format="json")
    assert d.status_code == 201, d.data
    u = User.objects.get(pk=delegate["id"])
    authz = Authz(u)
    assert authz.check("material_request", "approve", entity_id=p.entity_id, project_id=p.pk, amount=500).allowed
    assert not authz.check("material_request", "approve", entity_id=p.entity_id, project_id=p.pk, amount=501).allowed
    assert c.post(f"{BASE}/delegations/{d.data['id']}/revoke", {"expectedVersion": 1, "reason": "Returned from leave"}, format="json").status_code == 200
    assert "PROJECT_MANAGER" not in Authz(u).roles()


def test_revoked_or_inactive_entity_removes_access(client_for):
    client_for("superadmin")
    user = User.objects.get(username="eng.sky")
    assert Authz(user).roles()
    LegalEntity.objects.filter(pk=Project.objects.get(code="SKY").entity_id).update(is_active=False)
    assert not Authz(user).roles()


def test_profile_validation_and_configured_financial_year(client_for):
    from datetime import date
    from core.services import fiscal_year, next_document_no
    c = client_for("superadmin")
    org = Organisation.objects.get(code="APICON")
    bad = c.patch(f"{BASE}/organisation/{org.pk}", {"expectedVersion": org.version, "company_profile_url": "http://insecure.example/profile.pdf"}, format="json")
    assert bad.status_code == 422
    r = c.patch(f"{BASE}/organisation/{org.pk}", {"expectedVersion": org.version, "email": "office@example.test", "phone": "+91 1234567890", "address": "Test Office", "financial_year_start_month": 1}, format="json")
    assert r.status_code == 200 and r.data["financial_year_start_month"] == 1
    entity = LegalEntity.objects.get(code="APC")
    assert next_document_no(entity, "TEST", date(2026, 2, 1)) == "TEST/APC/2026/00001"
    assert fiscal_year(date(2026, 2, 1)) == "2025-26"


def test_identity_changes_invalidate_access_and_refresh_tokens(client_for):
    from rest_framework_simplejwt.tokens import RefreshToken
    c = client_for("superadmin")
    user = User.objects.get(username="eng.sky")
    refresh = RefreshToken.for_user(user)
    refresh["sv"] = user.security_version
    viewer = APIClient()
    viewer.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}")
    assert viewer.get("/api/v1/me").status_code == 200
    updated = c.patch(f"{BASE}/users/{user.pk}", {"expectedVersion": user.version, "email": "changed@example.test"}, format="json")
    assert updated.status_code == 200
    assert viewer.get("/api/v1/me").status_code == 401
    assert APIClient().post("/api/v1/auth/refresh", {"refresh": str(refresh)}, format="json").status_code == 401


def test_privileged_roles_allow_direct_password_session(client_for):
    from rest_framework_simplejwt.tokens import RefreshToken
    client_for("superadmin")
    user = User.objects.get(username="admin")
    token = RefreshToken.for_user(user)
    viewer = APIClient()
    viewer.credentials(HTTP_AUTHORIZATION=f"Bearer {token.access_token}")
    assert viewer.get("/api/v1/me").status_code == 200
    token["mfa"] = True
    viewer.credentials(HTTP_AUTHORIZATION=f"Bearer {token.access_token}")
    assert viewer.get("/api/v1/me").status_code == 200


def test_record_read_and_delete_preserve_user_history(client_for):
    c = client_for("superadmin")
    user = _user(c, "delete")
    url = f"{BASE}/users/{user['id']}"
    read = c.get(url)
    assert read.status_code == 200 and read.data["email"] == user["email"]
    assert c.delete(url, {"expectedVersion": 1}, format="json").status_code == 422
    removed = c.delete(url, {"expectedVersion": 1, "reason": "Duplicate account"}, format="json")
    assert removed.status_code == 200 and removed.data["deleted"]  # never acted in the system → really deleted
    assert not User.objects.filter(pk=user["id"]).exists()
    assert AuditEvent.objects.filter(object_id=user["id"], action="settings.delete", reason="Duplicate account").exists()
    assert c.get(url).status_code == 404
    # a person who already acted stays (deactivated) so the audit trail keeps their name
    acted = _user(c, "acted")
    AuditEvent.objects.create(org_id=User.objects.get(pk=acted["id"]).org_id, actor_id=acted["id"], action="test.action", object_type="x", object_id="1")
    kept = c.delete(f"{BASE}/users/{acted['id']}", {"expectedVersion": 1, "reason": "Left company"}, format="json")
    assert kept.status_code == 200 and kept.data["deactivated"] and not User.objects.get(pk=acted["id"]).is_active
    stale = c.delete(f"{BASE}/users/{acted['id']}", {"expectedVersion": 1, "reason": "Again"}, format="json")
    assert stale.status_code == 409
    # service accounts (company careers page) are not listed or deletable
    User.objects.create(username="website.careers", org_id=User.objects.get(pk=acted["id"]).org_id, is_active=False)
    assert "website.careers" not in [u["username"] for u in c.get(f"{BASE}/users").data["items"]]


def test_delete_assignment_revokes_live_access(client_for):
    c = client_for("superadmin")
    user = _user(c, "revoke")
    assignment = _assignment(c, user).data
    url = f"{BASE}/assignments/{assignment['id']}"
    assert c.get(url).status_code == 200
    r = c.delete(url, {"expectedVersion": 1, "reason": "Assignment ended"}, format="json")
    assert r.status_code == 200 and r.data["is_revoked"]
    assert not Authz(User.objects.get(pk=user["id"])).roles()


def test_form_schema_and_site_location_validation(client_for):
    c = client_for("superadmin")
    schema = c.get(f"{BASE}/users/schema")
    assert schema.status_code == 200
    assert schema.data["fields"]["email"]["required"]
    assert schema.data["fields"]["mobile"]["max_length"] == 15
    assert client_for("eng.sky").get(f"{BASE}/users/schema").status_code == 403
    p = Project.objects.get(code="SKY")
    body = {"project": str(p.pk), "code": "GEO", "name": "Site with location", "latitude": "22.719600", "longitude": "75.857700", "geofence_m": 250}
    good = c.post(f"{BASE}/sites", body, format="json")
    assert good.status_code == 201, good.data
    assert good.data["latitude"] == "22.719600" and good.data["geofence_m"] == 250
    body["code"] = "BADGEO"
    body["latitude"] = "91"
    bad = c.post(f"{BASE}/sites", body, format="json")
    assert bad.status_code == 422 and "latitude" in bad.data["fieldErrors"]
    body["latitude"] = None
    bad = c.post(f"{BASE}/sites", body, format="json")
    assert bad.status_code == 422 and "longitude" in bad.data["fieldErrors"]


def test_user_profile_roles_are_unique_and_crud_permissions_are_enforced(client_for):
    c = client_for("superadmin")
    me = User.objects.get(username="superadmin")
    profile = c.get(f"{BASE}/users/{me.pk}")
    assert profile.status_code == 200
    assert profile.data["assignments"] == ["SUPER_ADMIN"]
    assert profile.data["permissions"]["edit"] is True
    assert profile.data["permissions"]["delete"] is False
    engineer = User.objects.get(username="eng.sky")
    other = c.get(f"{BASE}/users/{engineer.pk}")
    assert other.data["permissions"]["edit"] and other.data["permissions"]["delete"]
    assert client_for("eng.sky").get(f"{BASE}/users/{me.pk}").status_code == 403


def test_organisation_setup_snapshot_is_scoped_and_reports_missing_configuration(client_for):
    from core.models import Site, NumberSequence
    c = client_for("superadmin")
    setup = c.get(f"{BASE}/organisation/setup")
    assert setup.status_code == 200, setup.data
    assert len(setup.data["steps"]) == 5
    assert setup.data["organisation"]["code"] == "APICON"
    Site.objects.update(is_active=False)
    result = c.get(f"{BASE}/organisation/setup").data
    assert next(s for s in result["steps"] if s["key"] == "sites")["complete"] is False
    assert next(s for s in result["steps"] if s["key"] == "profile")["missing"]
    other = Organisation.objects.create(code="PRIVATE", name="Other")
    entity = LegalEntity.objects.create(org=other, code="PRIVATE", name="Other entity")
    NumberSequence.objects.create(entity=entity, doc_type="SECRET", fiscal_year="2026-27", last_value=123)
    result = c.get(f"{BASE}/organisation/setup").data
    assert not any(row["documentType"] == "SECRET" for row in result["numbering"])
    assert client_for("eng.sky").get(f"{BASE}/organisation/setup").status_code == 403


def test_change_role_on_assignment_keeps_scope_and_history(client_for):
    c = client_for("superadmin")
    user = _user(c, "rolechange")
    a = _assignment(c, user).data
    r = c.patch(f"{BASE}/assignments/{a['id']}", {"expectedVersion": 1, "role": "STRUCTURAL_DESIGN_ENGINEER"}, format="json")
    assert r.status_code == 200, r.data
    assert r.data["id"] != a["id"] and r.data["role"] == "STRUCTURAL_DESIGN_ENGINEER"
    old, new = RoleAssignment.objects.get(pk=a["id"]), RoleAssignment.objects.get(pk=r.data["id"])
    assert old.is_revoked and not new.is_revoked
    assert list(new.projects.values_list("code", flat=True)) == ["SKY"]
    roles = Authz(User.objects.get(pk=user["id"])).roles()
    assert "STRUCTURAL_DESIGN_ENGINEER" in roles and "SITE_ENGINEER" not in roles
    assert AuditEvent.objects.filter(action="settings.revoke", reason__startswith="Role changed").exists()
    assert c.patch(f"{BASE}/assignments/{a['id']}", {"expectedVersion": 2, "role": "SITE_ENGINEER"}, format="json").status_code == 409


def test_temporary_password_login_forces_change_and_expires(client_for):
    c = client_for("admin")
    r = c.post(f"{BASE}/users", {"username": "temp.user", "first_name": "Temp", "email": "temp.user@example.test"}, format="json")
    assert r.status_code == 201, r.data
    t = c.post(f"{BASE}/users/{r.data['id']}/temporary-password", {}, format="json")
    assert t.status_code == 200 and len(t.data["temporaryPassword"]) == 12
    anon = APIClient()
    lg = anon.post("/api/v1/auth/login", {"email": "temp.user@example.test", "password": t.data["temporaryPassword"]}, format="json")
    assert lg.status_code == 200 and lg.data["mustChangePassword"]
    anon.credentials(HTTP_AUTHORIZATION=f"Bearer {lg.data['access']}")
    assert anon.get("/api/v1/me").data["mustChangePassword"]
    assert anon.get("/api/v1/me/approvals").status_code == 403  # blocked until own password is set
    ch = anon.post("/api/v1/me/password", {"currentPassword": t.data["temporaryPassword"], "newPassword": "Bridge#Span2027"}, format="json")
    assert ch.status_code == 200, ch.data
    u = User.objects.get(email="temp.user@example.test")
    assert not u.must_change_password and u.temp_password_expires_at is None
    # a re-issued password that has expired cannot sign in
    t2 = c.post(f"{BASE}/users/{u.pk}/temporary-password", {}, format="json").data
    User.objects.filter(pk=u.pk).update(temp_password_expires_at=timezone.now() - timedelta(minutes=1))
    bad = APIClient().post("/api/v1/auth/login", {"email": "temp.user@example.test", "password": t2["temporaryPassword"]}, format="json")
    assert bad.status_code == 401 and bad.data["code"] == "TEMP_PASSWORD_EXPIRED"
    assert not AuditEvent.objects.filter(data__icontains=t2["temporaryPassword"]).exists()


def test_hr_admin_adds_users_and_issues_temporary_passwords_but_nothing_else(client_for):
    hr = client_for("hr.admin")
    r = hr.post(f"{BASE}/users", {"username": "site.writer", "first_name": "Site", "last_name": "Writer", "email": "site.writer@apicon.example"}, format="json")
    assert r.status_code == 201, r.data
    t = hr.post(f"{BASE}/users/{r.data['id']}/temporary-password", {}, format="json")
    assert t.status_code == 200 and t.data["temporaryPassword"]
    assert "site.writer" in [u["username"] for u in hr.get(f"{BASE}/users").data["items"]]
    # admin accounts, other settings and deleting stay with an organisation admin
    admin = User.objects.get(username="superadmin")
    assert hr.post(f"{BASE}/users/{admin.pk}/temporary-password", {}, format="json").status_code == 403
    assert hr.patch(f"{BASE}/users/{admin.pk}", {"first_name": "X", "expectedVersion": admin.version}, format="json").status_code == 403
    assert hr.delete(f"{BASE}/users/{r.data['id']}", {"expectedVersion": 1, "reason": "x"}, format="json").status_code == 403
    assert hr.get(f"{BASE}/entities").status_code == 200
    assert hr.post(f"{BASE}/assignments", {"user": r.data["id"], "role": "SUPER_ADMIN"}, format="json").status_code == 403
    assert "settings" in __import__("iam.modules", fromlist=["for_roles"]).for_roles({"HR_ADMIN"})
