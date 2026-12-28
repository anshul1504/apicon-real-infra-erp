"""Common masters (Phase A): UOM, item catalogue, warehouses/bins."""
import uuid

from django.db import models
from django.utils import timezone

from core.models import LegalEntity, Organisation, Project, Site, TimeStamped


class MasterBase(TimeStamped):
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        abstract = True


class Uom(MasterBase):
    is_active = models.BooleanField(default=True)
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    code = models.CharField(max_length=10)
    name = models.CharField(max_length=50)
    decimals = models.PositiveSmallIntegerField(default=3)

    class Meta:
        unique_together = [("org", "code")]

    def __str__(self):
        return self.code


class ItemCategory(MasterBase):
    is_active = models.BooleanField(default=True)
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=100)

    class Meta:
        unique_together = [("org", "code")]
        verbose_name_plural = "item categories"

    def __str__(self):
        return self.name


class Item(MasterBase):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=200)
    category = models.ForeignKey(ItemCategory, on_delete=models.PROTECT, null=True, blank=True)
    base_uom = models.ForeignKey(Uom, on_delete=models.PROTECT, related_name="+")
    hsn_code = models.CharField(max_length=10, blank=True)
    lot_tracked = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    # New item asked from a material request: stays out of the catalogue until stores approve it.
    approval = models.CharField(max_length=10, default="approved", choices=[("approved", "Approved"), ("pending", "Pending"), ("rejected", "Rejected")])
    requested_by = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    request_note = models.CharField(max_length=300, blank=True)
    decided_by = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [("org", "code")]

    def __str__(self):
        return f"{self.code} — {self.name}"


class UomConversion(MasterBase):
    id = models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")
    is_active = models.BooleanField(default=True)
    """Item-specific (or global when item is null) conversion: 1 from_uom = factor × to_uom."""

    item = models.ForeignKey(Item, on_delete=models.CASCADE, null=True, blank=True, related_name="conversions")
    from_uom = models.ForeignKey(Uom, on_delete=models.PROTECT, related_name="+")
    to_uom = models.ForeignKey(Uom, on_delete=models.PROTECT, related_name="+")
    factor = models.DecimalField(max_digits=18, decimal_places=6)
    effective_from = models.DateField(auto_now_add=True)


class Warehouse(MasterBase):
    class Status(models.TextChoices):
        ACTIVE = "active"
        CLOSED = "closed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    entity = models.ForeignKey(LegalEntity, on_delete=models.PROTECT)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, null=True, blank=True)
    site = models.ForeignKey(Site, on_delete=models.PROTECT, null=True, blank=True)
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=100)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)

    class Meta:
        unique_together = [("entity", "code")]

    def __str__(self):
        return self.code


class Bin(MasterBase):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.CASCADE, related_name="bins")
    code = models.CharField(max_length=20)
    is_active = models.BooleanField(default=True)

    @property
    def entity_id(self):
        return self.warehouse.entity_id

    class Meta:
        unique_together = [("warehouse", "code")]


class Account(MasterBase):
    """Chart-of-accounts foundation; journal posting remains Phase E."""
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    entity = models.ForeignKey(LegalEntity, on_delete=models.PROTECT)
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=200)
    account_type = models.CharField(max_length=20, choices=[(x, x.title()) for x in ['asset','liability','equity','income','expense']])
    parent = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = [('entity','code')]
