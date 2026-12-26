"""AUTO-01..05 data-entry reduction: field provenance, recent selections, templates, import jobs, OCR extractions, form metrics."""
import uuid

from django.conf import settings
from django.db import models

# AUTO-01 where a field value came from. Baseline sources are approved data the user is overriding (reason needed for measured values).
SOURCES = ['master_default', 'upstream', 'device', 'import', 'ocr', 'assistant', 'voice', 'template', 'copy_previous', 'user']
BASELINE = {'upstream', 'import', 'ocr'}
SOURCE_LABELS = {'master_default': 'Master default', 'upstream': 'Approved upstream record', 'device': 'Device / current context', 'import': 'Spreadsheet import',
                 'ocr': 'Read from document (OCR)', 'assistant': 'Ask Span suggestion', 'voice': 'Voice capture', 'template': 'Saved template',
                 'copy_previous': 'Copied from previous report', 'user': 'Entered by user'}


class FieldProvenance(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    resource = models.CharField(max_length=40)
    record_id = models.UUIDField()
    field = models.CharField(max_length=80)
    origin = models.CharField(max_length=20)  # where the first value came from (never overwritten)
    origin_ref = models.CharField(max_length=120, blank=True)
    original_value = models.JSONField(null=True, blank=True)  # preserved original
    source = models.CharField(max_length=20)  # current: origin, or 'user' once overridden
    value = models.JSONField(null=True, blank=True)
    reason = models.CharField(max_length=500, blank=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['resource', 'record_id', 'field'], name='one_provenance_per_field')]
        indexes = [models.Index(fields=['resource', 'record_id'])]


RECENT_KINDS = ['item', 'vendor', 'wbs', 'worker', 'work_order', 'trade']


class RecentSelection(models.Model):
    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    kind = models.CharField(max_length=20)
    object_id = models.UUIDField()
    label = models.CharField(max_length=300)
    uses = models.PositiveIntegerField(default=1)
    used_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'kind', 'object_id'], name='one_recent_per_object')]
        indexes = [models.Index(fields=['user', 'kind', '-used_at'])]


TEMPLATE_FORMS = ['material_request', 'dpr', 'quality_snag']


class FormTemplate(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, null=True, blank=True, related_name='+')  # null = any project
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    form = models.CharField(max_length=30)
    name = models.CharField(max_length=120)
    payload = models.JSONField(default=dict)
    shared = models.BooleanField(default=False)  # visible to colleagues on the same project
    uses = models.PositiveIntegerField(default=0)
    last_used_at = models.DateTimeField(null=True, blank=True)
    is_archived = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


IMPORT_KINDS = ['items', 'labour_workers', 'vendor_prices']


class ImportJob(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    kind = models.CharField(max_length=30)
    filename = models.CharField(max_length=255)
    file_sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=12, default='validated')  # validated / committed
    total = models.PositiveIntegerField(default=0)
    valid = models.PositiveIntegerField(default=0)
    errors = models.PositiveIntegerField(default=0)
    duplicates = models.PositiveIntegerField(default=0)
    created = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    committed_at = models.DateTimeField(null=True, blank=True)


class ImportRow(models.Model):
    id = models.BigAutoField(primary_key=True)
    job = models.ForeignKey(ImportJob, on_delete=models.CASCADE, related_name='rows')
    row_no = models.PositiveIntegerField()
    data = models.JSONField(default=dict)  # sensitive identifiers are masked before storage
    fingerprint = models.CharField(max_length=64, db_index=True)
    status = models.CharField(max_length=12)  # valid / error / duplicate / created / failed
    errors = models.JSONField(default=list)
    record_id = models.UUIDField(null=True, blank=True)
    record_ref = models.CharField(max_length=80, blank=True)

    class Meta:
        ordering = ['row_no']


# AUTO-03 authorised document types and the header fields a human must confirm on each.
OCR_DOC_TYPES = {
    'challan': ('Delivery challan', ['supplier', 'documentNo', 'quantities']),
    'invoice': ('Supplier invoice', ['supplier', 'documentNo', 'taxAmount', 'quantities']),
    'receipt': ('Receipt / cash memo', ['supplier', 'documentNo', 'totalAmount']),
    'eway_bill': ('E-way bill', ['supplier', 'documentNo', 'vehicleNo']),
    'weighbridge': ('Weighbridge slip', ['vehicleNo', 'netWeight']),
}


class DocumentExtraction(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    file = models.ForeignKey('files.FileObject', on_delete=models.PROTECT, related_name='extractions')
    file_revision = models.PositiveIntegerField()
    file_checksum = models.CharField(max_length=64, blank=True)
    doc_type = models.CharField(max_length=20)
    revision = models.PositiveIntegerField()
    status = models.CharField(max_length=12, default='proposed')  # proposed / reviewed / superseded
    engine = models.CharField(max_length=40)
    pages = models.PositiveIntegerField(default=0)
    text = models.TextField(blank=True)
    header = models.JSONField(default=list)  # [{field, value, confidence, page, sourceText, matches, ambiguous}]
    lines = models.JSONField(default=list)
    warnings = models.JSONField(default=list)
    final = models.JSONField(null=True, blank=True)  # reviewer-confirmed values
    corrections = models.JSONField(default=list)  # [{field, extracted, final}]
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['file', 'revision'], name='one_extraction_revision')]


# AUTO-05 the top five field workflows and their proposed UAT targets (median seconds); None = measured, no target agreed yet.
METRIC_FORMS = {'material_request': ('Material request', 60), 'dpr': ('Daily progress report', 90), 'quality_snag': ('Snag', None),
                'labour_attendance': ('Labour attendance', None), 'goods_receipt': ('Goods receipt', None)}
OUTCOMES = ['saved', 'failed', 'duplicate_blocked', 'abandoned']


class FormSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)  # client-generated; retries are idempotent
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    form = models.CharField(max_length=30)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField()
    duration_ms = models.PositiveIntegerField()
    fields_total = models.PositiveIntegerField(default=0)
    fields_prefilled = models.PositiveIntegerField(default=0)
    fields_corrected = models.PositiveIntegerField(default=0)
    outcome = models.CharField(max_length=20)
    error_code = models.CharField(max_length=60, blank=True)
    record_id = models.UUIDField(null=True, blank=True)
    device = models.CharField(max_length=10, blank=True)  # mobile / tablet / desktop
    sources = models.JSONField(default=list)  # prefill sources used (template, voice, copy_previous …)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['org', 'form', 'created_at'])]
