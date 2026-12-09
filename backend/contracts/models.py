"""Work Progress & Contractor Management (WK-01 → WK-10).

Work orders are versioned commitments to a sub-contractor against approved WBS / client BOQ lines. Every scope or rate
change is an approved variation that writes a new line revision; measurements resolve against the line revision
effective on the measurement date. Verified measurements are immutable — corrections are adjustment measurements —
and a measurement can sit on only one active bill allocation (database-enforced). Cash, retention and advance are
append-only ledgers so forecasts can move without touching posted values.
"""
import uuid

from django.db import models

from core.models import Envelope, Project

SHIFTS = ['day', 'night', 'general']
TRADES = ['mason', 'carpenter', 'bar_bender', 'fitter', 'welder', 'electrician', 'operator', 'rigger', 'helper', 'unskilled',
          'piling_crew', 'stressing_crew', 'launching_crew', 'surveyor', 'supervisor', 'other']
DOC_STAGES = ['contract', 'boq', 'drawing', 'measurement', 'bill', 'certificate', 'correspondence', 'other']


# ---- WK-01 Work order ----------------------------------------------------------------------------------------------
class WorkOrder(Envelope):
    DOC_TYPE = 'WO'
    RESOURCE = 'work_order'
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, related_name='work_orders')
    title = models.CharField(max_length=200)
    scope = models.TextField(blank=True)
    start_date = models.DateField()
    end_date = models.DateField()
    retention_pct = models.DecimalField(max_digits=5, decimal_places=2, default=5)
    gst_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    tds_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    advance_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0)  # mobilisation advance to the contractor
    advance_recovery_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0)  # recovered from each bill's gross
    payment_terms_days = models.PositiveIntegerField(default=30)
    dlp_months = models.PositiveIntegerField(default=12)
    ld_rate_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0)  # per week of delay, of WO value
    ld_cap_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    variation_terms = models.TextField(blank=True)
    terms_notes = models.TextField(blank=True)
    original_total = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    revision = models.PositiveIntegerField(default=0)
    approved_at = models.DateTimeField(null=True, blank=True)
    signed_ref = models.CharField(max_length=200, blank=True)
    signed_files = models.JSONField(default=list, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)
    released_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    closed_at = models.DateTimeField(null=True, blank=True)


class WorkOrderLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wo = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name='lines')
    line_no = models.PositiveIntegerField()
    wbs = models.ForeignKey('projects.WbsNode', on_delete=models.PROTECT, related_name='+')
    boq_line = models.ForeignKey('projects.BoqLine', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    element = models.ForeignKey('projects.StructureElement', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    description = models.CharField(max_length=500)
    uom = models.CharField(max_length=12)
    qty = models.DecimalField(max_digits=18, decimal_places=3)  # current authorised quantity
    rate = models.DecimalField(max_digits=18, decimal_places=2)  # current rate
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    revision = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['line_no']
        constraints = [models.UniqueConstraint(fields=['wo', 'line_no'], name='unique_wo_line_no'),
                       models.CheckConstraint(condition=models.Q(qty__gte=0, rate__gte=0), name='wo_line_qty_rate_valid')]


class WorkOrderLineRevision(models.Model):
    """Authorised quantity / rate of a line from a date. Original = revision 0; each approved variation adds one."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    line = models.ForeignKey(WorkOrderLine, on_delete=models.PROTECT, related_name='revisions')
    revision_no = models.PositiveIntegerField()
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    rate = models.DecimalField(max_digits=18, decimal_places=2)
    effective_from = models.DateField()
    variation = models.ForeignKey('WorkOrderVariation', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['revision_no']
        constraints = [models.UniqueConstraint(fields=['line', 'revision_no'], name='unique_wo_line_revision')]


class WorkOrderMilestone(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wo = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name='milestones')
    name = models.CharField(max_length=200)
    due_date = models.DateField()
    pct_of_value = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    achieved_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ['due_date']


class WorkOrderVariation(Envelope):
    DOC_TYPE = 'WOV'
    RESOURCE = 'wo_variation'
    KINDS = ['quantity', 'rate', 'new_item', 'omission', 'mixed']
    wo = models.ForeignKey(WorkOrder, on_delete=models.PROTECT, related_name='variations')
    variation_no = models.PositiveIntegerField()
    kind = models.CharField(max_length=12)
    reason = models.CharField(max_length=2000)
    client_ref = models.CharField(max_length=200, blank=True)  # client EI / variation order, when client-driven
    effective_from = models.DateField()
    delta_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['wo', 'variation_no'], name='unique_wo_variation_no'),
                       models.UniqueConstraint(fields=['wo'], condition=models.Q(status__in=['draft', 'returned', 'in_review']), name='one_open_wo_variation')]


class VariationLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    variation = models.ForeignKey(WorkOrderVariation, on_delete=models.CASCADE, related_name='lines')
    line = models.ForeignKey(WorkOrderLine, on_delete=models.PROTECT, null=True, blank=True, related_name='+')  # null = new item
    wbs = models.ForeignKey('projects.WbsNode', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    description = models.CharField(max_length=500, blank=True)
    uom = models.CharField(max_length=12, blank=True)
    qty_before = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    rate_before = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    qty_after = models.DecimalField(max_digits=18, decimal_places=3)
    rate_after = models.DecimalField(max_digits=18, decimal_places=2)
    rate_basis = models.CharField(max_length=1000, blank=True)


# ---- WK-02 Daily labour report -------------------------------------------------------------------------------------
class ContractWorker(models.Model):
    """Contractor roster (individual labour). Attendance is marked per worker and shift."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name='+')
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, related_name='+')
    name = models.CharField(max_length=120)
    trade = models.CharField(max_length=20)
    id_no = models.CharField(max_length=30)  # labour card / gate pass no.
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['trade', 'name']
        constraints = [models.UniqueConstraint(fields=['project', 'id_no'], name='unique_contract_worker_card')]


class WorkerAttendance(models.Model):
    DOC_TYPE = 'CATT'
    RESOURCE = 'contract_attendance'
    document_no = models.CharField(max_length=80, blank=True)
    org_id = property(lambda a: a.worker.project.org_id)
    entity_id = property(lambda a: a.worker.project.entity_id)
    project_id = property(lambda a: a.worker.project_id)
    site_id = property(lambda a: None)
    created_by_id = property(lambda a: a.marked_by_id)
    status = property(lambda a: 'approved' if a.approved_at else 'in_review')
    version = models.PositiveIntegerField(default=1)
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    worker = models.ForeignKey(ContractWorker, on_delete=models.PROTECT, related_name='attendance')
    date = models.DateField()
    shift = models.CharField(max_length=10)
    hours = models.DecimalField(max_digits=5, decimal_places=2, default=8)
    marked_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    marked_at = models.DateTimeField(auto_now_add=True)
    approved_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['worker', 'date', 'shift'], name='unique_worker_shift_attendance')]


