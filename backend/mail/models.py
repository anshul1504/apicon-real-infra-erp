"""Email inside BridgeLink (client request): each person connects their own mailbox (Apicon webmail, Gmail or any IMAP/SMTP
server). Mail stays on the mail server; BridgeLink reads and sends through IMAP/SMTP and stores only the connection details,
with the password encrypted."""
import uuid

from django.conf import settings
from django.db import models

from core.models import Organisation


class MailAccount(models.Model):
    class Provider(models.TextChoices):
        APICON = "apicon", "Apicon webmail"
        GMAIL = "gmail", "Gmail"
        OTHER = "other", "Other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="mail_accounts")
    provider = models.CharField(max_length=8, choices=Provider.choices, default=Provider.OTHER)
    email = models.EmailField()
    display_name = models.CharField(max_length=120, blank=True)
    username = models.CharField(max_length=200)
    password_enc = models.TextField()
    imap_host = models.CharField(max_length=200)
    imap_port = models.PositiveIntegerField(default=993)
    smtp_host = models.CharField(max_length=200)
    smtp_port = models.PositiveIntegerField(default=465)
    signature = models.TextField(blank=True, max_length=2000)
    is_default = models.BooleanField(default=False)
    status = models.CharField(max_length=8, default="ok")  # ok | error
    last_error = models.CharField(max_length=300, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "email"], name="mail_one_account_per_address")]


class SentLog(models.Model):
    """Audit of mail sent from BridgeLink: who, from which address, how many recipients, when. No message text is kept."""
    account = models.ForeignKey(MailAccount, on_delete=models.SET_NULL, null=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    from_email = models.EmailField()
    recipients = models.PositiveIntegerField()
    attachments = models.PositiveIntegerField(default=0)
    message_id = models.CharField(max_length=300)
    sent_at = models.DateTimeField(auto_now_add=True)
