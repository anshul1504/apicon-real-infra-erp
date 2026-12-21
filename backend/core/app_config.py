"""MB-ADMIN: server-driven control of the BridgeLink Android app.

GET  /mobile/config            app reads this on start / resume (anonymous part: update + maintenance + support)
GET  /settings/mobile-app      admin: current config + catalogues (features, quick actions, modules, roles)
PUT  /settings/mobile-app      admin: save (expectedVersion, audited)

Enforcement is on the server, not only in the app: every API call sent with `X-Client: android` passes `gate()`
(from the JWT authenticator and at token issue), so an old app, maintenance, a blocked role, a feature switched off or
a hidden module is refused even if the phone ignores the config. The web ERP is never affected."""
from django.core.cache import cache
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from core.models import MobileAppConfig, Organisation
from core.services import DomainError, audit, check_version

ADMIN_ROLES = {"SUPER_ADMIN", "ORG_ADMIN"}
FEATURES = [("askSpan", "Ask Span assistant"), ("qrScan", "Scan QR"), ("tasks", "Work tasks"), ("modules", "All modules (registers)"),
            ("phoneApprovals", "Approve / reject on phone"), ("search", "Search")]
# key → (label, icon, kind, target, iam module or None). kind "tab" opens an app screen, "web" an ERP form in the in-app viewer.
QUICK = {
    "modules": ("All modules", "menu", "tab", "modules", None),
    "tasks": ("My tasks", "done", "tab", "tasks", "tasks"),
    "approvals": ("Approvals", "check", "tab", "approvals", None),
    "search": ("Search", "search", "tab", "search", None),
    "material_request": ("Material request", "add", "web", "/procurement/material-requests/new", "procurement"),
    "grn": ("Receive material", "inbox", "web", "/procurement/grn/new", "procurement"),
    "dpr": ("Daily progress", "date", "web", "/projects/dpr/new", "projects"),
    "snag": ("Raise snag", "warning", "web", "/quality/snags/new", "quality"),
    "leave": ("Apply leave", "face", "web", "/hr/leaves/new", "hr"),
    "claim": ("Expense claim", "money", "web", "/hr/claims/new", "hr"),
    "labour_attendance": ("Labour attendance", "people", "web", "/labour/attendance/new", "labour"),
    "machine_log": ("Machine log", "build", "web", "/plant/fuel/new", "plant"),
    "helpdesk": ("Report issue", "info", "web", "/helpdesk/tickets", "helpdesk"),
}
DEFAULT_QUICK = ["modules", "tasks", "approvals", "material_request", "dpr", "snag", "leave", "machine_log", "helpdesk"]
FEATURE_PATHS = {"askSpan": ("/assistant/",), "tasks": ("/work-tasks",), "qrScan": ("/qr/",), "search": ("/search",),
                 "modules": ("/mobile/modules", "/mobile/registers/", "/mobile/records/")}
OPEN_PATHS = ("/mobile/config", "/auth/", "/health")
TONES = ("info", "warning", "danger")


def _key(org_id):
    return f"mobile-app-config:{org_id}"


def get_config(org_id=None):
    """Cached (60 s, cleared on save). Single-tenant deployments without a user fall back to the first organisation."""
    if org_id is None:
        org_id = Organisation.objects.order_by("created_at").values_list("id", flat=True).first()
        if org_id is None:
            return None
    cfg = cache.get(_key(org_id))
    if cfg is None:
        cfg, _ = MobileAppConfig.objects.get_or_create(org_id=org_id, defaults={"quick_actions": DEFAULT_QUICK})
        cache.set(_key(org_id), cfg, 60)
    return cfg


def is_admin(user):
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    from iam.authz import Authz
    return bool(Authz(user).roles() & ADMIN_ROLES)


def feature_on(cfg, key):
    return (cfg.features or {}).get(key, True) is not False


def _app_version(request):
    try:
        return int(request.headers.get("X-App-Version") or 1)
    except ValueError:
        return 1


def is_app(request):
    return (request.headers.get("X-Client") or "").lower() == "android"


def blocked(cfg, user):
    if not cfg.blocked_roles or is_admin(user):
        return False
    from iam.authz import Authz
    roles = Authz(user).roles()
    return bool(roles) and roles <= set(cfg.blocked_roles)


