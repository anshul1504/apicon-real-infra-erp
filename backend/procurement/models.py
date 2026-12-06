"""PR-01 Material Request and PR-02 Indent."""
import uuid
from decimal import Decimal

from django.db import models

from core.models import Envelope
from masters.models import Item, Uom
from projects.models import WbsNode


class MaterialRequest(Envelope):
    DOC_TYPE = "MR"
    RESOURCE = "material_request"

    class Status(models.TextChoices):
        DRAFT = "draft"
        IN_REVIEW = "in_review"
        RETURNED = "returned"
        APPROVED = "approved"
        REJECTED = "rejected"
        CANCELLED = "cancelled"
        CLOSED = "closed"

    need_by = models.DateField()
    purpose = models.CharField(max_length=200, blank=True)
    notes = models.TextField(blank=True)
    client_draft_id = models.CharField(max_length=64, blank=True)  # offline dedupe from Android

    class Meta(Envelope.Meta):
        pass


class MaterialRequestLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request = models.ForeignKey(MaterialRequest, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveSmallIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    uom = models.ForeignKey(Uom, on_delete=models.PROTECT)
    wbs = models.ForeignKey(WbsNode, on_delete=models.PROTECT)
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    approved_qty = models.DecimalField(max_digits=18, decimal_places=3, default=Decimal("0"))
    reserved_qty = models.DecimalField(max_digits=18, decimal_places=3, default=Decimal("0"))
    issued_qty = models.DecimalField(max_digits=18, decimal_places=3, default=Decimal("0"))
    indented_qty = models.DecimalField(max_digits=18, decimal_places=3, default=Decimal("0"))  # PR-02 allocations
    remarks = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["line_no"]
        constraints = [models.CheckConstraint(condition=models.Q(qty__gt=0), name="mr_line_qty_positive")]

    @property
    def to_procure(self):
        """PR-01: Requested, Approved, Reserved, Issued and To Procure shown separately."""
        return max(self.approved_qty - self.reserved_qty - self.issued_qty, Decimal("0"))

    @property
    def open_to_indent(self):
        """PR-02: approved demand not yet covered by stock or an active indent."""
        return max(self.to_procure - self.indented_qty, Decimal("0"))


class Indent(Envelope):
    """PR-02: buyer groups approved demand lines; each source request keeps its own fulfilment balance."""
    DOC_TYPE = "IND"
    RESOURCE = "indent"

    class Status(models.TextChoices):
        DRAFT = "draft"
        IN_REVIEW = "in_review"
        RETURNED = "returned"
        APPROVED = "approved"  # allocations locked; balance published for sourcing (RFQ)
        REJECTED = "rejected"
        CANCELLED = "cancelled"
        CLOSED = "closed"

    required_by = models.DateField()
    budget_code = models.CharField(max_length=60, blank=True)
    notes = models.TextField(blank=True)

    class Meta(Envelope.Meta):
        pass


class IndentLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    indent = models.ForeignKey(Indent, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveSmallIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    uom = models.ForeignKey(Uom, on_delete=models.PROTECT)
    qty = models.DecimalField(max_digits=18, decimal_places=3)  # consolidated = sum of allocations
    sourced_qty = models.DecimalField(max_digits=18, decimal_places=3, default=Decimal("0"))  # taken by RFQ/PO
    remarks = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["line_no"]
        constraints = [models.CheckConstraint(condition=models.Q(qty__gt=0), name="indent_line_qty_positive")]

    @property
    def to_source(self):
        return max(self.qty - self.sourced_qty, Decimal("0"))


class IndentAllocation(models.Model):
    """Which request line feeds which indent line, and how much."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    line = models.ForeignKey(IndentLine, on_delete=models.CASCADE, related_name="allocations")
    mr_line = models.ForeignKey(MaterialRequestLine, on_delete=models.PROTECT, related_name="indent_allocations")
    qty = models.DecimalField(max_digits=18, decimal_places=3)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(qty__gt=0), name="indent_alloc_qty_positive")]