class LabourReport(Envelope):
    DOC_TYPE = 'DLR'
    RESOURCE = 'labour_report'
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, related_name='+')
    work_order = models.ForeignKey(WorkOrder, on_delete=models.PROTECT, null=True, blank=True, related_name='labour_reports')
    report_date = models.DateField()
    shift = models.CharField(max_length=10)
    work_area = models.CharField(max_length=200, blank=True)
    remarks = models.TextField(blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    snapshot = models.JSONField(default=dict)  # approved daily deployment snapshot (sent to DPR)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['project', 'vendor', 'report_date', 'shift'], condition=~models.Q(status__in=['cancelled', 'rejected']),
                                               name='one_labour_report_per_vendor_shift')]


class LabourReportLine(models.Model):
    BASES = ['roster', 'aggregate']
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    report = models.ForeignKey(LabourReport, on_delete=models.CASCADE, related_name='lines')
    trade = models.CharField(max_length=20)
    basis = models.CharField(max_length=10)  # roster = individual attendance; aggregate = approved manual count
    roster_count = models.PositiveIntegerField(default=0)
    claimed_count = models.PositiveIntegerField(default=0)  # contractor's own headcount claim
    approved_count = models.PositiveIntegerField(default=0)
    man_hours = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    work_area = models.CharField(max_length=200, blank=True)
    exception = models.CharField(max_length=1000, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['report', 'trade'], name='unique_labour_report_trade')]


