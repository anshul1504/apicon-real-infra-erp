"""Work tasks: a manager / admin assigns a piece of work to a person; the assignee starts and completes it with a
note; the assigner checks it and closes or reopens it. Every step is logged and notified."""
import uuid

from django.conf import settings
from django.db import models

from core.models import Envelope

PRIORITIES = ["low", "normal", "high", "urgent"]
STATUSES = ["open", "in_progress", "done", "closed", "cancelled"]
ACTIVE = ["open", "in_progress"]
# Kind of work, so the dashboard can show where the load sits (govt bridge contractor departments).
CATEGORIES = ["general", "site_execution", "billing", "purchase", "qc", "design", "plant", "hr", "accounts", "compliance", "govt_liaison", "tender", "safety", "other"]
FREQS = ["daily", "weekly", "monthly", "quarterly", "yearly"]
SOURCES = ["manual", "recurring", "meeting", "template", "todo"]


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
    # WT-2: Indian-office way of running work — kind, department, % progress, sub-tasks, date extensions, proof, watchers.
    category = models.CharField(max_length=20, default="general")
    department = models.CharField(max_length=30, blank=True)
    original_due_at = models.DateTimeField(null=True, blank=True)  # first target date; due_at moves only by approved extension
    progress = models.PositiveSmallIntegerField(default=0)
    parent = models.ForeignKey("self", on_delete=models.CASCADE, null=True, blank=True, related_name="subtasks")
    group_key = models.UUIDField(null=True, blank=True, db_index=True)  # same work given to many people in one go
    proof_required = models.BooleanField(default=False)
    recurrence = models.ForeignKey("TaskRecurrence", on_delete=models.SET_NULL, null=True, blank=True, related_name="tasks")
    source = models.CharField(max_length=12, default="manual")
    source_ref = models.CharField(max_length=80, blank=True)
    escalated_level = models.PositiveSmallIntegerField(default=0)
    watchers = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="watched_tasks")
    last_update_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ["due_at"]
        indexes = [models.Index(fields=["assignee", "status"]), models.Index(fields=["created_by", "status"])]


class WorkTaskUpdate(models.Model):
    task = models.ForeignKey(WorkTask, on_delete=models.CASCADE, related_name="updates")
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=20)  # assigned / started / progress / done / reopened / closed / cancelled / reassigned / comment / extension_* / escalated
    note = models.TextField(blank=True)
    progress = models.PositiveSmallIntegerField(null=True, blank=True)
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


class TaskExtension(models.Model):
    """Assignee asks for more time with a reason; the assigner approves (target date moves) or rejects."""
    task = models.ForeignKey(WorkTask, on_delete=models.CASCADE, related_name="extensions")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    from_due = models.DateTimeField()
    to_due = models.DateTimeField()
    reason = models.TextField()
    status = models.CharField(max_length=10, default="pending")  # pending / approved / rejected
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class TaskRecurrence(models.Model):
    """Repeating duty (daily DPR, weekly site review, monthly RA bill, GST / TDS / PF dates, quarterly returns …).
    A task is created for each assignee `lead_days` before every due date."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey("core.Organisation", on_delete=models.CASCADE, related_name="+")
    entity = models.ForeignKey("core.LegalEntity", on_delete=models.PROTECT, related_name="+")
    project = models.ForeignKey("core.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=20, default="general")
    priority = models.CharField(max_length=10, default="normal")
    assignees = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="+")
    freq = models.CharField(max_length=10, default="monthly")
    weekday = models.PositiveSmallIntegerField(null=True, blank=True)  # 0 = Monday (weekly)
    day_of_month = models.PositiveSmallIntegerField(null=True, blank=True)  # 1-31; 31 = last day (monthly / quarterly / yearly)
    month = models.PositiveSmallIntegerField(null=True, blank=True)  # yearly
    due_time = models.TimeField(default="18:00")
    lead_days = models.PositiveSmallIntegerField(default=0)
    checklist = models.JSONField(default=list, blank=True)
    proof_required = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    next_due = models.DateField()
    last_spawned = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["next_due"]


class TaskTemplate(models.Model):
    """Ready-made task with checklist (e.g. RA bill submission, NOC from forest dept, pile load test)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey("core.Organisation", on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=120)
    category = models.CharField(max_length=20, default="general")
    description = models.TextField(blank=True)
    priority = models.CharField(max_length=10, default="normal")
    days = models.PositiveSmallIntegerField(default=1)  # target = today + days
    checklist = models.JSONField(default=list, blank=True)
    proof_required = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
