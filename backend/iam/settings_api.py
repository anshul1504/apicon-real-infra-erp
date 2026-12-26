"""Phase A administration: organisation, scoped users, role assignments and delegations.

All writes use explicit schemas, version preconditions, audit and transactional outbox.
Role templates are shared immutable catalogue entries; never expose Django staff/superuser flags.
"""
from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.contrib.auth import password_validation
from django.core.validators import RegexValidator
from django.db import transaction
from django.db.models import Q, F
from django.http import Http404
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from core.api.idempotency import idempotent
from core.models import Organisation, LegalEntity, Project, Site, AuditEvent, NumberSequence
from core.services import DomainError, Forbidden, audit, check_version, emit
from iam.authz import Authz
from iam.models import User, Role, RoleAssignment, Delegation, TrustedDevice, OtpChallenge

SYSTEM_USERS = {'website.careers'}
HR_READ = {'users', 'entities', 'projects', 'sites', 'assignments', 'roles'}


class OrgIn(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    email = serializers.EmailField(max_length=254, required=False, allow_blank=True)
    phone = serializers.RegexField(r"^[+0-9 ()-]{7,25}$", max_length=25, required=False, allow_blank=True)
    website = serializers.URLField(max_length=200, required=False, allow_blank=True)
    address = serializers.CharField(required=False, allow_blank=True)
    city = serializers.CharField(max_length=100, required=False, allow_blank=True)
    state = serializers.CharField(max_length=100, required=False, allow_blank=True)
    pincode = serializers.CharField(max_length=12, required=False, allow_blank=True)
    country = serializers.RegexField(r"^[A-Z]{2}$", required=False)
    pan = serializers.RegexField(r"^[A-Z]{5}[0-9]{4}[A-Z]$", required=False, allow_blank=True)
    registration_number = serializers.CharField(max_length=50, required=False, allow_blank=True)
    financial_year_start_month = serializers.IntegerField(min_value=1, max_value=12, required=False)
    timezone = serializers.CharField(max_length=50, required=False)
    company_profile_url = serializers.URLField(max_length=200, required=False, allow_blank=True)

    def validate_company_profile_url(self, value):
        from urllib.parse import urlsplit
        if value and urlsplit(value).scheme != "https": raise serializers.ValidationError("Use an HTTPS company profile URL.")
        return value

    def validate_timezone(self, value):
        try: ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError): raise serializers.ValidationError("Choose a valid timezone.")
        return value

class EntityIn(serializers.Serializer):
    legal_type = serializers.ChoiceField(choices=['','private_limited','public_limited','llp','partnership','proprietorship','trust','other'], required=False, allow_blank=True)
    registration_number = serializers.CharField(max_length=50, required=False, allow_blank=True)
    website = serializers.URLField(required=False, allow_blank=True)
    city = serializers.CharField(max_length=100, required=False, allow_blank=True)
    state = serializers.CharField(max_length=100, required=False, allow_blank=True)
    pincode = serializers.CharField(max_length=12, required=False, allow_blank=True)
    country = serializers.RegexField(r'^[A-Z]{2}$', required=False)

    code = serializers.RegexField(r"^[A-Z0-9_-]{1,20}$")
    name = serializers.CharField(max_length=200)
    gstin = serializers.RegexField(r"^[0-9A-Z]{15}$", required=False, allow_blank=True)
    pan = serializers.RegexField(r"^[A-Z]{5}[0-9]{4}[A-Z]$", required=False, allow_blank=True)
    cin = serializers.RegexField(r"^[A-Z0-9]{21}$", required=False, allow_blank=True)
    address = serializers.CharField(required=False, allow_blank=True)
    email = serializers.EmailField(max_length=254, required=False, allow_blank=True)
    phone = serializers.RegexField(r"^[+0-9 ()-]{7,25}$", max_length=25, required=False, allow_blank=True)
    base_currency = serializers.ChoiceField(choices=["INR", "USD", "EUR", "GBP", "AED"], default="INR")
    is_active = serializers.BooleanField(default=True)

class ProjectIn(serializers.Serializer):
    entity = serializers.UUIDField()
    code = serializers.RegexField(r"^[A-Z0-9_-]{1,30}$")
    name = serializers.CharField(max_length=200)
    client_name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    timezone = serializers.CharField(max_length=50, default="Asia/Kolkata")
    status = serializers.ChoiceField(choices=Project.Status.choices, default="draft")
    start_date = serializers.DateField(required=False, allow_null=True)
    end_date = serializers.DateField(required=False, allow_null=True)
    def validate_timezone(self, value):
        try: ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError): raise serializers.ValidationError("Choose a valid timezone.")
        return value

