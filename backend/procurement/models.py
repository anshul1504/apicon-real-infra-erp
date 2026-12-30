"""PR-01 Material Request and PR-02 Indent."""
import uuid
from decimal import Decimal

from django.db import models
from django.utils import timezone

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
    # Size and grade asked on site (plates, ply, sections, concrete / steel grade): optional, mm.
    length = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    width = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    thickness = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    grade = models.CharField(max_length=60, blank=True)
    usage = models.CharField(max_length=16, blank=True, choices=[("consumable", "Consumable"), ("non_consumable", "Non-consumable / returnable")])
    spec = models.CharField(max_length=300, blank=True)  # item-based size text, e.g. "Ø16 mm × 12 m · 20 pcs ≈ 379 kg"
    remarks = models.CharField(max_length=200, blank=True)
    # line-wise approval: approver approves some lines; the rest wait (or are rejected with a reason)
    decision = models.CharField(max_length=10, blank=True, choices=[("approved", "Approved"), ("waiting", "Waiting approval"), ("rejected", "Rejected")])
    decision_note = models.CharField(max_length=200, blank=True)
    decided_by = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    approved_spec = models.CharField(max_length=300, blank=True)  # spec as the approver passed it (blank = as requested)
    # purchase cannot get the approved spec / qty: proposes a change that goes back to the approver
    proposed_qty = models.DecimalField(max_digits=18, decimal_places=3, null=True, blank=True)
    proposed_spec = models.CharField(max_length=300, blank=True)
    proposed_note = models.CharField(max_length=200, blank=True)
    proposed_by = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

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
    spec = models.CharField(max_length=500, blank=True)  # size / grade from the request lines (kept apart per spec)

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


class Rfq(Envelope):
    """PR-03 Request for Quotation: sealed bids from invited, award-eligible vendors against approved indent balance."""
    DOC_TYPE = "RFQ"
    RESOURCE = "rfq"

    class Status(models.TextChoices):
        DRAFT = "draft"
        PUBLISHED = "published"  # bids being collected (sealed)
        OPENED = "opened"  # opening set locked after deadline; rates visible to authorised buyers
        AWARDED = "awarded"
        CANCELLED = "cancelled"

    title = models.CharField(max_length=200)
    bid_deadline = models.DateTimeField()
    revision = models.PositiveSmallIntegerField(default=0)  # spec/deadline amendments after publishing
    delivery_terms = models.CharField(max_length=300, blank=True)
    payment_terms = models.CharField(max_length=300, blank=True)
    notes = models.TextField(blank=True)
    opened_at = models.DateTimeField(null=True, blank=True)
    opened_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    closed_early = models.BooleanField(default=False)  # buyer closed bidding before the deadline: links expire, no late bids

    class Meta(Envelope.Meta):
        pass


class RfqLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    rfq = models.ForeignKey(Rfq, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveSmallIntegerField()
    indent_line = models.ForeignKey(IndentLine, on_delete=models.PROTECT, related_name="rfq_lines")
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    uom = models.ForeignKey(Uom, on_delete=models.PROTECT)
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    spec = models.CharField(max_length=500, blank=True)  # e.g. "IS 1786 Fe500D, mill TC required"

    class Meta:
        ordering = ["line_no"]
        constraints = [models.CheckConstraint(condition=models.Q(qty__gt=0), name="rfq_line_qty_positive")]


class RfqInvite(models.Model):
    class Status(models.TextChoices):
        INVITED = "invited"
        QUOTED = "quoted"
        DECLINED = "declined"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    rfq = models.ForeignKey(Rfq, on_delete=models.CASCADE, related_name="invites")
    vendor = models.ForeignKey("vendors.Vendor", on_delete=models.PROTECT, related_name="rfq_invites")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.INVITED)
    invited_at = models.DateTimeField(auto_now_add=True)
    decline_reason = models.CharField(max_length=300, blank=True)
    # Quote link: the vendor quotes from an emailed, signed link without a portal login. Rotating the nonce revokes old links.
    link_nonce = models.CharField(max_length=32, blank=True)
    link_code = models.CharField(max_length=16, null=True, blank=True, unique=True)  # short quote-link code
    link_sent_at = models.DateTimeField(null=True, blank=True)
    link_sent_to = models.CharField(max_length=500, blank=True)
    link_opened_at = models.DateTimeField(null=True, blank=True)
    # Items this vendor is asked to quote (client 2026-12-29); empty = every line of the RFQ
    lines = models.ManyToManyField("RfqLine", blank=True, related_name="invites")

    class Meta:
        unique_together = [("rfq", "vendor")]
        ordering = ["invited_at"]


class Quotation(models.Model):
    """One revision of a vendor's sealed bid. Only the latest revision per vendor is current."""

    class Late(models.TextChoices):
        NONE = ""
        PENDING = "pending"
        ACCEPTED = "accepted"
        REJECTED = "rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    rfq = models.ForeignKey(Rfq, on_delete=models.CASCADE, related_name="quotations")
    vendor = models.ForeignKey("vendors.Vendor", on_delete=models.PROTECT, related_name="quotations")
    revision = models.PositiveSmallIntegerField(default=1)
    rfq_revision = models.PositiveSmallIntegerField(default=0)
    is_current = models.BooleanField(default=True)
    via = models.CharField(max_length=10, default="portal")  # portal | buyer (offline quote) | link (emailed quote link)
    submitted_at = models.DateTimeField(auto_now_add=True)
    submitted_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+", null=True, blank=True)  # null = vendor via quote link
    submitted_name = models.CharField(max_length=120, blank=True)  # who filled the quote link (vendor's person)
    validity_days = models.PositiveSmallIntegerField(default=30)
    delivery_terms = models.CharField(max_length=300, blank=True)
    payment_terms = models.CharField(max_length=300, blank=True)
    notes = models.TextField(blank=True)
    is_late = models.BooleanField(default=False)
    late_status = models.CharField(max_length=10, choices=Late.choices, blank=True, default="")
    late_note = models.CharField(max_length=300, blank=True)
    # PR-04: commercial basis is normalised to INR before ranking
    currency = models.CharField(max_length=3, default="INR")
    fx_rate = models.DecimalField(max_digits=12, decimal_places=4, default=Decimal("1"))  # INR per 1 unit of currency

    class Meta:
        ordering = ["vendor_id", "-revision"]


class QuotationLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    quotation = models.ForeignKey(Quotation, on_delete=models.CASCADE, related_name="lines")
    rfq_line = models.ForeignKey(RfqLine, on_delete=models.CASCADE, related_name="quote_lines")
    rate = models.DecimalField(max_digits=18, decimal_places=2)  # per RFQ UOM, before tax
    tax_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("18"))
    freight = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))  # total for the line
    lead_time_days = models.PositiveSmallIntegerField(default=7)
    offered_item = models.CharField(max_length=200, blank=True)  # filled when the vendor offers a substitute
    offered_spec = models.CharField(max_length=500, blank=True)  # vendor's size / spec when it differs from the request
    offered_grade = models.CharField(max_length=60, blank=True)  # vendor's grade when it differs (e.g. Fe500 for Fe500D)
    offered_details = models.JSONField(default=dict, blank=True)  # make, model, phase, capacity, warranty the vendor supplies
    alternatives = models.JSONField(default=list, blank=True)  # "if not this, take this": [{description, make, model, spec, rate, taxPct, leadTimeDays, remarks}]
    instead = models.BooleanField(default=False)  # no rate for the requested item: alternatives[0] is quoted in its place (rate/offer copied here)
    remarks = models.CharField(max_length=300, blank=True)
    # PR-04 UOM normalisation: vendor may quote per a different unit (e.g. per tonne when RFQ is in kg)
    quote_uom = models.ForeignKey(Uom, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    uom_factor = models.DecimalField(max_digits=14, decimal_places=6, default=Decimal("1"))  # RFQ units per quoted unit

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(rate__gt=0), name="quote_rate_positive"),
                       models.CheckConstraint(condition=models.Q(uom_factor__gt=0), name="quote_uom_factor_positive")]

    @property
    def unit_rate_inr(self):
        """Rate per RFQ UOM in INR, before tax."""
        return self.rate * self.quotation.fx_rate / self.uom_factor

    @property
    def freight_inr(self):
        return self.freight * self.quotation.fx_rate


class Award(Envelope):
    """PR-04 award from an opened RFQ: one or more vendors (split award) per line, approved by the award approver."""
    DOC_TYPE = "AWD"
    RESOURCE = "award"

    class Status(models.TextChoices):
        DRAFT = "draft"
        IN_REVIEW = "in_review"
        RETURNED = "returned"
        APPROVED = "approved"
        REJECTED = "rejected"
        CANCELLED = "cancelled"

    rfq = models.ForeignKey(Rfq, on_delete=models.PROTECT, related_name="awards")
    justification = models.TextField(blank=True)  # required for split award
    total = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))  # landed, INR
    vendor_pick = models.BooleanField(default=False)  # "Create PO" from one vendor's bid: RFQ stays open for other vendors

    class Meta(Envelope.Meta):
        pass


class AwardLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    award = models.ForeignKey(Award, on_delete=models.CASCADE, related_name="lines")
    rfq_line = models.ForeignKey(RfqLine, on_delete=models.PROTECT, related_name="award_lines")
    quote_line = models.ForeignKey(QuotationLine, on_delete=models.PROTECT, related_name="award_lines")  # exact revision
    vendor = models.ForeignKey("vendors.Vendor", on_delete=models.PROTECT, related_name="award_lines")
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    rate = models.DecimalField(max_digits=18, decimal_places=4)  # INR per RFQ UOM, normalised
    tax_pct = models.DecimalField(max_digits=5, decimal_places=2)
    freight = models.DecimalField(max_digits=18, decimal_places=2)  # INR, pro-rata to awarded qty
    landed = models.DecimalField(max_digits=18, decimal_places=2)
    rank = models.PositiveSmallIntegerField()  # 1 = L1 on normalised landed unit cost
    reason = models.CharField(max_length=500, blank=True)  # non-lowest or substitute
    alt_index = models.PositiveSmallIntegerField(null=True, blank=True)  # vendor's alternative offer awarded ("if not this, take this")
    offered = models.CharField(max_length=500, blank=True)  # what is actually supplied when an alternative is awarded
    ordered_qty = models.DecimalField(max_digits=18, decimal_places=3, default=Decimal("0"))  # PR-05 PO draw-down

    class Meta:
        ordering = ["rfq_line__line_no", "rank"]
        constraints = [models.CheckConstraint(condition=models.Q(qty__gt=0), name="award_line_qty_positive")]

    @property
    def open_qty(self):
        return max(self.qty - self.ordered_qty, Decimal("0"))


class PurchaseOrder(Envelope):
    """PR-05 Purchase Order: drawn from an approved award for one vendor; released by the authorised signatory."""
    DOC_TYPE = "PO"
    RESOURCE = "purchase_order"

    class Status(models.TextChoices):
        DRAFT = "draft"
        IN_REVIEW = "in_review"
        RETURNED = "returned"
        RELEASED = "released"  # signed; commitment reserved; vendor can see it
        AMENDING = "amending"  # released PO with an amendment being prepared (released values stay in force)
        REJECTED = "rejected"
        CANCELLED = "cancelled"
        CLOSED = "closed"

    class Inspection(models.TextChoices):
        NONE = "none", "No pre-dispatch inspection"
        APICON = "apicon", "Apicon QA at vendor works"
        THIRD_PARTY = "third_party", "Third-party inspection (RITES / client engineer)"

    award = models.ForeignKey(Award, on_delete=models.PROTECT, related_name="purchase_orders")
    vendor = models.ForeignKey("vendors.Vendor", on_delete=models.PROTECT, related_name="purchase_orders")
    site = models.ForeignKey("core.Site", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    # Company the PO is issued in (letterhead, GSTIN, PO number series); blank = the project's company.
    issuing_entity = models.ForeignKey("core.LegalEntity", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    ship_to = models.TextField()
    place_of_supply = models.CharField(max_length=80)  # state; decides CGST+SGST vs IGST
    revision = models.PositiveSmallIntegerField(default=0)
    in_amendment = models.BooleanField(default=False)  # in_review/returned of an amendment, not the first release
    amendment_reason = models.CharField(max_length=500, blank=True)
    delivery_terms = models.CharField(max_length=300, blank=True)
    payment_terms = models.CharField(max_length=300, blank=True)
    retention_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    ld_clause = models.CharField(max_length=300, blank=True)  # liquidated damages for late delivery
    inspection = models.CharField(max_length=12, choices=Inspection.choices, default=Inspection.NONE)
    test_certificate = models.BooleanField(default=True)  # MTC / test certificate with each lot
    lab_test_required = models.BooleanField(default=False)
    # Closed PO sent to accounts for vendor payment (client 2026-12-29)
    payment_requested_at = models.DateTimeField(null=True, blank=True)
    payment_requested_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    payment_note = models.CharField(max_length=1000, blank=True)
    payment_advance_paid = models.BooleanField(null=True, blank=True)
    payment_advance_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    payment_advance_ref = models.CharField(max_length=200, blank=True)
    payment_bank = models.JSONField(default=dict, blank=True)  # as given with the request; vendor master bank changes stay maker-checker  # third-party lab test report needed before QC can post
    qc_required = models.BooleanField(default=True)  # off: GRN posting accepts the material straight into stock (no QC step)
    warranty = models.CharField(max_length=300, blank=True)
    notes = models.TextField(blank=True)
    subtotal = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    sgst = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    igst = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    freight = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    total = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    released_at = models.DateTimeField(null=True, blank=True)
    released_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    acknowledged_at = models.DateTimeField(null=True, blank=True)  # vendor acceptance via portal
    vendor_remark = models.CharField(max_length=1000, blank=True)  # vendor's note when accepting via the PO link
    acknowledged_name = models.CharField(max_length=120, blank=True)  # person who accepted on the PO link
    acknowledged_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    share_code = models.CharField(max_length=16, null=True, blank=True, unique=True)  # short vendor link to view / accept the PO

    class Meta(Envelope.Meta):
        pass

    @property
    def intra_state(self):
        return bool(self.vendor.state) and self.vendor.state.strip().lower() == self.place_of_supply.strip().lower()


class PurchaseOrderLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    po = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveSmallIntegerField()
    award_line = models.ForeignKey(AwardLine, on_delete=models.PROTECT, related_name="po_lines")
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    uom = models.ForeignKey(Uom, on_delete=models.PROTECT)
    spec = models.CharField(max_length=500, blank=True)
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    released_qty = models.DecimalField(max_digits=18, decimal_places=3, default=Decimal("0"))  # drawn from award
    received_qty = models.DecimalField(max_digits=18, decimal_places=3, default=Decimal("0"))  # PR-06 GRN
    rate = models.DecimalField(max_digits=18, decimal_places=4)  # INR per UOM from the award
    tax_pct = models.DecimalField(max_digits=5, decimal_places=2)
    freight = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    amount = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))  # qty × rate
    tax = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))

    class Meta:
        ordering = ["line_no"]
        constraints = [models.CheckConstraint(condition=models.Q(qty__gt=0), name="po_line_qty_positive")]

    @property
    def outstanding(self):
        return max(self.released_qty - self.received_qty, Decimal("0"))


