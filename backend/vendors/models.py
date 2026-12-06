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
        return self.status == self.Status.ACTIVE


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
