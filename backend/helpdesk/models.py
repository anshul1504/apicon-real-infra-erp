"""⭐ IT Helpdesk & System Health (IT-01..06): tickets with SLA, access requests through IAM, health telemetry and backups."""
import uuid

from django.conf import settings
from django.db import models

from core.models import Envelope

CATEGORIES = ['bug', 'access', 'data_correction', 'performance', 'hardware_network']
CATEGORY_LABELS = {'bug': 'Bug / error', 'access': 'Access / login', 'data_correction': 'Data correction', 'performance': 'Slow / performance',
                   'hardware_network': 'Hardware / network'}
PRIORITIES = ['low', 'medium', 'high', 'critical']
# priority: (first response hours, resolution hours) — the seed; IT support changes these in SLA settings
DEFAULT_SLA = {'low': (24, 120), 'medium': (8, 48), 'high': (4, 24), 'critical': (1, 8)}
ACTIVE = ['open', 'in_progress']
# laptops, printers, network devices are tracked in the asset register (AS-01 / AS-02); tickets only reference them
IT_ASSET_CATEGORIES = ['computer_it', 'server_network', 'office_equipment']
HEALTH_KINDS = ['server_error', 'slow_request', 'permission_denied', 'auth_failure']


class SlaPolicy(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    priority = models.CharField(max_length=12)
    response_hours = models.PositiveIntegerField()
    resolve_hours = models.PositiveIntegerField()
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['org', 'priority'], name='one_sla_per_priority')]


class Ticket(Envelope):
    DOC_TYPE = 'ITK'
    RESOURCE = 'it_ticket'
    client_draft_id = models.UUIDField(default=uuid.uuid4)
    summary = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=30, default='bug')
    priority = models.CharField(max_length=12, default='medium')
    # IT-01 context captured automatically by the web client
    page_url = models.CharField(max_length=500, blank=True)
    module = models.CharField(max_length=40, blank=True)
    device = models.CharField(max_length=300, blank=True)
    trace_id = models.CharField(max_length=64, blank=True, db_index=True)
    health_event = models.ForeignKey('helpdesk.HealthEvent', on_delete=models.SET_NULL, null=True, blank=True, related_name='tickets')
    asset = models.ForeignKey('assets.Asset', on_delete=models.PROTECT, null=True, blank=True, related_name='it_tickets')
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    watchers = models.JSONField(default=list)
    sla_response_hours = models.PositiveIntegerField(default=8)
    sla_resolve_hours = models.PositiveIntegerField(default=48)
    response_due_at = models.DateTimeField(null=True, blank=True)
    resolve_due_at = models.DateTimeField(null=True, blank=True)
    clock_started_at = models.DateTimeField(null=True, blank=True)  # creation, or the latest reopen
    first_response_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    resolution = models.TextField(blank=True)
    reopen_count = models.PositiveIntegerField(default=0)
    reminders = models.JSONField(default=list)  # overdue reminder keys already queued (one per breach per reopen cycle)
    history = models.JSONField(default=list)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['org', 'created_by', 'client_draft_id'], name='unique_ticket_client_draft')]


class TicketComment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name='comments')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    body = models.TextField()
    internal = models.BooleanField(default=False)  # IT-only work note, hidden from the requester and watchers
    created_at = models.DateTimeField(auto_now_add=True)


class AccessRequest(Envelope):
    DOC_TYPE = 'ACR'
    RESOURCE = 'access_request'
    for_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    role = models.ForeignKey('iam.Role', on_delete=models.PROTECT, related_name='+')
    all_projects = models.BooleanField(default=False)
    projects = models.JSONField(default=list)
    sites = models.JSONField(default=list)
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    justification = models.TextField()
    ticket = models.ForeignKey(Ticket, on_delete=models.SET_NULL, null=True, blank=True, related_name='access_requests')
    assignment = models.ForeignKey('iam.RoleAssignment', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')


class HealthEvent(models.Model):
    """IT-04 / NFR-03 telemetry: only abnormal requests are written (5xx, slow, 401, 403); bodies are never stored."""
    id = models.BigAutoField(primary_key=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    org_id = models.UUIDField(null=True, blank=True, db_index=True)
    kind = models.CharField(max_length=20, db_index=True)
    method = models.CharField(max_length=8)
    path = models.CharField(max_length=300)
    route = models.CharField(max_length=300, blank=True)  # path with ids replaced, for grouping
    status = models.PositiveSmallIntegerField()
    duration_ms = models.PositiveIntegerField(default=0)
    trace_id = models.CharField(max_length=64, blank=True, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    error = models.CharField(max_length=300, blank=True)

    class Meta:
        indexes = [models.Index(fields=['kind', 'at'])]


class BackupRun(models.Model):
    """Recorded by the backup job (`manage.py record_backup`); the dashboard flags a missing or failed nightly backup."""
    id = models.BigAutoField(primary_key=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    status = models.CharField(max_length=10)  # ok | failed
    kind = models.CharField(max_length=20, default='database')
    size_bytes = models.BigIntegerField(null=True, blank=True)
    location = models.CharField(max_length=300, blank=True)
    note = models.CharField(max_length=500, blank=True)
    restore_tested = models.BooleanField(default=False)
