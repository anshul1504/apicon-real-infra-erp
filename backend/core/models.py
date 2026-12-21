"""Organisation structure and the common transaction envelope (ORG-01, DATA-01, WF-03, AUTO-04, NFR-03)."""
import uuid

from django.conf import settings
from django.db import models


class TimeStamped(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Organisation(TimeStamped):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=200)

    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=25, blank=True)
    website = models.URLField(blank=True)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    pincode = models.CharField(max_length=12, blank=True)
    country = models.CharField(max_length=2, default="IN")
    pan = models.CharField(max_length=10, blank=True)
    registration_number = models.CharField(max_length=50, blank=True)
    financial_year_start_month = models.PositiveSmallIntegerField(default=4)
    timezone = models.CharField(max_length=50, default="Asia/Kolkata")
    company_profile_url = models.URLField(blank=True)

    def __str__(self):
        return self.name


class LegalEntity(TimeStamped):
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT, related_name="entities")
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=200)
    gstin = models.CharField(max_length=15, blank=True)
    pan = models.CharField(max_length=10, blank=True)
    cin = models.CharField(max_length=21, blank=True)
    address = models.TextField(blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=25, blank=True)
    legal_type = models.CharField(max_length=30, blank=True)
    registration_number = models.CharField(max_length=50, blank=True)
    website = models.URLField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    pincode = models.CharField(max_length=12, blank=True)
    country = models.CharField(max_length=2, default='IN')
    base_currency = models.CharField(max_length=3, default="INR")
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = [("org", "code")]
        verbose_name_plural = "legal entities"

    def __str__(self):
        return f"{self.code} — {self.name}"


class Project(TimeStamped):
    """PL-01 base. Extended in Phase C (client, calendar, team)."""

    class Status(models.TextChoices):
        DRAFT = "draft"
        ACTIVE = "active"
        CLOSED = "closed"

    org = models.ForeignKey(Organisation, on_delete=models.PROTECT, related_name="projects")
    entity = models.ForeignKey(LegalEntity, on_delete=models.PROTECT, related_name="projects")
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=200)
    client_name = models.CharField(max_length=200, blank=True)
    timezone = models.CharField(max_length=50, default="Asia/Kolkata")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)

    class Meta:
        unique_together = [("entity", "code")]  # PL-01: unique legal-entity code

    def __str__(self):
        return f"{self.code} — {self.name}"


class Site(TimeStamped):
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="sites")
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=200)
    address = models.TextField(blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    geofence_m = models.PositiveIntegerField(default=300)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = [("project", "code")]

    def __str__(self):
        return f"{self.project.code}/{self.code}"


class Envelope(TimeStamped):
    """DATA-01 common envelope for every business transaction."""

    org = models.ForeignKey(Organisation, on_delete=models.PROTECT, related_name="+")
    entity = models.ForeignKey(LegalEntity, on_delete=models.PROTECT, related_name="+")
    project = models.ForeignKey(Project, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    site = models.ForeignKey(Site, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    document_no = models.CharField(max_length=40, blank=True, db_index=True)
    status = models.CharField(max_length=30, default="draft", db_index=True)
    version = models.PositiveIntegerField(default=1)
    effective_date = models.DateField(null=True, blank=True)
    supersedes = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    # Subclasses set these.
    DOC_TYPE = ""  # e.g. "MR"
    RESOURCE = ""  # RBAC resource key, e.g. "material_request"

    class Meta:
        abstract = True
        indexes = [models.Index(fields=["entity", "status"]), models.Index(fields=["project", "status"])]


class AuditEvent(models.Model):
    """NFR-03 append-only business audit log."""

    id = models.BigAutoField(primary_key=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    org_id = models.UUIDField(null=True)
    entity_id = models.UUIDField(null=True, db_index=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    effective_role = models.CharField(max_length=40, blank=True)
    on_behalf_of = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    action = models.CharField(max_length=40)
    object_type = models.CharField(max_length=60, db_index=True)
    object_id = models.CharField(max_length=64, db_index=True)
    object_version = models.PositiveIntegerField(null=True)
    reason = models.TextField(blank=True)
    data = models.JSONField(default=dict, blank=True)
    trace_id = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["-at"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise RuntimeError("AuditEvent is append-only")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("AuditEvent is append-only")


class OutboxEvent(models.Model):
    """WF-03 transactional outbox: written in the same transaction as the domain change."""

    id = models.BigAutoField(primary_key=True)
    source_event_id = models.CharField(max_length=120, unique=True)
    topic = models.CharField(max_length=80, db_index=True)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True, db_index=True)
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.TextField(blank=True)
    dead = models.BooleanField(default=False)  # visible retry queue after repeated failures


class IdempotencyRecord(models.Model):
    """WF-03 / API-03: same key + same payload → same result; changed payload → 409."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    key = models.CharField(max_length=120)
    scope = models.CharField(max_length=200)  # METHOD + path
    request_hash = models.CharField(max_length=64)
    response_status = models.PositiveSmallIntegerField(null=True)
    response_body = models.JSONField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "key")]


class NumberSequence(models.Model):
    """AUTO-04 server numbering partitioned by entity, doc type and financial year."""

    entity = models.ForeignKey(LegalEntity, on_delete=models.CASCADE)
    doc_type = models.CharField(max_length=10)
    fiscal_year = models.CharField(max_length=9)  # "2026-27"
    last_value = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = [("entity", "doc_type", "fiscal_year")]


class NumberingRule(TimeStamped):
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    entity = models.ForeignKey(LegalEntity, on_delete=models.PROTECT)
    doc_type = models.CharField(max_length=10)
    prefix = models.CharField(max_length=20)
    padding = models.PositiveSmallIntegerField(default=5)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = [('entity','doc_type')]


class MobileAppConfig(TimeStamped):
    """Server-driven control of the BridgeLink Android app (admin → Settings → Mobile app). One row per organisation."""

    org = models.OneToOneField(Organisation, on_delete=models.CASCADE, related_name="mobile_app")
    min_version_code = models.PositiveIntegerField(default=1)      # below this the app must update (blocked)
    latest_version_code = models.PositiveIntegerField(default=1)   # below this the app shows an "update available" note
    update_url = models.URLField(blank=True)
    update_message = models.CharField(max_length=300, blank=True)
    maintenance = models.BooleanField(default=False)               # admins still get in
    maintenance_message = models.CharField(max_length=300, blank=True)
    announcement = models.CharField(max_length=300, blank=True)
    announcement_tone = models.CharField(max_length=10, default="info")  # info | warning | danger
    announcement_until = models.DateTimeField(null=True, blank=True)
    features = models.JSONField(default=dict)        # {askSpan, qrScan, tasks, modules, phoneApprovals, search}: missing = on
    quick_actions = models.JSONField(default=list)   # ordered catalogue keys; empty = default set
    hidden_modules = models.JSONField(default=list)  # mobile module keys hidden in the app (server refuses them too)
    blocked_roles = models.JSONField(default=list)   # role codes that may not use the app (web still works)
    support_phone = models.CharField(max_length=25, blank=True)
    support_email = models.EmailField(blank=True)
    updated_by = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