class PurchaseOrderSchedule(models.Model):
    """Delivery schedule per PO line (e.g. TMT in lots matched to the pier pour cycle)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    line = models.ForeignKey(PurchaseOrderLine, on_delete=models.CASCADE, related_name="schedule")
    due_date = models.DateField()
    qty = models.DecimalField(max_digits=18, decimal_places=3)

    class Meta:
        ordering = ["due_date"]
        constraints = [models.CheckConstraint(condition=models.Q(qty__gt=0), name="po_sched_qty_positive")]


class PurchaseOrderRevision(models.Model):
    """Immutable snapshot of each released revision (PO version history)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    po = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="revisions")
    revision = models.PositiveSmallIntegerField()
    snapshot = models.JSONField()
    reason = models.CharField(max_length=500, blank=True)
    total = models.DecimalField(max_digits=18, decimal_places=2)
    released_at = models.DateTimeField(auto_now_add=True)
    released_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    signature = models.TextField(blank=True)  # signatory's signature image (data URI) frozen at release

    class Meta:
        ordering = ["-revision"]
        unique_together = [("po", "revision")]


class PurchaseOrderDispatch(models.Model):
    """Dispatch record: how/when the signed PO went to the vendor."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    po = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="dispatches")
    revision = models.PositiveSmallIntegerField()
    via = models.CharField(max_length=10)  # portal | email | hand | courier
    to = models.CharField(max_length=200, blank=True)
    note = models.CharField(max_length=300, blank=True)
    at = models.DateTimeField(auto_now_add=True)
    by = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-at"]


class Commitment(models.Model):
    """Append-only commitment ledger (PO now; work orders later). Sum per project/budget code = committed value."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey("core.Organisation", on_delete=models.PROTECT, related_name="+")
    project = models.ForeignKey("core.Project", on_delete=models.PROTECT, related_name="commitments")
    budget_code = models.CharField(max_length=60, blank=True)
    source_type = models.CharField(max_length=40)  # procurement.purchaseorder
    source_id = models.UUIDField()
    document_no = models.CharField(max_length=40)
    revision = models.PositiveSmallIntegerField(default=0)
    amount = models.DecimalField(max_digits=18, decimal_places=2)  # +reserve / −release (delta)
    reason = models.CharField(max_length=40)  # release | amendment | cancel
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["at"]
        indexes = [models.Index(fields=["project", "budget_code"])]


class GateEntry(Envelope):
    DOC_TYPE = 'MIN'
    RESOURCE = 'gate_entry'
    po = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name='gate_entries')
    vehicle = models.CharField(max_length=40)
    driver_name = models.CharField(max_length=80, blank=True)
    driver_phone = models.CharField(max_length=20, blank=True)
    challan_no = models.CharField(max_length=80)
    challan_date = models.DateField()
    challan_key = models.CharField(max_length=80)


class GoodsReceipt(Envelope):
    DOC_TYPE = 'GRN'
    RESOURCE = 'goods_receipt'
    gate = models.OneToOneField(GateEntry, on_delete=models.PROTECT, related_name='receipt')
    partial_reason = models.CharField(max_length=500, blank=True)
    exception_reason = models.CharField(max_length=500, blank=True)
    flags = models.JSONField(default=list)
    tolerance_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0)


class GoodsReceiptLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name='lines')
    schedule = models.ForeignKey(PurchaseOrderSchedule, on_delete=models.PROTECT, null=True, related_name='receipts')
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    uom = models.ForeignKey(Uom, on_delete=models.PROTECT)
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    batch = models.CharField(max_length=100)
    heat = models.CharField(max_length=100, blank=True)
    spec_snapshot = models.TextField(blank=True)
    bin = models.ForeignKey('masters.Bin', on_delete=models.PROTECT)
    # PR-18: conversion snapshot frozen at posting (1 purchase UOM = base_factor × item base UOM); later master edits never re-rate it.
    base_factor = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    base_qty = models.DecimalField(max_digits=18, decimal_places=3, null=True, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(qty__gt=0), name='grn_qty_positive')]


class StockLot(Envelope):
    DOC_TYPE = 'LOT'
    RESOURCE = 'stock_lot'
    receipt_line = models.OneToOneField(GoodsReceiptLine, on_delete=models.PROTECT, related_name='lot', null=True, blank=True)
    parent_lot = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='transferred_lots')
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    uom = models.ForeignKey(Uom, on_delete=models.PROTECT)
    bin = models.ForeignKey('masters.Bin', on_delete=models.PROTECT)
    batch = models.CharField(max_length=100)
    heat = models.CharField(max_length=100, blank=True)
    spec_snapshot = models.TextField(blank=True)
    # Client free-issue material (govt-supplied steel / cement) is held for the client: zero book value, valued and averaged
    # separately from purchased stock, project-bound, never returnable to a supplier or billable.
    ownership = models.CharField(max_length=10, default='own', db_index=True)  # own / client

    @property
    def provenance_lot(self):
        lot, seen = self, set()
        while lot.parent_lot_id:
            if lot.pk in seen:
                raise ValueError('Invalid stock-lot ancestry')
            seen.add(lot.pk)
            lot = lot.parent_lot
        return lot

    @property
    def origin_receipt_line(self):
        return self.provenance_lot.receipt_line


