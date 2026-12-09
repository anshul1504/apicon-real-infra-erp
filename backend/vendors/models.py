"""VN-01 Vendor database: suppliers, contractors, service providers and transporters."""
import uuid

from django.db import models

from core.models import Envelope
from masters.models import ItemCategory


class Vendor(Envelope):
    DOC_TYPE = "VND"
    RESOURCE = "vendor"

    class Status(models.TextChoices):
        DRAFT = "draft"
        IN_REVIEW = "in_review"
        RETURNED = "returned"
        ACTIVE = "active"  # approved → award eligible
        REJECTED = "rejected"
        BLOCKED = "blocked"  # no new awards; history stays readable

    class Type(models.TextChoices):
        SUPPLIER = "supplier", "Material supplier"
        CONTRACTOR = "contractor", "Sub-contractor"
        SERVICE = "service", "Service provider"
        TRANSPORTER = "transporter", "Transporter"
        EQUIPMENT = "equipment", "Equipment / crane hire"

    legal_name = models.CharField(max_length=200)
    trade_name = models.CharField(max_length=200, blank=True)
    vendor_type = models.CharField(max_length=20, choices=Type.choices)
    pan = models.CharField(max_length=10, blank=True, db_index=True)
    gstin = models.CharField(max_length=15, blank=True, db_index=True)
    msme_no = models.CharField(max_length=30, blank=True)
    categories = models.ManyToManyField(ItemCategory, blank=True, related_name="vendors")
    services = models.CharField(max_length=300, blank=True)  # free-text scope, e.g. "Piling, launching gantry hire"
    address = models.CharField(max_length=300, blank=True)
    city = models.CharField(max_length=80, blank=True)
    state = models.CharField(max_length=80, blank=True)
    pincode = models.CharField(max_length=6, blank=True)
    # Payment profile (masked in API unless the viewer holds vendor:view_bank)
    bank_account_name = models.CharField(max_length=120, blank=True)
    bank_account_no = models.CharField(max_length=20, blank=True)
    bank_ifsc = models.CharField(max_length=11, blank=True)
    bank_name = models.CharField(max_length=120, blank=True)
    # Bank change on an active vendor waits here until a different checker approves it
    pending_bank = models.JSONField(null=True, blank=True)
    pending_bank_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    block_reason = models.CharField(max_length=300, blank=True)

    class Meta(Envelope.Meta):
        ordering = ["legal_name"]

    @property
    def award_eligible(self):
        from .eligibility import blockers
        return not blockers(self)


class VendorContact(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vendor = models.ForeignKey(Vendor, on_delete=models.CASCADE, related_name="contacts")
    name = models.CharField(max_length=120)
    designation = models.CharField(max_length=80, blank=True)
    phone = models.CharField(max_length=15, blank=True)
    email = models.EmailField(blank=True)
    is_primary = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_primary", "name"]


class VendorDocumentPolicy(Envelope):
    """Versioned mandatory evidence rules; empty policy means no invented statutory requirement."""
    DOC_TYPE = 'VDPOL'
    RESOURCE = 'vendor_document_policy'
    title = models.CharField(max_length=200)
    rules = models.JSONField(default=list)  # [{documentType, vendorTypes, expiryRequired}]
    approved_at = models.DateTimeField(null=True, blank=True)


class VendorComplianceDocument(Envelope):
    DOC_TYPE = 'VDOC'
    RESOURCE = 'vendor_document'
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name='compliance_documents')
    document_type = models.CharField(max_length=30)
    reference = models.CharField(max_length=200)
    valid_from = models.DateField()
    expires_on = models.DateField(null=True, blank=True)
    revision = models.PositiveIntegerField(default=0)
    revision_reason = models.CharField(max_length=1000, blank=True)
    file_snapshot = models.JSONField(default=dict)
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['vendor','document_type'],condition=models.Q(status='approved'),name='one_approved_vendor_document_type')]


class VendorDocumentAlert(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(VendorComplianceDocument, on_delete=models.PROTECT, related_name='alerts')
    on = models.DateField()
    bucket = models.CharField(max_length=30)
    source_key = models.CharField(max_length=150, unique=True)
    snapshot = models.JSONField(default=dict)
    at = models.DateTimeField(auto_now_add=True)


class VendorAssessmentTemplate(Envelope):
    DOC_TYPE = 'VAT'
    RESOURCE = 'vendor_assessment_template'
    title = models.CharField(max_length=200)
    revision = models.PositiveIntegerField(default=0)
    criteria = models.JSONField(default=list)  # [{key,label,weight,basis=manual/on_time/rejection/fulfilment}]
    reassess_after_days = models.PositiveIntegerField(default=180)
    approved_at = models.DateTimeField(null=True, blank=True)


class VendorAssessment(Envelope):
    DOC_TYPE = 'VAS'
    RESOURCE = 'vendor_assessment'
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name='assessments')
    template = models.ForeignKey(VendorAssessmentTemplate, on_delete=models.PROTECT)
    period_from = models.DateField()
    period_to = models.DateField()
    template_snapshot = models.JSONField(default=dict)
    evidence_snapshot = models.JSONField(default=dict)
    scores = models.JSONField(default=list)
    comments = models.TextField(blank=True)
    weighted_score = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    reassessment_due = models.DateField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    assessed_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')


class VendorDebarment(Envelope):
    DOC_TYPE = 'VDB'
    RESOURCE = 'vendor_debarment'
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name='debarments')
    authority = models.CharField(max_length=200)
    reference = models.CharField(max_length=200)
    reason = models.CharField(max_length=2000)
    starts_on = models.DateField()
    ends_on = models.DateField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revocation_ref = models.CharField(max_length=200, blank=True)
    revocation_reason = models.CharField(max_length=2000, blank=True)


class VendorDebarmentRevocation(Envelope):
    DOC_TYPE = 'VDBR'
    RESOURCE = 'vendor_debarment'
    debarment = models.ForeignKey(VendorDebarment, on_delete=models.PROTECT, related_name='revocations')
    reference = models.CharField(max_length=200)
    reason = models.CharField(max_length=2000)
    approved_at = models.DateTimeField(null=True, blank=True)
