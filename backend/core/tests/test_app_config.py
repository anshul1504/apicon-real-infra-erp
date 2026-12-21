"""MB-ADMIN: the admin controls the Android app from the server, and the server enforces it for `X-Client: android`
(old app, maintenance, blocked role, feature off, hidden module) without affecting the web ERP."""
import pytest
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from iam.models import User

pytestmark = pytest.mark.django_db
APP = {"HTTP_X_CLIENT": "android", "HTTP_X_APP_VERSION": "3"}


def jwt(username):
    u = User.objects.get(username=username)
    r = RefreshToken.for_user(u)
    r["sv"] = u.security_version
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.access_token}")
    return c


def put(admin, **changes):
    cur = admin.get("/api/v1/settings/mobile-app").data
    body = {k: cur[k] for k in ("minVersionCode", "latestVersionCode", "updateUrl", "updateMessage", "maintenance", "maintenanceMessage", "announcement",
                                "announcementTone", "announcementUntil", "features", "quickActions", "hiddenModules", "blockedRoles", "supportPhone", "supportEmail")}
    body.update(changes, expectedVersion=cur["version"])
    return admin.put("/api/v1/settings/mobile-app", body, format="json")


def test_only_admin_manages_and_changes_are_audited(seeded, client_for):
    assert client_for("buyer").get("/api/v1/settings/mobile-app").status_code == 403
    admin = jwt("superadmin")
    d = admin.get("/api/v1/settings/mobile-app").data
    assert {f["key"] for f in d["catalog"]["features"]} >= {"askSpan", "qrScan", "tasks", "phoneApprovals"}
    assert all(r["code"] not in ("SUPER_ADMIN", "ORG_ADMIN") for r in d["catalog"]["roles"])
    r = put(admin, announcement="Site closed Sunday", quickActions=["approvals", "leave", "material_request"], supportPhone="+911234567890")
    assert r.status_code == 200 and r.data["version"] == d["version"] + 1
    assert put(admin, expectedVersion=1).status_code in (200, 409)  # put() re-reads, so this passes; a stale write is below
    stale = dict(r.data); stale.pop("catalog")
    assert admin.put("/api/v1/settings/mobile-app", {**stale, "expectedVersion": 1}, format="json").status_code == 409
    assert put(admin, blockedRoles=["ORG_ADMIN"]).status_code == 422
    assert put(admin, minVersionCode=5, latestVersionCode=5, updateUrl="").status_code == 422
    from core.models import AuditEvent
    assert AuditEvent.objects.filter(action="mobile_app.config").exists()


def test_app_reads_config_with_role_filtered_quick_actions(seeded):
    admin = jwt("superadmin")
    put(admin, announcement="Safety week", announcementTone="warning", quickActions=["approvals", "leave", "material_request"])
    anon = APIClient().get("/api/v1/mobile/config", **APP).data
    assert "quickActions" not in anon and anon["maintenance"] is False and anon["features"]["qrScan"] is True
    buyer = jwt("buyer").get("/api/v1/mobile/config", **APP).data
    keys = [q["key"] for q in buyer["quickActions"]]
    assert "material_request" in keys and "leave" not in keys  # buyer has no HR module
    assert buyer["announcement"] == {"text": "Safety week", "tone": "warning"} and buyer["support"]


def test_server_enforces_for_the_app_only(seeded):
    admin, buyer = jwt("superadmin"), jwt("buyer")
    # feature off → refused for the app, web untouched
    put(admin, features={"tasks": False, "askSpan": True, "qrScan": True, "modules": True, "phoneApprovals": True, "search": True})
    assert buyer.get("/api/v1/work-tasks", **APP).status_code == 403
    assert buyer.get("/api/v1/work-tasks").status_code == 200
    # hidden module → registers 404 in the app
    put(admin, features={}, hiddenModules=["procurement"])
    mods = {m["key"] for m in buyer.get("/api/v1/mobile/modules", **APP).data["items"]}
    assert "procurement" not in mods and "procurement" in {m["key"] for m in buyer.get("/api/v1/mobile/modules").data["items"]}
    assert buyer.get("/api/v1/mobile/registers/material_request", **APP).status_code == 404
    # forced update
    put(admin, hiddenModules=[], minVersionCode=4, latestVersionCode=4, updateUrl="https://example.org/app.apk")
    r = buyer.get("/api/v1/me", **APP)
    assert r.status_code == 426 and r.data["code"] == "APP_UPDATE_REQUIRED"
    assert buyer.get("/api/v1/me", HTTP_X_CLIENT="android", HTTP_X_APP_VERSION="4").status_code == 200
    # maintenance: staff refused, admin bypasses, web fine
    put(admin, minVersionCode=1, latestVersionCode=1, maintenance=True, maintenanceMessage="Back at 6 pm")
    r = buyer.get("/api/v1/me", **APP)
    assert r.status_code == 503 and r.data["message"] == "Back at 6 pm"
    assert admin.get("/api/v1/me", **APP).status_code == 200 and buyer.get("/api/v1/me").status_code == 200
    assert APIClient().get("/api/v1/mobile/config", **APP).data["maintenance"] is True
    # blocked role (all of buyer's roles)
    from iam.authz import Authz
    roles = sorted(Authz(User.objects.get(username="buyer")).roles())
    put(admin, maintenance=False, blockedRoles=roles)
    r = buyer.get("/api/v1/me", **APP)
    assert r.status_code == 403 and r.data["code"] == "APP_ACCESS_OFF"
    assert jwt("buyer").get("/api/v1/mobile/config", **APP).status_code == 200  # config stays readable so the app can explain