# ---- WK-03 Measurement book ----------------------------------------------------------------------------------------
class Measurement(Envelope):
    DOC_TYPE = 'MB'
    RESOURCE = 'measurement'
    wo = models.ForeignKey(WorkOrder, on_delete=models.PROTECT, related_name='measurements')
    line = models.ForeignKey(WorkOrderLine, on_delete=models.PROTECT, related_name='measurements')
    line_revision = models.ForeignKey(WorkOrderLineRevision, on_delete=models.PROTECT, related_name='+')
    kind = models.CharField(max_length=12, default='measurement')  # measurement / adjustment
    adjusts = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='adjustments')
    adjustment_reason = models.CharField(max_length=1000, blank=True)
    measured_on = models.DateField()
    location = models.CharField(max_length=200)
    chainage = models.CharField(max_length=40, blank=True)
    element = models.ForeignKey('projects.StructureElement', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    drawing_revision = models.ForeignKey('projects.DrawingRevision', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    rows = models.JSONField(default=list)  # [{description, nos, length, breadth, depth, qty}]
    qty = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    rate = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    prior_cumulative = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    cumulative = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')


# ---- WK-04 Completion certificate & contractor snags ---------------------------------------------------------------
class WorkOrderSnag(models.Model):
    version = models.PositiveIntegerField(default=1)
    """Snag / punch item on a work order. Blocking open snags stop certification unless an approved waiver is recorded."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wo = models.ForeignKey(WorkOrder, on_delete=models.PROTECT, related_name='snags')
    line = models.ForeignKey(WorkOrderLine, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    description = models.CharField(max_length=1000)
    location = models.CharField(max_length=200, blank=True)
    blocking = models.BooleanField(default=False)
    status = models.CharField(max_length=10, default='open')  # open / closed / waived
    raised_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    raised_at = models.DateTimeField(auto_now_add=True)
    resolution = models.CharField(max_length=1000, blank=True)
    resolved_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-raised_at']


class CompletionCertificate(Envelope):
    DOC_TYPE = 'WCC'
    RESOURCE = 'completion_certificate'
    wo = models.ForeignKey(WorkOrder, on_delete=models.PROTECT, related_name='certificates')
    kind = models.CharField(max_length=8)  # partial / final
    certified_on = models.DateField()
    remarks = models.TextField(blank=True)
    checklist = models.JSONField(default=list)
    scope = models.JSONField(default=list)  # per line: authorised / verified / % (frozen at submit and approval)
    completion_pct = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    snags = models.JSONField(default=list)  # open / waived snags at certification
    evidence = models.JSONField(default=list)  # frozen measurement + file evidence set at signature
    signed_at = models.DateTimeField(null=True, blank=True)
    signed_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['wo'], condition=models.Q(kind='final') & ~models.Q(status__in=['cancelled', 'rejected']), name='one_final_wcc')]


class SnagWaiver(Envelope):
    DOC_TYPE = 'WSW'
    RESOURCE = 'wo_snag_waiver'
    wo = models.ForeignKey(WorkOrder, on_delete=models.PROTECT, related_name='snag_waivers')
    snag = models.ForeignKey(WorkOrderSnag, on_delete=models.PROTECT, related_name='waivers')
    reason = models.CharField(max_length=2000)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['snag'], condition=models.Q(status__in=['draft','returned','in_review']), name='one_open_snag_waiver')]


# ---- WK-05 Document management -------------------------------------------------------------------------------------
class ContractDocument(Envelope):
    DOC_TYPE = 'CDOC'
    RESOURCE = 'contract_document'
    wo = models.ForeignKey(WorkOrder, on_delete=models.PROTECT, related_name='documents')
    stage = models.CharField(max_length=16)
    title = models.CharField(max_length=200)
    reference = models.CharField(max_length=120, blank=True)
    revision = models.PositiveIntegerField(default=0)
    release_to_contractor = models.BooleanField(default=False)
    linked_type = models.CharField(max_length=30, blank=True)  # measurement / contractor_bill / completion_certificate
    linked_id = models.UUIDField(null=True, blank=True)
    published_files = models.JSONField(default=list)  # frozen [{fileId, filename, revision, checksum}] of the published revision
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    history = models.JSONField(default=list)  # earlier published revisions


# ---- WK-06 Contractor invoice ---------------------------------------------------------------------------------------
class ContractorBill(Envelope):
    DOC_TYPE = 'CB'
    RESOURCE = 'contractor_bill'
    wo = models.ForeignKey(WorkOrder, on_delete=models.PROTECT, related_name='bills')
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, related_name='+')
    kind = models.CharField(max_length=8, default='ra')  # ra / final / credit
    terms_snapshot = models.JSONField(default=dict)
    reconciliation_reason = models.CharField(max_length=2000, blank=True)
    ra_no = models.PositiveIntegerField()
    invoice_no = models.CharField(max_length=100)
    invoice_key = models.CharField(max_length=100)
    bill_date = models.DateField()
    period_from = models.DateField(null=True, blank=True)
    period_to = models.DateField(null=True, blank=True)
    claimed_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)  # contractor's claim (pre-tax)
    gross = models.DecimalField(max_digits=18, decimal_places=2, default=0)  # certified measured value
    gst_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    retention_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    advance_recovery = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    tds_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    other_deductions = models.JSONField(default=list)  # [{reason, amount}] e.g. material recovery, penalty, LD
    other_total = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    net_payable = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    due_date = models.DateField(null=True, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)
    paid_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    remarks = models.TextField(blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['entity', 'vendor', 'invoice_key'], name='unique_contractor_invoice'),
                       models.UniqueConstraint(fields=['wo', 'ra_no'], name='unique_wo_ra_no')]


class BillAllocation(models.Model):
    """One verified measurement allocated to one bill. A measurement can have only one *active* allocation."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bill = models.ForeignKey(ContractorBill, on_delete=models.PROTECT, related_name='allocations')
    measurement = models.ForeignKey(Measurement, on_delete=models.PROTECT, related_name='allocations')
    claimed_qty = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    rate = models.DecimalField(max_digits=18, decimal_places=2)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['measurement'], condition=models.Q(active=True), name='one_active_bill_per_measurement')]