class SiteIn(serializers.Serializer):
    project = serializers.UUIDField()
    code = serializers.RegexField(r"^[A-Z0-9_-]{1,30}$")
    name = serializers.CharField(max_length=200)
    address = serializers.CharField(required=False, allow_blank=True)
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6, min_value=Decimal("-90"), max_value=Decimal("90"), required=False, allow_null=True)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6, min_value=Decimal("-180"), max_value=Decimal("180"), required=False, allow_null=True)
    geofence_m = serializers.IntegerField(min_value=1, max_value=100000, default=300)
    is_active = serializers.BooleanField(default=True)

class UserIn(serializers.Serializer):
    username = serializers.RegexField(r"^[\w.@+-]{1,150}$")
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    email = serializers.EmailField(max_length=254)
    job_title = serializers.CharField(max_length=120, required=False, allow_blank=True)
    bio = serializers.CharField(max_length=500, required=False, allow_blank=True)
    mobile = serializers.RegexField(r"^\+?[0-9]{7,15}$", max_length=15, required=False, allow_blank=True)
    preferred_language = serializers.ChoiceField(choices=["en", "hi"], default="en")
    is_active = serializers.BooleanField(default=True)
    initialPassword = serializers.CharField(min_length=8, max_length=128, required=False, write_only=True)
    extra_modules = serializers.ListField(child=serializers.ChoiceField(choices=["procurement", "vendors", "projects", "contracts", "quality", "sales", "accounts", "hr", "labour", "assets", "plant", "security", "policies", "settings"]), required=False)

class AssignmentIn(serializers.Serializer):
    user = serializers.UUIDField()
    role = serializers.SlugRelatedField(slug_field="code", queryset=Role.objects.all())
    entity = serializers.UUIDField()
    all_projects = serializers.BooleanField(default=False)
    projects = serializers.ListField(child=serializers.UUIDField(), default=list)
    sites = serializers.ListField(child=serializers.UUIDField(), default=list)
    valid_from = serializers.DateField(default=timezone.localdate)
    valid_to = serializers.DateField(required=False, allow_null=True)
    amount_ceiling = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True)

class DelegationIn(serializers.Serializer):
    assignment = serializers.UUIDField()
    delegate = serializers.UUIDField()
    valid_from = serializers.DateField()
    valid_to = serializers.DateField()
    amount_ceiling = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True)
    reason = serializers.CharField(max_length=2000)

SCHEMAS = {"organisation": OrgIn, "entities": EntityIn, "projects": ProjectIn, "sites": SiteIn,
           "users": UserIn, "assignments": AssignmentIn, "delegations": DelegationIn}
MODELS = {"organisation": Organisation, "entities": LegalEntity, "projects": Project,
          "sites": Site, "users": User, "roles": Role, "assignments": RoleAssignment, "delegations": Delegation}
FIELDS = {
    "organisation": ["code", "name", "email", "phone", "website", "address", "city", "state", "pincode", "country", "pan", "registration_number", "financial_year_start_month", "timezone", "company_profile_url"],
    "entities": ["legal_type", "registration_number", "website", "city", "state", "pincode", "country", "code", "name", "gstin", "pan", "cin", "address", "email", "phone", "base_currency", "is_active"],
    "projects": ["entity_id", "code", "name", "client_name", "timezone", "status", "start_date", "end_date"],
    "sites": ["project_id", "code", "name", "address", "latitude", "longitude", "geofence_m", "is_active"],
    "users": ["username", "first_name", "last_name", "email", "mobile", "job_title", "bio", "preferred_language", "is_active"],
    "assignments": ["user_id", "role_id", "entity_id", "all_projects", "valid_from", "valid_to", "amount_ceiling", "is_revoked"],
    "delegations": ["assignment_id", "original_id", "delegate_id", "valid_from", "valid_to", "amount_ceiling", "reason", "is_revoked"],
}


