"""In-app notification centre + per-user email preferences (instant approval mail, repeat reminders, daily digest)."""
import datetime as dt
import uuid

from django.conf import settings
from django.db import models


class Notification(models.Model):
    class Category(models.TextChoices):
        APPROVAL = 'approval', 'Approval request'
        REMINDER = 'reminder', 'Reminder'
        ALERT = 'alert', 'Alert'
        HELPDESK = 'helpdesk', 'IT helpdesk'
        TASK = 'task', 'Work task'
        CHAT = 'chat', 'Team chat'
        MEETING = 'meeting', 'Calendar and meetings'
        SYSTEM = 'system', 'System'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notifications')
    category = models.CharField(max_length=16, choices=Category.choices)
    severity = models.CharField(max_length=8, default='info')  # info | warning | danger
    title = models.CharField(max_length=200)
    body = models.CharField(max_length=500, blank=True)
    link = models.CharField(max_length=300, blank=True)
    source_key = models.CharField(max_length=200)  # idempotency: one notification per (user, source)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)
    emailed_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)  # the underlying task was decided / alert cleared
    cleared_at = models.DateTimeField(null=True, blank=True)  # user cleared it from the bell (kept, never re-created)

    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['user', 'source_key'], name='notify_unique_source')]
        indexes = [models.Index(fields=['user', 'read_at', '-created_at'])]


class Preference(models.Model):
    REMINDER_CHOICES = (2, 4, 8, 12, 24, 48)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notify_preference')
    email_enabled = models.BooleanField(default=True)
    email_approvals = models.BooleanField(default=True)   # new task waiting on me: email at once
    email_reminders = models.BooleanField(default=True)   # still pending: repeat every N hours
    email_alerts = models.BooleanField(default=True)      # QC / snag / expiry / helpdesk alerts
    email_digest = models.BooleanField(default=True)      # one summary mail a day
    reminder_every_hours = models.PositiveSmallIntegerField(default=8)
    digest_time = models.TimeField(default=dt.time(9, 0))
    digest_days = models.CharField(max_length=7, default='012345')  # Mon=0 … Sun=6
    quiet_start = models.TimeField(null=True, blank=True, default=dt.time(21, 0))
    quiet_end = models.TimeField(null=True, blank=True, default=dt.time(7, 0))
    last_digest_on = models.DateField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