class ReceiptPolicy(models.Model):
    entity = models.OneToOneField('core.LegalEntity', on_delete=models.PROTECT, primary_key=True)
    tolerance_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    version = models.PositiveIntegerField(default=1)


class QualityInspection(Envelope):
    DOC_TYPE = 'RQC'
    RESOURCE = 'raw_material_qc'
    source_kind = models.CharField(max_length=12, default='unknown')  # grn / return / transfer / unknown
    source_pool_qty = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, related_name='inspections')
    sampled_qty = models.DecimalField(max_digits=18, decimal_places=3)
    accepted_qty = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    rejected_qty = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    held_qty = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    spec_snapshot = models.TextField(blank=True)
    results = models.TextField(blank=True)
    certificate_no = models.CharField(max_length=100, blank=True)
    lab_reference = models.CharField(max_length=100, blank=True)
    # Ordered vs received (client 2026-12-29): what actually arrived, checked against the PO line
    received_spec = models.CharField(max_length=300, blank=True)  # e.g. RHS 52x52x2.5 against ordered 50x50x2
    received_grade = models.CharField(max_length=100, blank=True)
    cast_no = models.CharField(max_length=100, blank=True)
    plate_no = models.CharField(max_length=100, blank=True)
    mtc_status = models.CharField(max_length=12, blank=True)  # received / not_received
    spec_matches = models.BooleanField(null=True, blank=True)


class StockEvent(models.Model):
    """Append-only posted quantities by lot and condition; availability is always a sum."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, related_name='events')
    condition = models.CharField(max_length=20)  # quarantine / accepted / rejected / hold
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=18, decimal_places=6, default=0)
    source_key = models.CharField(max_length=150, unique=True)
    at = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT)

    class Meta:
        ordering = ['at']


class StockAdjustment(Envelope):
    DOC_TYPE = 'SADJ'
    RESOURCE = 'stock_adjustment'
    bin = models.ForeignKey('masters.Bin', on_delete=models.PROTECT)
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, null=True, blank=True)
    kind = models.CharField(max_length=10)  # opening / count
    snapshot_at = models.DateTimeField()
    snapshot_qty = models.DecimalField(max_digits=18, decimal_places=3)
    counted_qty = models.DecimalField(max_digits=18, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=18, decimal_places=6)
    reason = models.CharField(max_length=500)
    batch = models.CharField(max_length=100, blank=True)
    heat = models.CharField(max_length=100, blank=True)


class MaterialIssue(Envelope):
    DOC_TYPE = 'ISS'
    RESOURCE = 'material_issue'
    request_line = models.ForeignKey(MaterialRequestLine, on_delete=models.PROTECT, related_name='stock_issues')
    lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, related_name='issues')
    qty = models.DecimalField(max_digits=18, decimal_places=3)  # base UOM
    request_qty = models.DecimalField(max_digits=18, decimal_places=3)
    recipient = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    unit_cost = models.DecimalField(max_digits=18, decimal_places=6, default=0)
    reason = models.CharField(max_length=500, blank=True)


class MaterialReturn(Envelope):
    DOC_TYPE = 'SRET'
    RESOURCE = 'material_issue'
    issue = models.ForeignKey(MaterialIssue, on_delete=models.PROTECT, related_name='returns')
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    condition = models.CharField(max_length=12)  # accepted / quarantine / rejected
    reason = models.CharField(max_length=500)
    inspection_note = models.CharField(max_length=1000, blank=True)


class ConsumptionEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    issue = models.ForeignKey(MaterialIssue, on_delete=models.PROTECT, related_name='consumption')
    wbs = models.ForeignKey(WbsNode, on_delete=models.PROTECT)
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    source_key = models.CharField(max_length=150, unique=True)
    at = models.DateTimeField(auto_now_add=True)


class StockRule(Envelope):
    DOC_TYPE = 'SRULE'
    RESOURCE = 'stock_adjustment'
    bin = models.ForeignKey('masters.Bin', on_delete=models.PROTECT)
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    reorder_qty = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    lot_policy = models.CharField(max_length=10, default='fifo')

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['bin','item'],name='stock_rule_bin_item')]


class PurchaseReturn(Envelope):
    """PR-08 supplier return; its reservation stays separate from posted stock."""
    DOC_TYPE = 'PRT'
    RESOURCE = 'purchase_return'
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, related_name='purchase_returns')
    reason = models.CharField(max_length=500)
    notes = models.TextField(blank=True)


class PurchaseReturnLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    purchase_return = models.ForeignKey(PurchaseReturn, on_delete=models.CASCADE, related_name='lines')
    lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, related_name='supplier_returns')
    condition = models.CharField(max_length=12, choices=[('accepted', 'Accepted'), ('rejected', 'Rejected')])
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    credit_unit_value = models.DecimalField(max_digits=18, decimal_places=6)
    dispatch_unit_cost = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['purchase_return', 'lot', 'condition'], name='purchase_return_lot_condition'),
            models.CheckConstraint(condition=models.Q(qty__gt=0), name='purchase_return_qty_positive'),
        ]


class PurchaseReturnPass(Envelope):
    """Return-specific outward authority; general PR-13 gate passes follow separately."""
    DOC_TYPE = 'RGP'
    RESOURCE = 'purchase_return_pass'
    purchase_return = models.ForeignKey(PurchaseReturn, on_delete=models.PROTECT, related_name='passes')
    direction = models.CharField(max_length=10, default='outward', editable=False)
    vehicle = models.CharField(max_length=40)
    driver_name = models.CharField(max_length=100)
    dispatch_ref = models.CharField(max_length=100)
    valid_from = models.DateTimeField()
    valid_until = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    consumed_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    gate_note = models.CharField(max_length=1000, blank=True)

    class Meta(Envelope.Meta):
        constraints = [
            models.UniqueConstraint(fields=['purchase_return'], condition=models.Q(status='active'), name='one_active_return_pass'),
            models.CheckConstraint(condition=models.Q(valid_until__gt=models.F('valid_from')), name='return_pass_valid_window'),
        ]


class PurchaseReturnCredit(Envelope):
    """One downstream credit case per dispatch; reconciliation does not move stock."""
    DOC_TYPE = 'PCR'
    RESOURCE = 'purchase_return_credit'
    purchase_return = models.OneToOneField(PurchaseReturn, on_delete=models.PROTECT, related_name='credit_case')
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, related_name='+')
    expected_amount = models.DecimalField(max_digits=18, decimal_places=2)
    credit_note_no = models.CharField(max_length=100, blank=True)
    credit_key = models.CharField(max_length=100, blank=True)
    credit_date = models.DateField(null=True, blank=True)
    credited_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    variance_reason = models.CharField(max_length=500, blank=True)

    class Meta(Envelope.Meta):
        constraints = [
            models.UniqueConstraint(fields=['entity', 'vendor', 'credit_key'], condition=~models.Q(credit_key=''), name='unique_vendor_return_credit_note'),
        ]


class MaterialTransfer(Envelope):
    DOC_TYPE = 'MTR'
    RESOURCE = 'material_transfer'
    destination_project = models.ForeignKey('core.Project', on_delete=models.PROTECT, related_name='+')
    destination_site = models.ForeignKey('core.Site', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    destination_bin = models.ForeignKey('masters.Bin', on_delete=models.PROTECT, related_name='+')
    reason = models.CharField(max_length=500)
    notes = models.TextField(blank=True)
    vehicle = models.CharField(max_length=40, blank=True)
    shipment_ref = models.CharField(max_length=100, blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    dispatched_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')


class MaterialTransferLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    transfer = models.ForeignKey(MaterialTransfer, on_delete=models.PROTECT, related_name='lines')
    lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, related_name='transfer_lines')
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    dispatch_unit_cost = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(qty__gt=0), name='transfer_qty_positive'),
            models.UniqueConstraint(fields=['transfer', 'lot'], name='transfer_unique_lot'),
        ]


class TransferTransitEvent(models.Model):
    """Append-only in-transit ledger, separate from on-hand StockEvent and reservations."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    line = models.ForeignKey(MaterialTransferLine, on_delete=models.PROTECT, related_name='transit_events')
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    kind = models.CharField(max_length=20)  # dispatched / received / loss / returned
    unit_cost = models.DecimalField(max_digits=18, decimal_places=6)
    source_key = models.CharField(max_length=150, unique=True)
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['at', 'id']