class ContractorApEvent(models.Model):
    """Balanced operational AP posting (bill / retention release / advance). Phase E consumes it for GL."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wo = models.ForeignKey(WorkOrder, on_delete=models.PROTECT, related_name='ap_events')
    bill = models.ForeignKey(ContractorBill, on_delete=models.PROTECT, null=True, blank=True, related_name='ap_events')
    source_key = models.CharField(max_length=150, unique=True)
    kind = models.CharField(max_length=20)
    entries = models.JSONField()
    debit_total = models.DecimalField(max_digits=18, decimal_places=2)
    credit_total = models.DecimalField(max_digits=18, decimal_places=2)
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(debit_total=models.F('credit_total')), name='contractor_ap_event_balanced')]


class WoLedgerEntry(models.Model):
    """Append-only retention and contractor-advance schedules per work order."""
    KINDS = ['retention_held', 'retention_released', 'advance_paid', 'advance_recovered', 'retention_reversed', 'recovery_reversed']
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wo = models.ForeignKey(WorkOrder, on_delete=models.PROTECT, related_name='ledger')
    bill = models.ForeignKey(ContractorBill, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    kind = models.CharField(max_length=20)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    on = models.DateField()
    reference = models.CharField(max_length=200, blank=True)
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['on', 'at']
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name='wo_ledger_positive')]


# ---- WK-07 Project cash flow ---------------------------------------------------------------------------------------
class CashMovement(models.Model):
    """Actual cleared cash (payments out / receipts in). Append-only; forecasts never alter it."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name='+')
    direction = models.CharField(max_length=3)  # in / out
    category = models.CharField(max_length=30)  # contractor / supplier / client_receipt / advance / overhead / other
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    value_date = models.DateField()
    mode = models.CharField(max_length=20, blank=True)  # NEFT / RTGS / cheque
    reference = models.CharField(max_length=200)
    party = models.CharField(max_length=200, blank=True)
    source_type = models.CharField(max_length=40, blank=True)
    source_id = models.UUIDField(null=True, blank=True)
    operation_id = models.CharField(max_length=80, unique=True)
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-value_date', '-at']
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name='cash_movement_positive')]


class CashExpectation(models.Model):
    version = models.PositiveIntegerField(default=1)
    """Expected receipt / disbursement. Moving it supersedes the row (history kept); posted cash is untouched."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name='+')
    direction = models.CharField(max_length=3)
    category = models.CharField(max_length=30)
    description = models.CharField(max_length=300)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    expected_date = models.DateField()
    source_type = models.CharField(max_length=40, blank=True)  # contractor_bill / material_bill / work_order (auto overrides)
    source_id = models.UUIDField(null=True, blank=True)
    superseded_by = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    is_active = models.BooleanField(default=True)
    note = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['expected_date']


class PublishedReport(models.Model):
    """Frozen, published cash forecast or cost-to-complete snapshot."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name='+')
    kind = models.CharField(max_length=20)  # cash_forecast / cost_to_complete
    name = models.CharField(max_length=120)
    as_of = models.DateField()
    assumptions = models.TextField(blank=True)
    data = models.JSONField()
    created_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['project', 'kind', 'name'], name='unique_published_report_name')]


# ---- WK-08 Cost to complete inputs --------------------------------------------------------------------------------
class CtcInput(models.Model):
    version = models.PositiveIntegerField(default=1)
    """Project-controls estimate of uncommitted remaining work + contingency per WBS (latest row wins; history kept)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name='+')
    wbs = models.ForeignKey('projects.WbsNode', on_delete=models.PROTECT, related_name='+')
    uncommitted = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    contingency = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    note = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-at']


class ContractorSettlement(Envelope):
    DOC_TYPE = 'CBS'
    RESOURCE = 'contractor_settlement'
    wo = models.ForeignKey(WorkOrder, on_delete=models.PROTECT, related_name='settlements')
    bill = models.ForeignKey(ContractorBill, on_delete=models.PROTECT, related_name='settlements', null=True, blank=True)
    kind = models.CharField(max_length=20)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    on = models.DateField()
    reference = models.CharField(max_length=200)
    remarks = models.TextField(blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name='contract_settlement_positive')]
