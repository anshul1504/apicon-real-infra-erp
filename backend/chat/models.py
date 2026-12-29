"""Team chat (client request): one-to-one and group conversations between Apicon staff.

Every change (new message, edit, delete, reaction, read, member change) takes the next number from one database sequence
(`change_seq`), so a browser asks "what changed after N" and gets exactly the rows it has not seen.
"""
import uuid

from django.conf import settings
from django.db import connection, models

from core.models import Organisation


def next_seq():
    with connection.cursor() as c:
        c.execute("SELECT nextval('chat_change_seq')")
        return c.fetchone()[0]


class Conversation(models.Model):
    class Kind(models.TextChoices):
        DIRECT = "direct", "Direct"
        GROUP = "group", "Group"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    kind = models.CharField(max_length=8, choices=Kind.choices)
    title = models.CharField(max_length=80, blank=True)
    description = models.CharField(max_length=300, blank=True)
    direct_key = models.CharField(max_length=80, null=True, blank=True, unique=True)  # "<min user id>:<max user id>" for direct chats
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    last_message_at = models.DateTimeField(null=True, blank=True)
    change_seq = models.BigIntegerField(default=0, db_index=True)
    # CH-2: project / site team group, announcement-only groups (admins post), one pinned message on top
    project = models.ForeignKey("core.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    announce = models.BooleanField(default=False)
    pinned_message = models.ForeignKey("Message", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")


class Member(models.Model):
    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        MEMBER = "member", "Member"

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chat_memberships")
    role = models.CharField(max_length=8, choices=Role.choices, default=Role.MEMBER)
    joined_at = models.DateTimeField(auto_now_add=True)
    left_at = models.DateTimeField(null=True, blank=True)
    last_read_id = models.BigIntegerField(default=0)  # highest message id this person has seen
    history_from = models.BigIntegerField(default=0)  # a person added later sees messages after this id only
    muted = models.BooleanField(default=False)
    pinned = models.BooleanField(default=False)
    change_seq = models.BigIntegerField(default=0, db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["conversation", "user"], name="chat_one_membership")]
        indexes = [models.Index(fields=["user", "left_at"])]


class Message(models.Model):
    class Kind(models.TextChoices):
        TEXT = "text", "Text"
        FILE = "file", "File"
        VOICE = "voice", "Voice"
        SYSTEM = "system", "System"
        CALL = "call", "Meeting"

    id = models.BigAutoField(primary_key=True)
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.TEXT)
    body = models.TextField(blank=True, max_length=4000)
    reply_to = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    client_id = models.UUIDField(null=True, blank=True)  # idempotency: a retried send does not post twice
    file = models.FileField(upload_to="chat/%Y/%m/", blank=True, max_length=300)
    file_name = models.CharField(max_length=255, blank=True)
    file_size = models.PositiveIntegerField(default=0)
    file_type = models.CharField(max_length=100, blank=True)
    duration = models.PositiveSmallIntegerField(default=0)  # voice message length in seconds
    mentions = models.JSONField(default=list, blank=True)  # user ids
    forwarded = models.BooleanField(default=False)
    meeting = models.ForeignKey("meetings.Event", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")  # kind=call
    created_at = models.DateTimeField(auto_now_add=True)
    edited_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    change_seq = models.BigIntegerField(default=0, db_index=True)

    class Meta:
        indexes = [models.Index(fields=["conversation", "id"])]
        constraints = [models.UniqueConstraint(fields=["sender", "client_id"], name="chat_send_once")]


class Reaction(models.Model):
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="reactions")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    emoji = models.CharField(max_length=8)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["message", "user", "emoji"], name="chat_one_reaction")]


class Star(models.Model):
    """A message a person saved for later (private to them)."""
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="stars")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["message", "user"], name="chat_one_star")]