class TransferReceipt(Envelope):
    DOC_TYPE = 'TRC'
    RESOURCE = 'transfer_receipt'
    # Canonical envelope project/site are the receiving party, not the origin.
    origin_project = models.ForeignKey('core.Project', on_delete=models.PROTECT, related_name='+')
    origin_site = models.ForeignKey('core.Site', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    transfer = models.ForeignKey(MaterialTransfer, on_delete=models.PROTECT, related_name='receipts')
    receipt_ref = models.CharField(max_length=100)
    receipt_key = models.CharField(max_length=100)
    note = models.CharField(max_length=1000)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['transfer', 'receipt_key'], name='transfer_receipt_ref_unique')]


class TransferReceiptLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    receipt = models.ForeignKey(TransferReceipt, on_delete=models.PROTECT, related_name='lines')
    transfer_line = models.ForeignKey(MaterialTransferLine, on_delete=models.PROTECT, related_name='receipts')
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    condition = models.CharField(max_length=12)  # accepted / quarantine / rejected
    destination_lot = models.OneToOneField(StockLot, on_delete=models.PROTECT, null=True, blank=True, related_name='transfer_origin')

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(qty__gt=0), name='transfer_receipt_qty_positive'),
            models.UniqueConstraint(fields=['receipt', 'transfer_line'], name='transfer_receipt_unique_line'),
        ]


class TransferDiscrepancy(Envelope):
    DOC_TYPE = 'TDC'
    RESOURCE = 'transfer_discrepancy'
    destination_project = models.ForeignKey('core.Project', on_delete=models.PROTECT, related_name='+')
    destination_site = models.ForeignKey('core.Site', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    transfer_line = models.ForeignKey(MaterialTransferLine, on_delete=models.PROTECT, related_name='discrepancies')
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    resolution = models.CharField(max_length=20)  # loss / returned_to_origin
    reason = models.CharField(max_length=1000)

    class Meta(Envelope.Meta):
        constraints = [models.CheckConstraint(condition=models.Q(qty__gt=0), name='transfer_discrepancy_qty_positive')]


class MaterialGatePass(Envelope):
    """PR-13 physical gate authority, anchored to an existing authorised transaction."""
    DOC_TYPE = 'GTP'
    RESOURCE = 'gate_pass'
    source_type = models.CharField(max_length=30)  # po_in / transfer_out / transfer_in / supplier_return
    source_id = models.UUIDField()
    source_version = models.PositiveIntegerField()
    authority_key = models.CharField(max_length=180)
    direction = models.CharField(max_length=10)
    vehicle = models.CharField(max_length=40)
    driver_name = models.CharField(max_length=100)
    driver_identity = models.CharField(max_length=100)
    movement_ref = models.CharField(max_length=100)
    challan_date = models.DateField(null=True, blank=True)
    valid_from = models.DateTimeField()
    valid_until = models.DateTimeField()
    purpose = models.CharField(max_length=500)
    snapshot = models.JSONField(default=dict)
    consumed_at = models.DateTimeField(null=True, blank=True)
    consumed_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    gate_note = models.CharField(max_length=1000, blank=True)

    class Meta(Envelope.Meta):
        constraints = [
            models.UniqueConstraint(fields=['authority_key'], condition=models.Q(status__in=['draft','returned','in_review','active','consumed']), name='unique_live_gate_authority'),
            models.CheckConstraint(condition=models.Q(valid_until__gt=models.F('valid_from')), name='gate_pass_valid_window'),
        ]


class GateMovementEvent(models.Model):
    """A physical gate entry/exit is immutable and cannot be replayed through another pass."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    gate_pass = models.OneToOneField(MaterialGatePass, on_delete=models.PROTECT, related_name='movement')
    authority_key = models.CharField(max_length=180, unique=True)
    source_type = models.CharField(max_length=30)
    source_id = models.UUIDField()
    direction = models.CharField(max_length=10)
    vehicle = models.CharField(max_length=40)
    driver_name = models.CharField(max_length=100)
    proof_ids = models.JSONField(default=list)
    result_type = models.CharField(max_length=60)
    result_id = models.UUIDField()
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['at','id']


class ReservationHistoryEpoch(models.Model):
    """Historical holds before this adoption point are explicitly unknown, never fabricated."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    started_at = models.DateTimeField(default=timezone.now)


class StockReservationEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, related_name='reservation_events')
    condition = models.CharField(max_length=12)
    qty = models.DecimalField(max_digits=18, decimal_places=3)  # signed hold / release delta
    source_type = models.CharField(max_length=60)
    source_id = models.UUIDField()
    source_line_id = models.UUIDField()
    source_key = models.CharField(max_length=180, unique=True)
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['at','id']
        indexes = [models.Index(fields=['source_type','source_id']),models.Index(fields=['lot','at'])]


