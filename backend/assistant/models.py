"""AI-03 / AI-05: assistant drafts (never ERP records until a person saves them on the review screen) and the tool-call log."""
import uuid

from django.conf import settings
from django.db import models


class AssistantDraft(models.Model):
    """prepare_draft() output. Holds field suggestions + validation; the ERP form loads it through a short-lived review link."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org_id = models.UUIDField(db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    type = models.CharField(max_length=40)
    project_id = models.UUIDField(null=True, blank=True)
    site_id = models.UUIDField(null=True, blank=True)
    fields = models.JSONField(default=dict)       # normalised values the form will prefill
    provenance = models.JSONField(default=dict)   # field → where the value came from (user text / catalogue match / default)
    errors = models.JSONField(default=list)       # [{field, code, message}]
    evidence_ids = models.JSONField(default=list)  # uploaded file ids (photos, quotes) the user referenced
    version = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=20, default='open')  # open → used (ERP record saved) / expired
    record_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class ToolCall(models.Model):
    """AI-05: tool id, actor, record ids, outcome, latency and trace id; arguments are masked."""
    id = models.BigAutoField(primary_key=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    org_id = models.UUIDField(null=True, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    tool = models.CharField(max_length=60, db_index=True)
    args = models.JSONField(default=dict)
    record_ids = models.JSONField(default=list)
    outcome = models.CharField(max_length=20)  # ok / empty / denied / invalid / error
    latency_ms = models.PositiveIntegerField(default=0)
    trace_id = models.CharField(max_length=64, blank=True)
    provider = models.CharField(max_length=20, blank=True)