class SettingsViewSet(viewsets.ViewSet):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.setup_access(kwargs.get("kind"))

    def setup_access(self, kind):
        if kind not in MODELS:
            raise Http404
        self.kind = kind
        self.authz = Authz(self.request.user)
        self.super_admin = self.authz.has_any_role("SUPER_ADMIN")
        self.entities = set()
        for g in self.authz.grantables:
            if (g.role, "user", "administer") in self.authz.grants:
                self.entities.add(g.entity_id)
        if self.super_admin and self.entities:
            self.entities = set(LegalEntity.objects.filter(org=self.request.user.org).values_list("pk", flat=True))
        # HR admin (not an org admin): may add users and issue temporary passwords; everything else is read-only
        self.hr_only = False
        if not self.entities and self.request.user.org_id:
            hr = {g.entity_id for g in self.authz.grantables if g.role == "HR_ADMIN"}
            if hr and kind in HR_READ:
                self.entities, self.hr_only = hr, True
                if self.request.method not in ("GET", "HEAD", "OPTIONS") and kind != "users":
                    raise Forbidden("HR can add users and give temporary passwords; other settings need an organisation admin.")
        if not self.request.user.org_id or not self.entities:
            raise Forbidden("Settings administration requires an active administrator assignment.")

    def qs(self):
        k = self.kind
        if k == "organisation": return Organisation.objects.filter(pk=self.request.user.org_id)
        if k == "roles": return Role.objects.prefetch_related("grants").order_by("code")
        if k == "entities": return LegalEntity.objects.filter(org=self.request.user.org, pk__in=self.entities)
        if k == "sites": return Site.objects.filter(project__org=self.request.user.org, project__entity_id__in=self.entities)
        if k == "delegations": return Delegation.objects.filter(assignment__org=self.request.user.org, assignment__entity_id__in=self.entities)
        qs = MODELS[k].objects.filter(org=self.request.user.org)
        if k in {"projects", "assignments"}: qs = qs.filter(entity_id__in=self.entities)
        if k == "users": qs = qs.exclude(username__in=SYSTEM_USERS)  # service accounts (careers page) are not people to manage
        return qs

    def get_obj(self, pk, lock=False):
        qs = self.qs()
        if lock: qs = qs.select_for_update()
        obj = qs.filter(pk=pk).first()
        if obj is None: raise Http404
        return obj

    def can_manage_user(self, user):
        if user.org_id != self.request.user.org_id: raise Http404
        if getattr(self, 'hr_only', False):
            if user.assignments.filter(RoleAssignment.active_q(), role_id__in=["SUPER_ADMIN", "ORG_ADMIN"]).exists():
                raise Forbidden("Administrator accounts are reset by another administrator.")
            return
        if not self.super_admin:
            if user.assignments.exclude(entity_id__in=self.entities).exists() or user.assignments.filter(role_id="SUPER_ADMIN").exists():
                raise Forbidden("This account has authority outside your administration scope.")

    def out(self, obj):
        if self.kind == "roles":
            return {"id": obj.pk, "code": obj.code, "name": obj.name, "description": obj.description,
                    "is_privileged": obj.is_privileged, "is_external": obj.is_external,
                    "grants": list(obj.grants.values("resource", "action", "scope", "masked_fields"))}
        editable = self.kind != "organisation" or self.super_admin
        if self.kind == "users":
            try: self.can_manage_user(obj)
            except Forbidden: editable = False
        if self.kind == "assignments": editable = not obj.is_revoked and obj.user_id != self.request.user.pk and (self.super_admin or obj.role_id not in {"SUPER_ADMIN", "ORG_ADMIN"})
        if self.kind == "delegations": editable = not obj.is_revoked
        if getattr(self, "hr_only", False) and self.kind != "users": editable = False
        result = {"id": str(obj.pk), "version": obj.version, "permissions": {"edit": editable, "revoke": editable and self.kind in {"assignments", "delegations"}, "delete": editable and self.kind not in {"organisation", "roles"} and not (self.kind == "users" and obj.pk == self.request.user.pk) and not getattr(self, "hr_only", False)}}
        for field in FIELDS[self.kind]:
            value = getattr(obj, field)
            key = field.removesuffix("_id")
            result[key] = str(value) if value is not None and not isinstance(value, (str, int, bool)) else value
        if self.kind == "users":
            result["has_avatar"] = bool(obj.avatar)
            result["name"] = obj.get_full_name() or obj.username
            result["assignments"] = list(obj.assignments.filter(RoleAssignment.active_q(), org=self.request.user.org, entity_id__in=self.entities).values_list("role_id", flat=True).distinct())
            result["last_login"] = obj.last_login.isoformat() if obj.last_login else None
            result["date_joined"] = obj.date_joined.isoformat()
            result["must_change_password"] = obj.must_change_password
            result["extra_modules"] = list(obj.extra_modules or [])
            result["temp_password_expires_at"] = obj.temp_password_expires_at.isoformat() if obj.temp_password_expires_at else None
        if self.kind == "assignments":
            result.update(projects=[str(v) for v in obj.projects.values_list("pk", flat=True)],
                          sites=[str(v) for v in obj.sites.values_list("pk", flat=True)],
                          userName=obj.user.get_full_name() or obj.user.username, roleName=obj.role.name,
                          entityName=obj.entity.name)
        if self.kind == "delegations": result.update(originalName=obj.original.get_full_name(), delegateName=obj.delegate.get_full_name())
        return result

    def setup(self, request, kind=None):
        self.setup_access("organisation")
        org = self.get_obj(request.user.org_id)
        profile = self.out(org)
        def rows(resource):
            self.kind = resource
            return [self.out(obj) for obj in self.qs()]
        entities = rows("entities")
        projects = rows("projects")
        sites = rows("sites")
        users = rows("users")
        assignments = rows("assignments")
        self.kind = "organisation"
        today = timezone.localdate().isoformat()
        active_entities = {e["id"] for e in entities if e["is_active"]}
        active_projects = {p["id"] for p in projects if p["status"] == "active" and p["entity"] in active_entities}
        active_users = {u["id"] for u in users if u["is_active"]}
        active_assignments = [a for a in assignments if not a["is_revoked"] and a["user"] in active_users
                              and a["entity"] in active_entities and a["valid_from"] <= today
                              and (not a["valid_to"] or a["valid_to"] >= today)]
        required_profile = {"name": "Company name", "email": "Work email", "phone": "Phone",
                            "address": "Registered address", "city": "City", "state": "State",
                            "pincode": "Postal code", "country": "Country", "timezone": "Timezone"}
        missing = [label for field, label in required_profile.items() if not getattr(org, field)]
        uncovered = [p["name"] for p in projects if p["id"] in active_projects
                     and not any(s["project"] == p["id"] and s["is_active"] for s in sites)]
        steps = [
            {"key": "profile", "name": "Company profile", "complete": not missing, "missing": missing},
            {"key": "entities", "name": "Legal entities", "complete": bool(active_entities), "missing": [] if active_entities else ["An active legal entity"]},
            {"key": "projects", "name": "Projects", "complete": bool(active_projects), "missing": [] if active_projects else ["An active project"]},
            {"key": "sites", "name": "Sites", "complete": bool(active_projects) and not uncovered,
             "missing": uncovered if active_projects else ["Create an active project first"]},
            {"key": "access", "name": "People & access", "complete": bool(active_assignments), "missing": [] if active_assignments else ["An active user with a current role assignment"]},
        ]
        sequences = NumberSequence.objects.filter(entity__org=request.user.org, entity_id__in=self.entities).select_related("entity").order_by("entity__code", "doc_type", "fiscal_year")
        history = AuditEvent.objects.filter(org_id=request.user.org_id, action__startswith="settings.").filter(
            Q(entity_id__in=self.entities) | Q(entity_id__isnull=True)).select_related("actor").order_by("-at")[:20]
        return Response({"organisation": profile, "entities": entities, "projects": projects, "sites": sites,
                         "users": users, "assignments": assignments, "steps": steps,
                         "progress": round(sum(step["complete"] for step in steps) / len(steps) * 100),
                         "permissions": {"createEntity": self.super_admin, "editProfile": self.super_admin},
                         "numbering": [{"id": s.pk, "entity": s.entity.name, "code": s.entity.code, "documentType": s.doc_type,
                                        "financialYear": s.fiscal_year, "lastIssued": s.last_value} for s in sequences],
                         "history": [{"id": h.pk, "at": h.at, "action": h.action, "type": h.object_type,
                                      "actor": h.actor.get_full_name() or h.actor.username if h.actor else "System",
                                      "version": h.object_version, "reason": h.reason} for h in history]})

    def form_schema(self, request, kind=None):  # not `schema`: that name is DRF's view.schema (OpenAPI generator)
        self.setup_access(kind)
        if kind not in SCHEMAS: return Response({"fields": {}, "readOnly": True})
        fields = {}
        for key, field in SCHEMAS[kind]().fields.items():
            meta = {"required": field.required, "hasDefault": field.default is not serializers.empty,
                    "allowBlank": getattr(field, "allow_blank", False), "allowNull": getattr(field, "allow_null", False),
                    "type": "email" if isinstance(field, serializers.EmailField) else "url" if isinstance(field, serializers.URLField) else "date" if isinstance(field, serializers.DateField) else "number" if isinstance(field, (serializers.IntegerField, serializers.DecimalField)) else "text"}
            for attr in ("max_length", "min_length", "min_value", "max_value", "decimal_places"):
                value = getattr(field, attr, None)
                if value is not None: meta[attr] = float(value) if isinstance(value, Decimal) else value
            for validator in field.validators:
                if isinstance(validator, RegexValidator): meta["pattern"] = validator.regex.pattern
            fields[key] = meta
        return Response({"fields": fields, "readOnly": False})

    def retrieve(self, request, pk=None, kind=None):
        self.setup_access(kind)
        return Response(self.out(self.get_obj(pk)))

    def list(self, request, kind=None):
        self.setup_access(kind)
        qs = self.qs()
        q = request.query_params.get("q", "").strip()
        if q:
            if kind == "users": qs = qs.filter(Q(username__icontains=q) | Q(email__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q))
            elif kind in {"entities", "projects", "sites", "organisation", "roles"}: qs = qs.filter(Q(name__icontains=q) | Q(code__icontains=q))
        return Response({"items": [self.out(o) for o in qs], "nextCursor": None,
                         "permissions": {"create": kind not in {"roles", "organisation"} and (kind != "entities" or self.super_admin) and (not self.hr_only or kind == "users"),
                                         "edit": kind != "roles" and (kind != "organisation" or self.super_admin) and (not self.hr_only or kind == "users")}})

    def validated(self, request, obj=None):
        raw = dict(request.data)
        expected = raw.pop("expectedVersion", None)
        if obj: check_version(obj, expected)
        unknown = set(raw) - set(SCHEMAS[self.kind]().fields)
        if unknown: raise DomainError("Unrecognised fields", field_errors={k: ["Not writable"] for k in unknown})
        s = SCHEMAS[self.kind](data=raw, partial=obj is not None)
        s.is_valid(raise_exception=True)
        data = dict(s.validated_data)
        if "extra_modules" in data and getattr(self, "hr_only", False) and list(data["extra_modules"]) != list(getattr(obj, "extra_modules", []) or []):
            raise Forbidden("Extra module access is given by an organisation administrator.")
        # Validate the complete candidate, including existing values for PATCH.
        def value(key, default=None): return data.get(key, getattr(obj, key, default) if obj else default)
        k = self.kind
        if k == "organisation" and not self.super_admin: raise Forbidden("Only the corporate administrator can change organisation details.")
        if k == "entities":
            if obj is None and not self.super_admin: raise Forbidden("Only the corporate administrator can create legal entities.")
            if obj and any(field in data and data[field] != getattr(obj, field) for field in ["code", "base_currency"]):
                raise DomainError("Entity code and base currency are fixed after creation.")
        if k == "projects":
            eid = data.pop("entity", getattr(obj, "entity_id", None))
            entity = LegalEntity.objects.select_for_update().filter(pk=eid, org=request.user.org, is_active=True).first()
            if not entity or entity.pk not in self.entities: raise Http404
            if obj and entity.pk != obj.entity_id: raise DomainError("A project cannot be moved to another entity.")
            # PL-01: lifecycle (activate after setup review, close after open-item review) is owned by Project Master.
            if "status" in data and data["status"] != (obj.status if obj else "draft"):
                raise DomainError("Use Project Master to activate or close a project.", code="USE_PROJECT_LIFECYCLE", status=409)
            data["entity"] = entity
            start, end = value("start_date"), value("end_date")
            if start and end and end < start: raise DomainError("End date cannot precede start date.")
        if k == "sites":
            pid = data.pop("project", getattr(obj, "project_id", None))
            project = Project.objects.filter(pk=pid, org=request.user.org, entity_id__in=self.entities).first()
            if not project: raise Http404
            if project.status == "closed": raise DomainError("Choose an open project.", field_errors={"project": ["Project is closed"]})
            if obj and project.pk != obj.project_id: raise DomainError("A site cannot be moved to another project.")
            data["project"] = project
            if (value("latitude") is None) != (value("longitude") is None):
                raise DomainError("Provide both latitude and longitude.", field_errors={"latitude": ["Provide both coordinates"], "longitude": ["Provide both coordinates"]})
        if k == "users":
            if obj: self.can_manage_user(obj)
            email = value("email", "").strip().lower()
            if User.objects.filter(email__iexact=email).exclude(pk=getattr(obj, "pk", None)).exists(): raise DomainError("Email is already in use.", field_errors={"email": ["Already in use"]})
            data["email"] = email
            if obj and "username" in data and data["username"] != obj.username: raise DomainError("Username cannot be changed.")
            if obj and obj.pk == request.user.pk and data.get("is_active") is False: raise DomainError("You cannot deactivate your own account.")
            if obj and "initialPassword" in data: raise DomainError("Use password recovery to change an existing password.")
            password = data.pop("initialPassword", None)
            if password:
                candidate = obj or User(username=data.get("username", ""), email=email, first_name=data.get("first_name", ""), last_name=data.get("last_name", ""))
                password_validation.validate_password(password, candidate)
                data["password"] = password
            elif not obj: data["password"] = None
        if k == "assignments":
            uid = data.pop("user", getattr(obj, "user_id", None))
            eid = data.pop("entity", getattr(obj, "entity_id", None))
            user = User.objects.filter(pk=uid, org=request.user.org, is_active=True).first()
            entity = LegalEntity.objects.select_for_update().filter(pk=eid, org=request.user.org, is_active=True).first()
            if not user or not entity or entity.pk not in self.entities: raise Http404
            self.can_manage_user(user)
            role = value("role")
            if not self.super_admin and role.code in {"SUPER_ADMIN", "ORG_ADMIN"}: raise Forbidden("Only a corporate administrator can grant administrator roles.")
            if role.is_external and not user.party_id: raise DomainError("External accounts require a verified party binding before assigning a role.")
            if obj and (user.pk != obj.user_id or entity.pk != obj.entity_id): raise DomainError("Revoke this assignment and create a new one to change its user or entity.")
            if obj and role.pk != obj.role_id and obj.role_id in {"SUPER_ADMIN", "ORG_ADMIN"} and not self.super_admin: raise Forbidden("Only a corporate administrator can change an administrator role.")
            if obj and obj.is_revoked: raise DomainError("Revoked assignments cannot be edited.", code="NOT_EDITABLE", status=409)
            if obj and obj.user_id == request.user.pk: raise Forbidden("Another administrator must change your own authority.")
            all_projects = value("all_projects", False)
            projects = data.pop("projects", list(obj.projects.values_list("pk", flat=True)) if obj else [])
            sites = data.pop("sites", list(obj.sites.values_list("pk", flat=True)) if obj else [])
            ps = list(Project.objects.filter(pk__in=projects, org=request.user.org, entity=entity))
            ss = list(Site.objects.filter(pk__in=sites, project__org=request.user.org, project__entity=entity))
            if len(ps) != len(set(projects)) or len(ss) != len(set(sites)): raise DomainError("Projects and sites must belong to the selected entity.")
            if all_projects and (ps or ss): raise DomainError("For all-project access, clear the explicit project/site selections.")
            if not all_projects and not ps: raise DomainError("Select at least one project or enable all-project access.", field_errors={"projects": ["Select at least one project"]})
            if ss and any(site.project_id not in {p.pk for p in ps} for site in ss): raise DomainError("Every selected site must belong to a selected project.")
            data.update(user=user, entity=entity, projects=ps, sites=ss)
            if value("valid_to") and value("valid_to") < value("valid_from", timezone.localdate()): raise DomainError("Assignment end date cannot precede start date.", field_errors={"valid_to": ["Must be on or after start date"]})
            if RoleAssignment.objects.filter(user=user, role=role, entity=entity, is_revoked=False).exclude(pk=getattr(obj, "pk", None)).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=value("valid_from", timezone.localdate()))).filter(valid_from__lte=value("valid_to") or date.max).exists():
                raise DomainError("This role already has an overlapping assignment for the user and entity.", code="DUPLICATE_ASSIGNMENT", status=409)
        if k == "delegations":
            aid = data.pop("assignment", getattr(obj, "assignment_id", None))
            assignment = RoleAssignment.objects.filter(pk=aid, org=request.user.org, entity_id__in=self.entities, is_revoked=False).first()
            delegate = User.objects.filter(pk=data.pop("delegate", getattr(obj, "delegate_id", None)), org=request.user.org, is_active=True).first()
            if not assignment or not delegate: raise Http404
            self.can_manage_user(delegate)
            if assignment.role_id in {"SUPER_ADMIN", "ORG_ADMIN"}: raise DomainError("Administrator roles cannot be delegated.")
            if delegate.party_id or delegate.assignments.filter(is_revoked=False, role__is_external=True).exists(): raise DomainError("External accounts cannot receive internal delegated authority.")
            if delegate.pk == assignment.user_id: raise DomainError("A user cannot delegate authority to themselves.")
            if obj and obj.is_revoked: raise DomainError("Revoked delegations cannot be edited.", code="NOT_EDITABLE", status=409)
            if obj and (assignment.pk != obj.assignment_id or delegate.pk != obj.delegate_id): raise DomainError("Revoke and recreate to change the assignment or delegate.")
            start, end = value("valid_from"), value("valid_to")
            if end < start or start < assignment.valid_from or (assignment.valid_to and end > assignment.valid_to): raise DomainError("Delegation dates must fall within the original assignment dates.")
            ceiling = value("amount_ceiling")
            if assignment.amount_ceiling is not None and (ceiling is None or ceiling > assignment.amount_ceiling): raise DomainError("Delegation must stay within the original amount ceiling.")
            data.update(assignment=assignment, original=assignment.user, delegate=delegate)
        return data

    def record_write(self, obj, operation):
        if not hasattr(obj, "org_id"): obj.org_id = self.request.user.org_id
        if self.kind == "sites": obj.entity_id = obj.project.entity_id
        if self.kind == "delegations": obj.entity_id = obj.assignment.entity_id
        audit(f"settings.{operation}", obj, actor=self.request.user, role="SUPER_ADMIN" if self.super_admin else "ORG_ADMIN")
        emit("settings.changed", f"settings:{obj._meta.label_lower}:{obj.pk}:{obj.version}",
             {"type": obj._meta.label_lower, "id": str(obj.pk), "version": obj.version})

    @idempotent
    @transaction.atomic
    def create(self, request, kind=None):
        self.setup_access(kind)
        if kind in {"roles", "organisation"}: raise Forbidden("This catalogue is not created through this endpoint.")
        data = self.validated(request)
        projects, sites = data.pop("projects", None), data.pop("sites", None)
        password = data.pop("password", None)
        if kind in {"entities", "projects", "users", "assignments"}: data["org"] = request.user.org
        if kind == "assignments": data["granted_by"] = request.user
        obj = MODELS[kind](**data)
        if kind == "users":
            if password:
                obj.set_password(password); obj.must_change_password = True
            else:
                obj.set_unusable_password()
        obj.save()  # no password given → the screen asks for a temporary password next (kept out of the idempotency replay store)
        if projects is not None: obj.projects.set(projects)
        if sites is not None: obj.sites.set(sites)
        if kind == "assignments" and obj.role.is_privileged:
            User.objects.filter(pk=obj.user_id).update(security_version=F("security_version") + 1, version=F("version") + 1)
            TrustedDevice.objects.filter(user_id=obj.user_id).delete()
        self.record_write(obj, "create")
        return Response(self.out(obj), status=201)

    @transaction.atomic
    def temporary_password(self, request, pk=None, kind=None):
        """⭐ POST settings/users/<id>/temporary-password — new one-time password shown once to the administrator."""
        self.setup_access(kind)
        if kind != "users": raise Http404
        obj = self.get_obj(pk, lock=True)
        self.can_manage_user(obj)
        if obj.pk == request.user.pk: raise DomainError("Use My profile → Change password for your own account.")
        if not obj.is_active: raise DomainError("Activate the account first.")
        from . import temp_password as tp
        return Response(tp.issue(obj, request.user, "reset by administrator"))

    @transaction.atomic
    def partial_update(self, request, pk=None, kind=None):
        self.setup_access(kind)
        if kind == "roles": raise Forbidden("Role templates are read-only. Manage scoped assignments instead.")
        obj = self.get_obj(pk, lock=True)
        if kind == "users": self.can_manage_user(obj)
        data = self.validated(request, obj)
        if kind == "assignments" and data.get("role") and data["role"].pk != obj.role_id: return self.change_role(obj, data)
        email_changed = kind == "users" and data.get("email", obj.email) != obj.email
        projects, sites = data.pop("projects", None), data.pop("sites", None)
        for key, value in data.items(): setattr(obj, key, value)
        obj.version += 1
        obj.save()
        if projects is not None: obj.projects.set(projects)
        if sites is not None: obj.sites.set(sites)
        if kind == "users" and (not obj.is_active or email_changed):
            User.objects.filter(pk=obj.pk).update(security_version=F("security_version") + 1)
            # Identity changes revoke existing refresh sessions and trusted-device grants.
            for token in OutstandingToken.objects.filter(user=obj): BlacklistedToken.objects.get_or_create(token=token)
            TrustedDevice.objects.filter(user=obj).delete()
            OtpChallenge.objects.filter(user=obj, consumed_at__isnull=True).update(consumed_at=timezone.now())
        self.record_write(obj, "update")
        return Response(self.out(obj))

    def change_role(self, old, data):
        """Role change keeps history: the old assignment is revoked and a new one starts today with the same scope."""
        request = self.request
        projects, sites = data.pop("projects", None), data.pop("sites", None)
        new_role = data["role"]
        old.is_revoked = True; old.version += 1; old.save()
        old.org_id = request.user.org_id
        audit("settings.revoke", old, actor=request.user, reason=f"Role changed to {new_role.name}", role="SUPER_ADMIN" if self.super_admin else "ORG_ADMIN")
        Delegation.objects.filter(assignment=old, is_revoked=False).update(is_revoked=True, version=F("version") + 1)
        fields = {k: getattr(old, k) for k in ("user", "entity", "all_projects", "valid_from", "valid_to", "amount_ceiling")}
        fields.update({k: v for k, v in data.items() if k in fields or k == "role"})
        fields["valid_from"] = max(fields["valid_from"] or timezone.localdate(), timezone.localdate())
        if fields["valid_to"] and fields["valid_to"] < fields["valid_from"]: raise DomainError("This assignment has already ended; create a new one instead.")
        new = RoleAssignment.objects.create(org=request.user.org, granted_by=request.user, **fields)
        new.projects.set(projects if projects is not None else old.projects.all())
        new.sites.set(sites if sites is not None else old.sites.all())
        if new_role.is_privileged or old.role.is_privileged:
            User.objects.filter(pk=new.user_id).update(security_version=F("security_version") + 1, version=F("version") + 1)
            TrustedDevice.objects.filter(user_id=new.user_id).delete()
        self.record_write(new, "create")
        return Response(self.out(new))

    @transaction.atomic
    def revoke(self, request, pk=None, kind=None):
        self.setup_access(kind)
        if kind not in {"assignments", "delegations"}: raise Http404
        obj = self.get_obj(pk, lock=True)
        check_version(obj, request.data.get("expectedVersion"))
        reason = str(request.data.get("reason", "")).strip()
        if not reason: raise DomainError("A revocation reason is required.", field_errors={"reason": ["Required"]})
        if kind == "assignments":
            self.can_manage_user(obj.user)
            if obj.user_id == request.user.pk: raise Forbidden("Another administrator must revoke your authority.")
            if obj.role_id in {"SUPER_ADMIN", "ORG_ADMIN"} and not self.super_admin: raise Forbidden("Only a corporate administrator can revoke administrator roles.")
        obj.is_revoked = True; obj.version += 1; obj.save()
        obj.org_id = request.user.org_id
        if kind == "delegations": obj.entity_id = obj.assignment.entity_id
        audit("settings.revoke", obj, actor=request.user, reason=reason, role="SUPER_ADMIN" if self.super_admin else "ORG_ADMIN")
        emit("settings.changed", f"settings:{obj._meta.label_lower}:{obj.pk}:{obj.version}", {"id": str(obj.pk), "version": obj.version})
        return Response(self.out(obj))

    @transaction.atomic
    def destroy(self, request, pk=None, kind=None):
        self.setup_access(kind)
        if kind in {"assignments", "delegations"}: return self.revoke(request, pk=pk, kind=kind)
        if kind not in {"users", "entities", "projects", "sites"}: raise Forbidden("This record cannot be deleted.")
        obj = self.get_obj(pk, lock=True)
        check_version(obj, request.data.get("expectedVersion"))
        reason = str(request.data.get("reason", "")).strip()
        if not reason: raise DomainError("A deletion reason is required.", field_errors={"reason": ["Required"]})
        if kind == "users":
            if self.hr_only: raise Forbidden("Deleting a user needs an organisation admin.")
            self.can_manage_user(obj)
            if obj.pk == request.user.pk: raise DomainError("You cannot delete your own account.")
            obj.is_active = False
            obj.security_version += 1
            for token in OutstandingToken.objects.filter(user=obj): BlacklistedToken.objects.get_or_create(token=token)
            TrustedDevice.objects.filter(user=obj).delete()
            OtpChallenge.objects.filter(user=obj, consumed_at__isnull=True).update(consumed_at=timezone.now())
        elif kind == "projects": obj.status = "closed"
        else:
            if kind == "entities" and not RoleAssignment.objects.filter(RoleAssignment.active_q(), user=request.user, entity__is_active=True, role_id__in=["SUPER_ADMIN", "ORG_ADMIN"]).exclude(entity=obj).exists():
                raise DomainError("Keep an active administrator assignment in another entity before deactivating this entity.")
            obj.is_active = False
        obj.version += 1
        obj.save()
        if kind == "users":
            removed = purge_user(obj)
            audit("settings.delete", obj, actor=request.user, reason=reason, role="SUPER_ADMIN" if self.super_admin else "ORG_ADMIN",
                  data={"username": obj.username, "deleted": removed}, object_type="iam.user", object_id=str(pk))
            emit("settings.changed", f"settings:iam.user:{pk}:{obj.version}", {"id": str(pk), "version": obj.version, "removed": True})
            # deleted = gone for good; otherwise deactivated and kept only because the audit trail / records name this person
            return Response({"id": str(pk), "deleted": removed, "deactivated": not removed})
        if not hasattr(obj, "org_id"): obj.org_id = request.user.org_id
        if kind == "sites": obj.entity_id = obj.project.entity_id
        audit("settings.delete", obj, actor=request.user, reason=reason, role="SUPER_ADMIN" if self.super_admin else "ORG_ADMIN")
        emit("settings.changed", f"settings:{obj._meta.label_lower}:{obj.pk}:{obj.version}", {"id": str(obj.pk), "version": obj.version, "removed": True})
        return Response(self.out(obj))


def purge_user(u):
    """Hard-delete a login that never acted in the system; returns False (keep it deactivated) when audit events or records point to it."""
    from django.db import IntegrityError
    from django.db.models.deletion import ProtectedError
    sid = transaction.savepoint()
    try:
        from hr.models import Employee
        Employee.objects.filter(user=u).update(user=None)
        Delegation.objects.filter(Q(original=u) | Q(delegate=u)).delete()
        RoleAssignment.objects.filter(user=u).delete()
        OutstandingToken.objects.filter(user=u).delete()
        u.delete()
        transaction.savepoint_commit(sid)
        return True
    except (ProtectedError, IntegrityError):
        transaction.savepoint_rollback(sid)
        return False