class StockStatement(Envelope):
    DOC_TYPE = 'SST'
    RESOURCE = 'stock_statement'
    from_date = models.DateField()
    as_of_date = models.DateField()
    period_start = models.DateTimeField()
    cutoff_at = models.DateTimeField()  # exclusive: next local midnight, or generation time for today
    warehouse = models.ForeignKey('masters.Warehouse', on_delete=models.PROTECT, null=True, blank=True)
    item = models.ForeignKey(Item, on_delete=models.PROTECT, null=True, blank=True)
    lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, null=True, blank=True)
    batch = models.CharField(max_length=100, blank=True)
    heat = models.CharField(max_length=100, blank=True)
    condition = models.CharField(max_length=12, blank=True)
    include_zero = models.BooleanField(default=False)
    summary = models.JSONField(default=dict)
    row_count = models.PositiveIntegerField(default=0)
    movement_count = models.PositiveIntegerField(default=0)
    fingerprint = models.CharField(max_length=64, blank=True)
    reservation_history_from = models.DateTimeField(null=True, blank=True)
    generated_at = models.DateTimeField(auto_now_add=True)


class StockStatementRow(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    statement = models.ForeignKey(StockStatement, on_delete=models.PROTECT, related_name='rows')
    position = models.PositiveIntegerField()
    site = models.ForeignKey('core.Site', on_delete=models.PROTECT, null=True, blank=True)
    data = models.JSONField()  # frozen labels and exact decimal strings

    class Meta:
        ordering = ['position']
        constraints = [models.UniqueConstraint(fields=['statement','position'], name='statement_row_position_unique')]


class StockStatementMovement(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    statement = models.ForeignKey(StockStatement, on_delete=models.PROTECT, related_name='movements')
    row = models.ForeignKey(StockStatementRow, on_delete=models.PROTECT, related_name='movements')
    position = models.PositiveIntegerField()
    data = models.JSONField()  # original immutable event identity / phase / values / actor / source

    class Meta:
        ordering = ['position']
        constraints = [models.UniqueConstraint(fields=['statement','position'], name='statement_movement_position_unique')]


class ReceiptAcceptanceEvent(models.Model):
    """Immutable procurement entitlement: original GRN acceptance, less accepted supplier returns."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    receipt_line = models.ForeignKey(GoodsReceiptLine, on_delete=models.PROTECT, related_name='acceptance_events')
    inspection = models.OneToOneField(QualityInspection, on_delete=models.PROTECT, null=True, blank=True)
    return_line = models.OneToOneField(PurchaseReturnLine, on_delete=models.PROTECT, null=True, blank=True)
    qty = models.DecimalField(max_digits=18, decimal_places=3)  # signed base UOM
    kind = models.CharField(max_length=20)  # qa_accept / supplier_return
    source_key = models.CharField(max_length=150, unique=True)
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['receipt_line','at'])]


class InvoiceMatchPolicy(models.Model):
    entity = models.OneToOneField('core.LegalEntity', on_delete=models.PROTECT, primary_key=True)
    version = models.PositiveIntegerField(default=1)
    rate_tolerance_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    tax_tolerance_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    freight_tolerance_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    additional_charge_limit = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    normalization = models.CharField(max_length=40, default='uppercase_alphanumeric_v1')


class MaterialBill(Envelope):
    DOC_TYPE = 'MBIL'
    RESOURCE = 'material_bill'
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT)
    invoice_no = models.CharField(max_length=100)
    invoice_key = models.CharField(max_length=100)
    invoice_reviewed = models.BooleanField(default=False)
    ocr_data = models.JSONField(default=dict)
    invoice_date = models.DateField()
    due_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    exception_reason = models.CharField(max_length=1000, blank=True)
    additional_charges = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    charge_reason = models.CharField(max_length=500, blank=True)
    retention_override = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    retention_reason = models.CharField(max_length=500, blank=True)
    tds_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    tds_reference = models.CharField(max_length=200, blank=True)
    subtotal = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    freight = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    cgst = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    sgst = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    igst = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    gross = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    retention_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    net_payable = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    match_flags = models.JSONField(default=list)
    policy_snapshot = models.JSONField(default=dict)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['entity','vendor','invoice_key'], name='unique_vendor_material_invoice')]


class MaterialBillLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bill = models.ForeignKey(MaterialBill, on_delete=models.PROTECT, related_name='lines')
    receipt_line = models.ForeignKey(GoodsReceiptLine, on_delete=models.PROTECT, related_name='bill_lines')
    qty = models.DecimalField(max_digits=18, decimal_places=3)  # original PO / GRN UOM
    rate = models.DecimalField(max_digits=18, decimal_places=4)
    freight = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    cgst = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    sgst = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    igst = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    match_snapshot = models.JSONField(default=dict)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['bill','receipt_line'], name='unique_bill_grn_line'),
                       models.CheckConstraint(condition=models.Q(qty__gt=0), name='bill_line_positive_qty')]


class MaterialBillMatch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bill = models.ForeignKey(MaterialBill, on_delete=models.PROTECT, related_name='matches')
    version = models.PositiveIntegerField()
    data = models.JSONField()
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT)
    at = models.DateTimeField(auto_now_add=True)


class MaterialBillReversal(Envelope):
    DOC_TYPE = 'MBREV'
    RESOURCE = 'material_bill'
    bill = models.ForeignKey(MaterialBill, on_delete=models.PROTECT, related_name='reversals')
    reason = models.CharField(max_length=1000)


class ProcurementApEvent(models.Model):
    """Balanced operational AP obligation / reversal; Phase E consumes the unique source event for GL."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bill = models.ForeignKey(MaterialBill, on_delete=models.PROTECT, related_name='ap_events')
    reversal = models.OneToOneField(MaterialBillReversal, on_delete=models.PROTECT, null=True, blank=True)
    source_key = models.CharField(max_length=150, unique=True)
    kind = models.CharField(max_length=10)
    entries = models.JSONField()  # goods/GRNI + input tax = vendor + retention + withholding
    debit_total = models.DecimalField(max_digits=18, decimal_places=2)
    credit_total = models.DecimalField(max_digits=18, decimal_places=2)
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(debit_total=models.F('credit_total')), name='procurement_ap_event_balanced')]


class PendingSnapshot(Envelope):
    """PR-16 dated, immutable copy of the project pending-transactions report (rows re-scoped on every read)."""
    DOC_TYPE = 'PTS'
    RESOURCE = 'pending_report'
    as_of_date = models.DateField()
    generated_at = models.DateTimeField(auto_now_add=True)
    filters = models.JSONField(default=dict)
    summary = models.JSONField(default=dict)
    rows = models.JSONField(default=list)
    row_count = models.PositiveIntegerField(default=0)
    fingerprint = models.CharField(max_length=64)
    note = models.CharField(max_length=300, blank=True)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            from core.services import DomainError
            raise DomainError('Pending-transaction snapshots are immutable', code='IMMUTABLE_SNAPSHOT', status=409)
        super().save(*args, **kwargs)


