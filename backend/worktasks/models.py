"""Work tasks: a manager / admin assigns a piece of work to a person; the assignee starts and completes it with a
note; the assigner checks it and closes or reopens it. Every step is logged and notified."""
from django.conf import settings
from django.db import models

from core.models import Envelope

PRIORITIES = ["low", "normal", "high", "urgent"]
STATUSES = ["open", "in_progress", "done", "closed", "cancelled"]
ACTIVE = ["open", "in_progress"]


class WorkTask(Envelope):
    DOC_TYPE = "TSK"
    RESOURCE = "work_task"

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="work_tasks")
    priority = models.CharField(max_length=10, default="normal")
    due_at = models.DateTimeField()
    started_at = models.DateTimeField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    link = models.CharField(max_length=300, blank=True)  # optional ERP record the work is about, e.g. /procurement/rfqs/<id>
    link_label = models.CharField(max_length=120, blank=True)

    class Meta(Envelope.Meta):
        ordering = ["due_at"]
        indexes = [models.Index(fields=["assignee", "status"]), models.Index(fields=["created_by", "status"])]


class WorkTaskUpdate(models.Model):
    task = models.ForeignKey(WorkTask, on_delete=models.CASCADE, related_name="updates")
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=20)  # assigned / started / done / reopened / closed / cancelled / reassigned / comment
    note = models.TextField(blank=True)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["at"]
