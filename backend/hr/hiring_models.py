"""Hiring after the interview: letter templates per role, and background-verification (BGV) items the candidate uploads
through a personal link before joining."""
import uuid

from django.conf import settings
from django.db import models


class LetterTemplate(models.Model):
    """Offer or joining letter text. The most specific active template wins: designation, then department, then any."""
    KINDS = ['offer', 'joining']
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    kind = models.CharField(max_length=10, default='offer')
    name = models.CharField(max_length=120)
    department = models.CharField(max_length=30, blank=True)  # blank = any department
    designation = models.CharField(max_length=120, blank=True)  # blank = any; matched when the offered designation contains it
    body = models.TextField()
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['kind', 'name']


class BgvItem(models.Model):
    """One document the candidate uploads, or one check HR records (education, previous employer, address, police)."""
    candidate = models.ForeignKey('hr.Candidate', on_delete=models.CASCADE, related_name='bgv_items')
    code = models.CharField(max_length=30)
    label = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, default='document')  # document · check
    required = models.BooleanField(default=True)
    status = models.CharField(max_length=10, default='pending')  # pending · submitted · verified · rejected (checks: pending · verified · rejected)
    file = models.ForeignKey('files.FileObject', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    note = models.CharField(max_length=500, blank=True)
    uploaded_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    sort = models.PositiveSmallIntegerField(default=50)

    class Meta:
        ordering = ['kind', 'sort', 'id']
        constraints = [models.UniqueConstraint(fields=['candidate', 'code'], name='unique_bgv_item')]