class MaterialRate(models.Model):
    """PR-19 append-only rate history. One row per quoted (at bid opening), ordered (per PO revision released) and
    invoiced (at AP posting) line, with the conversion and FX basis frozen when it was recorded. Never updated."""
    KINDS = [('quoted', 'Quoted'), ('ordered', 'Ordered'), ('invoiced', 'Invoiced')]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name='rate_history')
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, related_name='rate_history')
    kind = models.CharField(max_length=10, choices=KINDS)
    resource = models.CharField(max_length=40)  # RBAC resource of the source document
    source_id = models.UUIDField()
    source_line_id = models.UUIDField()
    document_no = models.CharField(max_length=60)
    revision = models.PositiveIntegerField(default=0)
    effective_date = models.DateField()
    currency = models.CharField(max_length=3, default='INR')
    fx_rate = models.DecimalField(max_digits=12, decimal_places=4, default=Decimal('1'))  # INR per 1 unit of currency
    fx_at = models.DateTimeField()  # when that FX rate was fixed (quote submission / AP posting)
    source_rate = models.DecimalField(max_digits=18, decimal_places=4)  # in `currency` per `source_uom`, before tax
    source_uom = models.ForeignKey(Uom, on_delete=models.PROTECT, related_name='+')
    base_uom = models.ForeignKey(Uom, on_delete=models.PROTECT, related_name='+')
    base_factor = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)  # 1 source UOM = factor × base
    rate_base_inr = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)  # INR per base UOM
    qty_base = models.DecimalField(max_digits=18, decimal_places=3, null=True, blank=True)
    tax_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0'))
    freight_inr = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal('0'))
    basis = models.CharField(max_length=500, blank=True)  # commercial basis: delivery / payment terms
    source_key = models.CharField(max_length=150, unique=True)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-effective_date', '-recorded_at']
        indexes = [models.Index(fields=['entity', 'item', 'effective_date'], name='procurement_entity__rate_idx')]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            from core.services import DomainError
            raise DomainError('Rate history is append-only', code='IMMUTABLE_RATE', status=409)
        super().save(*args, **kwargs)


class MaterialEstimate(Envelope):
    """PR-20 frozen material estimate baseline (theoretical consumption) per project. One revision is in force at a time;
    an approved revision is immutable and is superseded — never edited — by the next approved revision."""
    DOC_TYPE = 'MEST'
    RESOURCE = 'material_estimate'
    revision = models.PositiveIntegerField(default=0)
    basis = models.CharField(max_length=1000, blank=True)  # e.g. "IRC:112 / drawing GFC-R2 steel schedule, 2.5% wastage"
    approved_at = models.DateTimeField(null=True, blank=True)
    total = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal('0'))

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['project'], condition=models.Q(status='approved'), name='one_approved_estimate_per_project')]


class MaterialEstimateLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    estimate = models.ForeignKey(MaterialEstimate, on_delete=models.CASCADE, related_name='lines')
    wbs = models.ForeignKey(WbsNode, on_delete=models.PROTECT, related_name='+')
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name='+')
    qty = models.DecimalField(max_digits=18, decimal_places=3)  # item base UOM
    rate = models.DecimalField(max_digits=18, decimal_places=4)  # INR per base UOM
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    norm = models.CharField(max_length=300, blank=True)  # e.g. "120 kg/cum of pier concrete"

    class Meta:
        constraints = [models.UniqueConstraint(fields=['estimate', 'wbs', 'item'], name='estimate_line_unique'),
                       models.CheckConstraint(condition=models.Q(qty__gt=0) & models.Q(rate__gte=0), name='estimate_line_positive')]


class MisSnapshot(Envelope):
    """PR-21 dated, immutable procurement MIS publication: KPI values with their definitions, period and filters as published."""
    DOC_TYPE = 'MIS'
    RESOURCE = 'procurement_mis'
    period_from = models.DateField(null=True, blank=True)
    period_to = models.DateField()
    generated_at = models.DateTimeField(auto_now_add=True)
    filters = models.JSONField(default=dict)
    kpis = models.JSONField(default=list)
    fingerprint = models.CharField(max_length=64)
    note = models.CharField(max_length=300, blank=True)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            from core.services import DomainError
            raise DomainError('Published MIS snapshots are immutable', code='IMMUTABLE_SNAPSHOT', status=409)
        super().save(*args, **kwargs)


# ---- Client free-issue material register (govt-supplied steel / cement) ---------------------------------------------
class FreeIssueSchedule(Envelope):
    """Contract schedule of materials the client department issues free of cost: agreed quantity per material, issue rate,
    permissible wastage and penal recovery rate. Planner drafts, PM approves; approved revisions are frozen and a new
    approved revision of the same agreement (``family``) supersedes the previous one."""
    DOC_TYPE = 'FIS'
    RESOURCE = 'free_issue'
    family = models.UUIDField(default=uuid.uuid4, db_index=True)
    revision = models.PositiveIntegerField(default=0)
    department = models.CharField(max_length=200)  # e.g. "PWD NH Division-II, Jaipur"
    agreement_ref = models.CharField(max_length=120)  # agreement / LOA number
    clause = models.CharField(max_length=300, blank=True)  # e.g. "GCC clause 42 — materials issued by the department"
    depot = models.CharField(max_length=200, blank=True)  # department store issuing the material
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['family'], condition=models.Q(status='approved'), name='one_approved_free_issue_schedule')]


class FreeIssueScheduleLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    schedule = models.ForeignKey(FreeIssueSchedule, on_delete=models.CASCADE, related_name='lines')
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name='+')
    agreed_qty = models.DecimalField(max_digits=18, decimal_places=3)  # item base UOM
    issue_rate = models.DecimalField(max_digits=18, decimal_places=4)  # INR per base UOM (department issue rate)
    wastage_pct = models.DecimalField(max_digits=6, decimal_places=2, default=0)  # permissible wastage over theoretical
    penal_rate = models.DecimalField(max_digits=18, decimal_places=4)  # INR per base UOM recovered on excess / unaccounted

    class Meta:
        constraints = [models.UniqueConstraint(fields=['schedule', 'item'], name='free_issue_line_unique'),
                       models.CheckConstraint(condition=models.Q(agreed_qty__gt=0) & models.Q(issue_rate__gte=0) & models.Q(penal_rate__gte=0)
                                              & models.Q(wastage_pct__gte=0) & models.Q(wastage_pct__lte=100), name='free_issue_line_valid')]