def gate(request, user=None, issuing=False):
    """Raise when the Android app may not make this call. No-op for the web and other clients."""
    if not is_app(request):
        return
    path = request.path
    cfg = get_config(getattr(user, "org_id", None) if user else None)
    if cfg is None or path.rstrip("/").endswith("/mobile/config"):
        return
    if _app_version(request) < cfg.min_version_code:
        raise DomainError(cfg.update_message or "Please update the BridgeLink app to continue.", code="APP_UPDATE_REQUIRED", status=426)
    if user is None:
        if cfg.maintenance and not any(p in path for p in OPEN_PATHS):
            raise DomainError(cfg.maintenance_message or "The app is under maintenance. Please try again later.", code="APP_MAINTENANCE", status=503)
        return
    admin = is_admin(user)
    if cfg.maintenance and not admin and (issuing or "/auth/" not in path):
        raise DomainError(cfg.maintenance_message or "The app is under maintenance. Please try again later.", code="APP_MAINTENANCE", status=503)
    if (issuing or "/auth/" not in path) and blocked(cfg, user):
        raise DomainError("Your role cannot use the mobile app. Please use the web ERP.", code="APP_ACCESS_OFF", status=403)
    if issuing:
        return
    for feat, prefixes in FEATURE_PATHS.items():
        if not feature_on(cfg, feat) and any(p in path for p in prefixes):
            raise DomainError("This feature is switched off for the app by your administrator.", code="FEATURE_OFF", status=403)
    if not feature_on(cfg, "phoneApprovals") and request.method == "POST" and path.rstrip("/").endswith("/transitions"):
        raise DomainError("Approvals on the phone are switched off by your administrator. Use the web ERP.", code="FEATURE_OFF", status=403)


def module_hidden(cfg, app_label):
    return bool(cfg) and app_label in (cfg.hidden_modules or [])


def _announcement(cfg):
    if not cfg.announcement or (cfg.announcement_until and cfg.announcement_until < timezone.now()):
        return None
    return {"text": cfg.announcement, "tone": cfg.announcement_tone}


def client_payload(cfg, request, user=None):
    v = _app_version(request)
    out = {"minVersionCode": cfg.min_version_code, "latestVersionCode": cfg.latest_version_code,
           "updateRequired": v < cfg.min_version_code, "updateAvailable": v < cfg.latest_version_code,
           "updateUrl": cfg.update_url, "updateMessage": cfg.update_message,
           "maintenance": cfg.maintenance, "maintenanceMessage": cfg.maintenance_message,
           "support": {"phone": cfg.support_phone, "email": cfg.support_email},
           "features": {k: feature_on(cfg, k) for k, _ in FEATURES}}
    if user is None:
        return out
    from iam.authz import Authz
    from iam.modules import for_roles
    admin = is_admin(user)
    mods = set(for_roles(Authz(user).roles())) | ({"tasks", "helpdesk"} if admin else set())
    quick = []
    for k in (cfg.quick_actions or DEFAULT_QUICK):
        if k not in QUICK:
            continue
        label, icon, kind, target, module = QUICK[k]
        if module and module not in mods:
            continue
        if kind == "tab" and target in FEATURE_PATHS and not feature_on(cfg, target):
            continue
        quick.append({"key": k, "label": label, "icon": icon, "kind": kind, "target": target})
    out.update({"quickActions": quick,
                "hiddenModules": list(cfg.hidden_modules or []), "announcement": _announcement(cfg),
                "maintenanceBypass": cfg.maintenance and admin, "appAccess": not blocked(cfg, user)})
    return out


@api_view(["GET"])
@permission_classes([AllowAny])
def mobile_config(request):
    user = request.user if request.user.is_authenticated else None
    cfg = get_config(user.org_id if user else None)
    if cfg is None:
        return Response({})
    return Response(client_payload(cfg, request, user))


class ConfigIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField()
    minVersionCode = serializers.IntegerField(min_value=1, max_value=100000)
    latestVersionCode = serializers.IntegerField(min_value=1, max_value=100000)
    updateUrl = serializers.URLField(required=False, allow_blank=True)
    updateMessage = serializers.CharField(required=False, allow_blank=True, max_length=300)
    maintenance = serializers.BooleanField()
    maintenanceMessage = serializers.CharField(required=False, allow_blank=True, max_length=300)
    announcement = serializers.CharField(required=False, allow_blank=True, max_length=300)
    announcementTone = serializers.ChoiceField(TONES, required=False, default="info")
    announcementUntil = serializers.DateTimeField(required=False, allow_null=True)
    features = serializers.DictField(child=serializers.BooleanField())
    quickActions = serializers.ListField(child=serializers.ChoiceField(list(QUICK)), max_length=12)
    hiddenModules = serializers.ListField(child=serializers.CharField(max_length=40), required=False, default=list)
    blockedRoles = serializers.ListField(child=serializers.CharField(max_length=40), required=False, default=list)
    supportPhone = serializers.CharField(required=False, allow_blank=True, max_length=25)
    supportEmail = serializers.EmailField(required=False, allow_blank=True)

    def validate(self, d):
        if d["latestVersionCode"] < d["minVersionCode"]:
            raise serializers.ValidationError({"latestVersionCode": ["Must be at least the minimum version"]})
        if d["minVersionCode"] > 1 and not d.get("updateUrl"):
            raise serializers.ValidationError({"updateUrl": ["Required when you force an update"]})
        if set(d.get("blockedRoles") or []) & ADMIN_ROLES:
            raise serializers.ValidationError({"blockedRoles": ["Admin roles cannot be blocked"]})
        return d


