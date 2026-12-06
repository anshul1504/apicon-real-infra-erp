"""Document service (PR-15 base): upload → complete → scoped download. Access requires the owning record."""
import uuid

from django.conf import settings
from django.db import models

from core.models import LegalEntity, Organisation, TimeStamped


class FileObject(models.Model):
    version = models.PositiveIntegerField(default=1)
    operation_id = models.UUIDField(null=True, unique=True, blank=True)
    is_removed = models.BooleanField(default=False)
    class Status(models.TextChoices):
        PENDING = "pending"
        COMPLETE = "complete"
        REJECTED = "rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    entity = models.ForeignKey(LegalEntity, on_delete=models.PROTECT)
    owner_type = models.CharField(max_length=60, blank=True)  # app_label.model of owning record
    owner_id = models.UUIDField(null=True, blank=True)
    doc_type = models.CharField(max_length=40, blank=True)
    filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField()
    checksum_sha256 = models.CharField(max_length=64)
    storage_key = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    revision = models.PositiveIntegerField(default=1)
    supersedes = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="revisions")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    # PR-15: revision chain, owning-record revision at upload, and upload scan verdict.
    is_current = models.BooleanField(default=True)
    owner_revision = models.PositiveIntegerField(null=True, blank=True)
    scan_status = models.CharField(max_length=12, default="clean")
    scan_engine = models.CharField(max_length=40, blank=True)

    class Meta:
        indexes = [models.Index(fields=["owner_type", "owner_id", "is_current"])]


class ApprovalEvidence(models.Model):
    """Exact attachment revisions frozen onto an approval route at submission (PR-15)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    instance = models.ForeignKey("workflow.WorkflowInstance", on_delete=models.PROTECT, related_name="evidence")
    file = models.ForeignKey(FileObject, on_delete=models.PROTECT, related_name="approval_links")
    revision = models.PositiveIntegerField()
    checksum_sha256 = models.CharField(max_length=64)
    doc_type = models.CharField(max_length=40, blank=True)
    filename = models.CharField(max_length=255)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["instance", "file"], name="one_evidence_link_per_file")]


class OrganisationDocument(TimeStamped):
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    title = models.CharField(max_length=200)
    category = models.CharField(max_length=30, default="other")
    file = models.FileField(upload_to="company-documents/", max_length=300)
    filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField()
    checksum = models.CharField(max_length=64)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    revision = models.PositiveIntegerField(default=1)
    supersedes = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True)
    is_current = models.BooleanField(default=True)
    is_removed = models.BooleanField(default=False)
    operation_id = models.UUIDField(default=uuid.uuid4, unique=True)