class FreeIssueReceipt(Envelope):
    """Material received from the client department against an issue voucher; posts a client-owned lot into quarantine."""
    DOC_TYPE = 'FIR'
    RESOURCE = 'free_issue'
    family = models.UUIDField(db_index=True)
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name='+')
    voucher_no = models.CharField(max_length=80)
    voucher_key = models.CharField(max_length=80)
    voucher_date = models.DateField()
    depot = models.CharField(max_length=200, blank=True)
    vehicle = models.CharField(max_length=40, blank=True)
    voucher_qty = models.DecimalField(max_digits=18, decimal_places=3)  # as issued by the department (base UOM)
    received_qty = models.DecimalField(max_digits=18, decimal_places=3)  # counted at site (base UOM)
    bin = models.ForeignKey('masters.Bin', on_delete=models.PROTECT, related_name='+')
    batch = models.CharField(max_length=100)
    heat = models.CharField(max_length=100, blank=True)
    lot = models.OneToOneField(StockLot, on_delete=models.PROTECT, null=True, blank=True, related_name='free_issue_receipt')
    remarks = models.CharField(max_length=500, blank=True)
    flags = models.JSONField(default=list)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['family', 'item', 'voucher_key'], name='free_issue_voucher_unique'),
                       models.CheckConstraint(condition=models.Q(received_qty__gt=0) & models.Q(voucher_qty__gt=0), name='free_issue_receipt_positive')]


class FreeIssueReturn(Envelope):
    """Unused / rejected free-issue material handed back to the department against its acknowledgement."""
    DOC_TYPE = 'FIRT'
    RESOURCE = 'free_issue'
    family = models.UUIDField(db_index=True)
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name='+')
    lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, related_name='client_returns')
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    condition = models.CharField(max_length=12)  # accepted / rejected
    acknowledgement_no = models.CharField(max_length=80)
    return_date = models.DateField()
    reason = models.CharField(max_length=500)


class FreeIssueReconciliation(Envelope):
    """Periodic statement of free-issue material: theoretical requirement from work done vs actual consumption, with
    permissible wastage, excess / unaccounted quantity and penal recovery. Figures freeze at submission; PM approves."""
    DOC_TYPE = 'FIRC'
    RESOURCE = 'free_issue'
    family = models.UUIDField(db_index=True)
    schedule = models.ForeignKey(FreeIssueSchedule, on_delete=models.PROTECT, related_name='reconciliations')
    as_of = models.DateField()
    basis = models.CharField(max_length=500)  # e.g. "RA bill 05 — measured work up to 30 Nov"
    total_recovery = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    fingerprint = models.CharField(max_length=64, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)


class FreeIssueReconLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reconciliation = models.ForeignKey(FreeIssueReconciliation, on_delete=models.CASCADE, related_name='lines')
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name='+')
    theoretical_qty = models.DecimalField(max_digits=18, decimal_places=3)  # work done × norm, base UOM
    norm = models.CharField(max_length=300, blank=True)
    figures = models.JSONField(default=dict)  # frozen at submission

    class Meta:
        constraints = [models.UniqueConstraint(fields=['reconciliation', 'item'], name='free_issue_recon_line_unique'),
                       models.CheckConstraint(condition=models.Q(theoretical_qty__gte=0), name='free_issue_recon_line_valid')]


class VendorPrice(models.Model):
    """⭐ Vendor price list: a vendor's agreed / offered rate for an item, valid for a period. Reference rate for buyers
    (comparison, RFQ shortlisting, PO check) — not a purchase document; posted rate history (MaterialRate) stays separate."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.CASCADE, related_name='prices')
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name='vendor_prices')
    uom = models.ForeignKey(Uom, on_delete=models.PROTECT, related_name='+')
    rate = models.DecimalField(max_digits=18, decimal_places=2)  # INR per uom, before GST
    gst_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    brand = models.CharField(max_length=120, blank=True)
    min_qty = models.DecimalField(max_digits=18, decimal_places=3, null=True, blank=True)
    lead_days = models.PositiveIntegerField(null=True, blank=True)
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    remarks = models.CharField(max_length=300, blank=True)
    source = models.CharField(max_length=20, default='manual')  # manual / import
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+', null=True)
    updated_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+', null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['item__name', 'rate']
        indexes = [models.Index(fields=['org', 'item']), models.Index(fields=['org', 'vendor'])]
        constraints = [models.CheckConstraint(condition=models.Q(rate__gt=0), name='vendor_price_rate_pos')]


class ThirdPartyInspection(Envelope):
    """Third-party inspection request (client 2026-12-29): pick materials from pending QCs, choose tests, print a
    customisable letter for the agency, upload its report; QC passes on that report."""
    DOC_TYPE = 'TPI'
    RESOURCE = 'raw_material_qc'
    po = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, null=True, blank=True, related_name='tpi_requests')
    inspections = models.ManyToManyField(QualityInspection, related_name='tpi_requests')
    agency_name = models.CharField(max_length=200, blank=True)
    agency_address = models.TextField(blank=True)
    agency_contact = models.CharField(max_length=200, blank=True)
    place = models.CharField(max_length=200, blank=True)  # where samples are tested / witnessed
    tests = models.JSONField(default=list)  # chosen test names
    subject = models.CharField(max_length=300, blank=True)
    letter_body = models.TextField(blank=True)
    result = models.CharField(max_length=12, blank=True)  # pass / fail / partial
    report_no = models.CharField(max_length=100, blank=True)
    report_date = models.DateField(null=True, blank=True)
    remarks = models.TextField(blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)


class PoAdvance(models.Model):
    """Advance payment requested against a released PO (before / during supply); paid by accounts, deducted at final payment."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    po = models.ForeignKey("PurchaseOrder", on_delete=models.CASCADE, related_name="advances")
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    note = models.CharField(max_length=500, blank=True)
    requested_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    requested_at = models.DateTimeField(auto_now_add=True)
    payment = models.ForeignKey("accounting.VendorPayment", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    cancelled = models.BooleanField(default=False)
    status = models.CharField(max_length=12, default="requested")  # requested → approved | rejected
    decided_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["requested_at"]


class VendorDispatch(models.Model):
    """Vendor tells us the material is on the way, from the emailed PO link (no login): vehicle, driver, challan,
    quantities and photos. Store sees it on the GRN page and the GRN form pre-fills from it (client 2026-12-29)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    po = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name='vendor_dispatches')
    created_at = models.DateTimeField(auto_now_add=True)
    sender_name = models.CharField(max_length=120)
    sender_phone = models.CharField(max_length=20, blank=True)
    vehicle_no = models.CharField(max_length=20, blank=True)
    driver_name = models.CharField(max_length=120, blank=True)
    driver_phone = models.CharField(max_length=20, blank=True)
    transporter = models.CharField(max_length=160, blank=True)
    lr_no = models.CharField(max_length=60, blank=True)  # lorry receipt / bilty
    challan_no = models.CharField(max_length=60, blank=True)
    challan_date = models.DateField(null=True, blank=True)
    invoice_no = models.CharField(max_length=60, blank=True)
    eway_bill = models.CharField(max_length=30, blank=True)
    dispatch_date = models.DateField(null=True, blank=True)
    eta = models.DateField(null=True, blank=True)
    lines = models.JSONField(default=list)  # [{lineNo, item, qty, uom}]
    remarks = models.TextField(blank=True)
    file_ids = models.JSONField(default=list)  # FileObject ids stored against the PO

    class Meta:
        ordering = ['-created_at']
