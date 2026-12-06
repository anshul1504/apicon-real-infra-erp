"""Single entry QR (QR-01..07): stable alias, routing profile, scan audit, permission-checked route map."""
import secrets
import uuid

from django.conf import settings
from django.db import models

from core.models import Organisation, Site


def new_code():
    return secrets.token_urlsafe(9)


class QrAlias(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    site = models.ForeignKey(Site, on_delete=models.PROTECT, null=True, blank=True)  # optional site binding
    version = models.PositiveIntegerField(default=1)
    code = models.CharField(max_length=40, unique=True, default=new_code)
    profile = models.CharField(max_length=30, default="default")
    label = models.CharField(max_length=100, blank=True)
    active = models.BooleanField(default=True)
    rotated_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def url(self):
        return f"{settings.QR_PUBLIC_BASE_URL}/q/{self.code}"


class QrScanEvent(models.Model):
    id = models.BigAutoField(primary_key=True)
    alias = models.ForeignKey(QrAlias, on_delete=models.SET_NULL, null=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    outcome = models.CharField(max_length=30)  # landing | actions | unknown | revoked
    client = models.CharField(max_length=20, blank=True)  # web | android
    at = models.DateTimeField(auto_now_add=True)


class QrActionRoute(models.Model):
    """QR-05 route map: action key → route, gated by (resource, action) grant."""

    key = models.CharField(max_length=40, primary_key=True)
    label = models.CharField(max_length=80)
    label_hi = models.CharField(max_length=80, blank=True)
    icon = models.CharField(max_length=30, blank=True)
    web_route = models.CharField(max_length=120)
    android_route = models.CharField(max_length=120, blank=True)
    resource = models.CharField(max_length=60)
    action = models.CharField(max_length=30)
    sort = models.PositiveSmallIntegerField(default=100)
    enabled = models.BooleanField(default=True)


class QrResume(models.Model):
    token_hash = models.CharField(max_length=64, primary_key=True)
    alias = models.ForeignKey(QrAlias, on_delete=models.CASCADE)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
