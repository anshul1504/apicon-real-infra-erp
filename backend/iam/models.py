"""Identity, roles, scoped assignments and delegation (ORG-01..03, RBAC-01..03)."""
import uuid

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from core.models import LegalEntity, Organisation, Project, Site


class User(AbstractUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT, null=True, blank=True, related_name="users")
    version = models.PositiveIntegerField(default=1)
    security_version = models.PositiveIntegerField(default=1)
    avatar = models.FileField(upload_to="avatars/", max_length=300, blank=True)
    signature = models.FileField(upload_to="signatures/", max_length=300, blank=True)  # printed when this person signs a PO
    job_title = models.CharField(max_length=120, blank=True)
    bio = models.CharField(max_length=500, blank=True)
    mobile = models.CharField(max_length=15, blank=True)
    preferred_language = models.CharField(max_length=5, default="en")
    mfa_required = models.BooleanField(default=False)
    # Party binding for external principals (VENDOR_EXTERNAL / CONTRACTOR_EXTERNAL / CLIENT_EXTERNAL)
    party_type = models.CharField(max_length=20, blank=True)
    party_id = models.UUIDField(null=True, blank=True)
    # ⭐ temporary password given by an administrator / HR (no mail needed): must be changed at first sign-in, expires
    # ⭐ modules given on request beyond the designation's (admin only): ["accounts", "plant", …]
    extra_modules = models.JSONField(default=list, blank=True)
    # Client-approved exception to maker-checker: resources where this person may approve what they made (audited each time).
    self_approval_resources = models.JSONField(default=list, blank=True)
    must_change_password = models.BooleanField(default=False)
    temp_password_expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(Lower("email"), condition=~Q(email=""), name="uniq_user_email_ci")]

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)


class Role(models.Model):
    code = models.CharField(max_length=40, primary_key=True)
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    is_privileged = models.BooleanField(default=False)  # requires MFA + audited grant (ORG-03)
    is_external = models.BooleanField(default=False)

    def __str__(self):
        return self.code


class RoleGrant(models.Model):
    """RBAC-01 grant: (resource, action, scope predicate, field policy). Unlisted actions are denied."""

    class Scope(models.TextChoices):
        ENTITY = "entity"  # any record in assigned entity
        PROJECT = "project"  # records in assigned projects/sites
        OWN = "own"  # records the user created
        SELF = "self"  # the user's own employee/party record
        PARTY = "party"  # records shared with the user's external party

    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="grants")
    resource = models.CharField(max_length=60)
    action = models.CharField(max_length=30)
    scope = models.CharField(max_length=10, choices=Scope.choices, default=Scope.PROJECT)
    masked_fields = models.JSONField(default=list, blank=True)

    class Meta:
        unique_together = [("role", "resource", "action")]


class RoleAssignment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="assignments")
    role = models.ForeignKey(Role, on_delete=models.PROTECT)
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    entity = models.ForeignKey(LegalEntity, on_delete=models.PROTECT)
    all_projects = models.BooleanField(default=False)
    projects = models.ManyToManyField(Project, blank=True)
    sites = models.ManyToManyField(Site, blank=True)  # empty = all sites of the included projects
    valid_from = models.DateField(default=timezone.localdate)
    valid_to = models.DateField(null=True, blank=True)
    amount_ceiling = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    is_revoked = models.BooleanField(default=False)
    granted_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    @staticmethod
    def active_q(on=None):
        on = on or timezone.localdate()
        return Q(is_revoked=False, valid_from__lte=on) & (Q(valid_to__isnull=True) | Q(valid_to__gte=on))


class Delegation(models.Model):
    """RBAC-03: dated transfer of a role's stage authority with bounded amount and scope."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    version = models.PositiveIntegerField(default=1)
    is_revoked = models.BooleanField(default=False)
    original = models.ForeignKey(User, on_delete=models.CASCADE, related_name="delegations_given")
    delegate = models.ForeignKey(User, on_delete=models.CASCADE, related_name="delegations_received")
    assignment = models.ForeignKey(RoleAssignment, on_delete=models.CASCADE)
    valid_from = models.DateField()
    valid_to = models.DateField()
    amount_ceiling = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class OtpChallenge(models.Model):
    """Email OTP challenge for sign-in (2-step) and password reset. Code stored only as HMAC hash."""

    class Purpose(models.TextChoices):
        LOGIN = "login"
        RESET = "reset"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True, related_name="otp_challenges")
    email = models.EmailField()  # as entered (for unknown-account decoys on reset)
    purpose = models.CharField(max_length=10, choices=Purpose.choices)
    code_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=5)
    resend_count = models.PositiveSmallIntegerField(default=0)
    last_sent_at = models.DateTimeField()
    verified_at = models.DateTimeField(null=True, blank=True)  # reset: OTP verified, password not yet set
    consumed_at = models.DateTimeField(null=True, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    device_hash = models.CharField(max_length=64, blank=True)
    reason = models.CharField(max_length=30, blank=True)  # why OTP was required (password flow)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["email", "created_at"])]


class TrustedDevice(models.Model):
    """Device that completed OTP verification; password sign-ins from it skip OTP until expiry."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="trusted_devices")
    device_hash = models.CharField(max_length=64)
    user_agent = models.CharField(max_length=300, blank=True)
    last_ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)
    expires_at = models.DateTimeField()

    class Meta:
        unique_together = [("user", "device_hash")]


class DesignationProfile(models.Model):
    """⭐ ORG-07 admin's choice of job profile for a designation (overrides the keyword suggestion). designation is stored lower-case."""
    org = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="+")
    designation = models.CharField(max_length=120)
    profile = models.CharField(max_length=40)
    updated_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["org", "designation"], name="one_profile_per_designation")]