def _admin_view(cfg):
    from core.mobile_api import MODULES
    from iam.models import Role
    return {"id": str(cfg.id), "version": cfg.version, "minVersionCode": cfg.min_version_code, "latestVersionCode": cfg.latest_version_code,
            "updateUrl": cfg.update_url, "updateMessage": cfg.update_message, "maintenance": cfg.maintenance,
            "maintenanceMessage": cfg.maintenance_message, "announcement": cfg.announcement, "announcementTone": cfg.announcement_tone,
            "announcementUntil": cfg.announcement_until, "features": {k: feature_on(cfg, k) for k, _ in FEATURES},
            "quickActions": list(cfg.quick_actions or DEFAULT_QUICK), "hiddenModules": list(cfg.hidden_modules or []),
            "blockedRoles": list(cfg.blocked_roles or []), "supportPhone": cfg.support_phone, "supportEmail": cfg.support_email,
            "updatedAt": cfg.updated_at, "updatedBy": cfg.updated_by.get_full_name() or cfg.updated_by.email if cfg.updated_by else None,
            "catalog": {"features": [{"key": k, "label": l} for k, l in FEATURES],
                        "quickActions": [{"key": k, "label": v[0], "module": v[4]} for k, v in QUICK.items()],
                        "modules": [{"key": k, "label": t} for k, t, _c in MODULES],
                        "roles": [{"code": r.code, "name": r.name} for r in Role.objects.filter(is_external=False).exclude(code__in=ADMIN_ROLES).order_by("name")]}}


@api_view(["GET", "PUT"])
def admin_config(request):
    if not is_admin(request.user) or not request.user.org_id:
        raise DomainError("Only an administrator can manage the mobile app", code="FORBIDDEN", status=403)
    cfg = MobileAppConfig.objects.get_or_create(org_id=request.user.org_id, defaults={"quick_actions": DEFAULT_QUICK})[0]
    if request.method == "GET":
        return Response(_admin_view(cfg))
    s = ConfigIn(data=request.data)
    s.is_valid(raise_exception=True)
    d = s.validated_data
    check_version(cfg, d["expectedVersion"])
    from core.mobile_api import MODULES
    from iam.models import Role
    mod_keys = {k for k, _t, _c in MODULES}
    role_keys = set(Role.objects.values_list("code", flat=True))
    before = _admin_view(cfg)
    cfg.min_version_code, cfg.latest_version_code = d["minVersionCode"], d["latestVersionCode"]
    cfg.update_url, cfg.update_message = d.get("updateUrl", ""), d.get("updateMessage", "")
    cfg.maintenance, cfg.maintenance_message = d["maintenance"], d.get("maintenanceMessage", "")
    cfg.announcement, cfg.announcement_tone, cfg.announcement_until = d.get("announcement", ""), d["announcementTone"], d.get("announcementUntil")
    cfg.features = {k: bool(d["features"].get(k, True)) for k, _ in FEATURES}
    cfg.quick_actions = list(dict.fromkeys(d["quickActions"]))
    cfg.hidden_modules = [m for m in dict.fromkeys(d["hiddenModules"]) if m in mod_keys]
    cfg.blocked_roles = [r for r in dict.fromkeys(d["blockedRoles"]) if r in role_keys]
    cfg.support_phone, cfg.support_email = d.get("supportPhone", ""), d.get("supportEmail", "")
    cfg.updated_by = request.user
    cfg.version += 1
    cfg.save()
    cache.delete(_key(cfg.org_id))
    after = _admin_view(cfg)
    changed = {k: after[k] for k in after if k not in ("version", "updatedAt", "updatedBy", "catalog") and after[k] != before[k]}
    audit("mobile_app.config", cfg, actor=request.user, org_id=cfg.org_id, data={"changed": changed})
    return Response(after)
