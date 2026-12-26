"""Calendar and meetings (client request): events and meetings with colleagues, invitations with Yes / Maybe / No, repeats,
reminders, and an online meeting room on Jitsi (free, no account). Visible only to the organiser and the people invited."""
import uuid

from django.conf import settings
from django.db import models

from core.models import Organisation, Project


class Event(models.Model):
    class Repeat(models.TextChoices):
        NONE = "none", "Does not repeat"
        DAILY = "daily", "Every day"
        WEEKDAYS = "weekdays", "Every weekday (Mon–Fri)"
        WEEKLY = "weekly", "Every week"
        MONTHLY = "monthly", "Every month"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    organizer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="organised_events")
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, max_length=4000)
    location = models.CharField(max_length=200, blank=True)
    start = models.DateTimeField()
    end = models.DateTimeField()
    all_day = models.BooleanField(default=False)
    online = models.BooleanField(default=False)
    room = models.CharField(max_length=40, blank=True)
    repeat = models.CharField(max_length=8, choices=Repeat.choices, default=Repeat.NONE)
    repeat_until = models.DateField(null=True, blank=True)
    skip_dates = models.JSONField(default=list, blank=True)  # cancelled single occurrences (IST dates, "YYYY-MM-DD")
    reminder = models.PositiveIntegerField(default=15)  # minutes before; 0 = none
    color = models.CharField(max_length=9, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    # CAL-03 minutes of meeting (MoM); action items are work tasks with source "meeting"
    minutes = models.TextField(blank=True, max_length=8000)
    minutes_at = models.DateTimeField(null=True, blank=True)
    minutes_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        indexes = [models.Index(fields=["org", "start"]), models.Index(fields=["repeat", "repeat_until"])]


class Attendee(models.Model):
    class Response(models.TextChoices):
        PENDING = "pending", "Not answered"
        YES = "yes", "Going"
        MAYBE = "maybe", "Maybe"
        NO = "no", "Not going"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="attendees")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="event_invites")
    response = models.CharField(max_length=8, choices=Response.choices, default=Response.PENDING)
    responded_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["event", "user"], name="meetings_one_invite_per_person")]


class FeedToken(models.Model):
    """CAL-03 private calendar feed for phone / Google / Outlook subscription. Only the SHA-256 of the token is stored."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="calendar_feed")
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
