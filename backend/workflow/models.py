"""Versioned approval templates and materialised routes (WF-01, WF-02)."""
import uuid

from django.conf import settings
from django.db import models

from core.models import Organisation


class ApprovalTemplate(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    doc_type = models.CharField(max_length=10)
    version = models.PositiveIntegerField(default=1)
    revision = models.PositiveIntegerField(default=1)
    name = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("org", "doc_type", "version")]


class ApprovalStage(models.Model):
    """Stages with the same sequence run in parallel; all must approve."""

    template = models.ForeignKey(ApprovalTemplate, on_delete=models.CASCADE, related_name="stages")
    sequence = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=80)
    roles = models.JSONField()  # eligible role codes
    action = models.CharField(max_length=20, default="approve")  # RBAC action checked
    min_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    max_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    sla_hours = models.PositiveIntegerField(default=48)
    separation_of_duties = models.BooleanField(default=True)

    class Meta:
        ordering = ["sequence", "id"]

    def applies(self, amount):
        if amount is None:
            return True
        if self.min_amount is not None and amount < self.min_amount:
            return False
        if self.max_amount is not None and amount > self.max_amount:
            return False
        return True


class WorkflowInstance(models.Model):
    class Status(models.TextChoices):
        IN_REVIEW = "in_review"
        APPROVED = "approved"
        RETURNED = "returned"
        REJECTED = "rejected"
        CANCELLED = "cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    object_type = models.CharField(max_length=60, db_index=True)
    object_id = models.UUIDField(db_index=True)
    resource = models.CharField(max_length=60)
    template = models.ForeignKey(ApprovalTemplate, on_delete=models.PROTECT)
    revision = models.PositiveIntegerField()  # document version at submit
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.IN_REVIEW)
    current_sequence = models.PositiveSmallIntegerField()
    entity_id = models.UUIDField()
    project_id = models.UUIDField(null=True)
    site_id = models.UUIDField(null=True)
    amount = models.DecimalField(max_digits=18, decimal_places=2, null=True)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    submitted_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True)


class WorkflowTask(models.Model):
    class Status(models.TextChoices):
        WAITING = "waiting"  # later sequence, not yet active
        PENDING = "pending"
        APPROVED = "approved"
        RETURNED = "returned"
        REJECTED = "rejected"
        SUPERSEDED = "superseded"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    instance = models.ForeignKey(WorkflowInstance, on_delete=models.CASCADE, related_name="tasks")
    sequence = models.PositiveSmallIntegerField()
    sla_hours = models.PositiveIntegerField(default=48)
    stage_name = models.CharField(max_length=80)
    roles = models.JSONField()
    action = models.CharField(max_length=20, default="approve")
    separation_of_duties = models.BooleanField(default=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.WAITING, db_index=True)
    due_at = models.DateTimeField(null=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    decided_role = models.CharField(max_length=40, blank=True)
    delegated_from = models.UUIDField(null=True)
    decided_at = models.DateTimeField(null=True)
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["sequence", "id"]
