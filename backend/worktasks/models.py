"""Work tasks: a manager / admin assigns a piece of work to a person; the assignee starts and completes it with a
note; the assigner checks it and closes or reopens it. Every step is logged and notified."""
import uuid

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


class WorkTaskItem(models.Model):
    """Checklist step inside a task (assignee and assigner tick them; progress = ticked / all)."""
    task = models.ForeignKey(WorkTask, on_delete=models.CASCADE, related_name="items")
    text = models.CharField(max_length=200)
    done = models.BooleanField(default=False)
    done_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    done_at = models.DateTimeField(null=True, blank=True)
    position = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "created_at"]


class TodoItem(models.Model):
    """Personal to-do list: private to its owner, no workflow, no notifications except an optional due reminder."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey("core.Organisation", on_delete=models.CASCADE, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="todos")
    text = models.CharField(max_length=300)
    note = models.TextField(blank=True)
    due_date = models.DateField(null=True, blank=True)
    important = models.BooleanField(default=False)
    done = models.BooleanField(default=False)
    done_at = models.DateTimeField(null=True, blank=True)
    position = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["done", "position", "-created_at"]
        indexes = [models.Index(fields=["user", "done"])]
