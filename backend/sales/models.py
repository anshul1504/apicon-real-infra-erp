"""SL-01–07 client sales orders, joint measurements, RA bills, submissions, certificates and collections.

Govt bridge billing: the order freezes the signed BOQ / milestone price; RA bills consume only verified joint
measurements (each once), returned bills create new revisions without touching the submitted packet, client
certificates reconcile submitted vs certified lines and raise receivable events, and receipts post once per bank reference.
"""
import uuid
from decimal import Decimal
from django.conf import settings
from django.db import models
from django.db.models import Q, F
from core.models import Envelope

BILLING_MODELS = ['item_rate', 'milestone']
RECEIPT_MODES = ['RTGS', 'NEFT', 'PFMS', 'CHEQUE', 'DD', 'OTHER']
DEDUCTIONS = [  # code, label, default basis
    ('retention', 'Retention money', 'pct'),
    ('security_deposit', 'Security deposit from bills', 'pct'),
    ('income_tax_tds', 'Income tax TDS (s.194C)', 'pct'),
    ('gst_tds', 'GST TDS (s.51 CGST)', 'pct'),
    ('labour_cess', 'BOCW labour welfare cess', 'pct'),
    ('mobilisation_advance', 'Mobilisation advance recovery', 'amount'),
    ('machinery_advance', 'Machinery advance recovery', 'amount'),
    ('liquidated_damages', 'Liquidated damages', 'amount'),
    ('other', 'Other recovery', 'amount'),
]
DEDUCTION_CODES = [d[0] for d in DEDUCTIONS]


class SalesOrder(Envelope):
    """SL-01: approved client order converted from the signed agreement; revisions never rewrite issued bill rates."""
    DOC_TYPE = 'SO'
    RESOURCE = 'sales_order'
    agreement = models.ForeignKey('projects.ClientAgreement', on_delete=models.PROTECT, related_name='sales_orders')
    boq = models.ForeignKey('projects.BillOfQuantities', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    revision = models.PositiveIntegerField(default=0)
    revision_reason = models.CharField(max_length=1000, blank=True)
    billing_model = models.CharField(max_length=12, default='item_rate')
    client_name = models.CharField(max_length=200)
    client_division = models.CharField(max_length=200, blank=True)
    client_gstin = models.CharField(max_length=15, blank=True)
    contract_ref = models.CharField(max_length=200)
    order_date = models.DateField()
    gst_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('18'))
    payment_terms_days = models.PositiveIntegerField(default=30)
    deduction_rates = models.JSONField(default=dict)  # {retention: '5', income_tax_tds: '2', gst_tds: '2', labour_cess: '1', security_deposit: '0'}
    terms = models.TextField(blank=True)
    total = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['agreement', 'revision'], name='unique_sales_order_revision'),
                       models.UniqueConstraint(fields=['agreement'], condition=Q(status='approved'), name='one_approved_sales_order'),
                       models.UniqueConstraint(fields=['agreement'], condition=Q(status__in=['draft', 'returned', 'in_review']), name='one_open_sales_order')]


class SalesOrderLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name='lines')
    key = models.CharField(max_length=40)  # stable across revisions (BOQ code key / milestone code)
    code = models.CharField(max_length=40)
    description = models.TextField()
    uom = models.CharField(max_length=20)
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    rate = models.DecimalField(max_digits=18, decimal_places=4)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    group = models.CharField(max_length=120, blank=True)  # abstract sheet grouping (e.g. Foundation / Substructure)
    boq_line = models.ForeignKey('projects.BoqLine', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    seq = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['seq', 'code']
        constraints = [models.UniqueConstraint(fields=['order', 'key'], name='unique_sales_order_line_key'),
                       models.CheckConstraint(condition=Q(qty__gt=0, rate__gte=0), name='sales_order_line_valid')]


class ClientMeasurement(Envelope):
    """Joint measurement / milestone achievement verified before any client bill may consume it."""
    DOC_TYPE = 'JMR'
    RESOURCE = 'client_measurement'
    agreement = models.ForeignKey('projects.ClientAgreement', on_delete=models.PROTECT, related_name='client_measurements')
    line_key = models.CharField(max_length=40)
    line_snapshot = models.JSONField(default=dict)  # code, description, uom at capture
    measured_on = models.DateField()
    location = models.CharField(max_length=300)
    chainage = models.CharField(max_length=60, blank=True)
    rows = models.JSONField(default=list)  # [{description, nos, length, breadth, depth, qty}]
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    joint_ref = models.CharField(max_length=200)  # JMR / IE-AE letter / MB page reference
    client_witness = models.CharField(max_length=200, blank=True)
    remarks = models.TextField(blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')

    class Meta(Envelope.Meta):
        constraints = [models.CheckConstraint(condition=Q(qty__gt=0), name='client_measurement_positive')]


class RaBill(Envelope):
    """SL-02/03: running account bill revision; abstract snapshot is frozen at approval."""
    DOC_TYPE = 'RAB'
    RESOURCE = 'ra_bill'
    agreement = models.ForeignKey('projects.ClientAgreement', on_delete=models.PROTECT, related_name='ra_bills')
    order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, related_name='bills')
    ra_no = models.PositiveIntegerField()
    revision = models.PositiveIntegerField(default=0)
    kind = models.CharField(max_length=8, default='ra')  # ra / final
    bill_date = models.DateField()
    period_from = models.DateField(null=True, blank=True)
    period_to = models.DateField(null=True, blank=True)
    prior_gross = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    gross = models.DecimalField(max_digits=18, decimal_places=2, default=0)  # value of work this bill
    cumulative_gross = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    pv_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    pv_claims = models.JSONField(default=list)
    taxable = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    gst_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    gst_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    invoice_total = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    deductions = models.JSONField(default=list)  # [{code,label,basis,rate,amount,reason}]
    deduction_total = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    net_receivable = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    extra_deductions = models.JSONField(default=list)  # maker-entered [{code,amount,reason}]
    abstract_snapshot = models.JSONField(default=dict)
    abstract_hash = models.CharField(max_length=64, blank=True)
    remarks = models.TextField(blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    # ⭐ GST e-invoice (IRP): IRN, acknowledgement and the signed QR string returned by the portal
    irn = models.CharField(max_length=64, blank=True)
    irn_ack_no = models.CharField(max_length=20, blank=True)
    irn_ack_date = models.DateTimeField(null=True, blank=True)
    irn_signed_qr = models.TextField(blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['agreement', 'ra_no', 'revision'], name='unique_ra_bill_revision'),
                       models.UniqueConstraint(fields=['agreement', 'ra_no'], condition=~Q(status__in=['superseded', 'cancelled', 'rejected']), name='one_live_ra_bill_revision')]


class RaBillLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bill = models.ForeignKey(RaBill, on_delete=models.CASCADE, related_name='lines')
    line_key = models.CharField(max_length=40)
    code = models.CharField(max_length=40)
    description = models.TextField()
    uom = models.CharField(max_length=20)
    group = models.CharField(max_length=120, blank=True)
    rate = models.DecimalField(max_digits=18, decimal_places=4)
    rate_order_revision = models.PositiveIntegerField(default=0)
    ordered_qty = models.DecimalField(max_digits=18, decimal_places=3)
    prior_qty = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    current_qty = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    reclaimed_qty = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    cumulative_qty = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    prior_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    current_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    cumulative_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    sources = models.JSONField(default=list)  # [{measurementId, documentNo, qty, measuredOn, jointRef}] / [{withheldId,...}]
    seq = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['seq', 'code']
        constraints = [models.UniqueConstraint(fields=['bill', 'line_key'], name='unique_ra_bill_line')]


class ClientBillAllocation(models.Model):
    """One verified joint measurement consumed by one live bill revision (SL-02 acceptance)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bill = models.ForeignKey(RaBill, on_delete=models.PROTECT, related_name='allocations')
    measurement = models.ForeignKey(ClientMeasurement, on_delete=models.PROTECT, related_name='allocations')
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    active = models.BooleanField(default=True)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['measurement'], condition=Q(active=True), name='one_live_client_bill_per_measurement')]


class BillSubmission(models.Model):
    """SL-04: immutable submission packet of one approved bill revision; acknowledgement / return are one-time facts."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, related_name='+')
    bill = models.OneToOneField(RaBill, on_delete=models.PROTECT, related_name='submission')
    document_no = models.CharField(max_length=40)
    status = models.CharField(max_length=20, default='submitted')  # submitted / acknowledged / returned / certified
    submitted_on = models.DateField()
    recipient = models.CharField(max_length=200)
    recipient_office = models.CharField(max_length=300)
    letter_ref = models.CharField(max_length=200)
    mode = models.CharField(max_length=40, default='hand_delivery')  # hand_delivery / speed_post / email / portal
    packet = models.JSONField()
    packet_hash = models.CharField(max_length=64)
    evidence = models.JSONField(default=list)
    acknowledged_on = models.DateField(null=True, blank=True)
    ack_ref = models.CharField(max_length=200, blank=True)
    returned_on = models.DateField(null=True, blank=True)
    return_reason = models.TextField(blank=True)
    return_ref = models.CharField(max_length=200, blank=True)
    next_revision = models.ForeignKey(RaBill, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    history = models.JSONField(default=list)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    version = models.PositiveIntegerField(default=1)

    RESOURCE = 'ra_bill'


class ClientCertificate(Envelope):
    """SL-05: engineer-certified bill; partial certification keeps withheld lines open for follow-up."""
    DOC_TYPE = 'CCB'
    RESOURCE = 'client_certificate'
    agreement = models.ForeignKey('projects.ClientAgreement', on_delete=models.PROTECT, related_name='client_certificates')
    bill = models.ForeignKey(RaBill, on_delete=models.PROTECT, related_name='certificates')
    submission = models.ForeignKey(BillSubmission, on_delete=models.PROTECT, related_name='certificates')
    corrects = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='corrections')
    cert_no = models.CharField(max_length=100)
    cert_key = models.CharField(max_length=100)
    cert_date = models.DateField()
    certified_by_name = models.CharField(max_length=200)  # EE / AE / IE signatory
    correction_reason = models.TextField(blank=True)
    certified_gross = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    withheld_gross = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    pv_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    gst_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    deductions = models.JSONField(default=list)
    deduction_total = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    net_certified = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    retention_held = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    due_date = models.DateField(null=True, blank=True)
    remarks = models.TextField(blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['agreement', 'cert_key'], name='unique_client_cert_no'),
                       models.UniqueConstraint(fields=['bill'], condition=Q(status__in=['draft', 'returned', 'in_review']), name='one_open_client_certificate'),
                       models.UniqueConstraint(fields=['bill'], condition=Q(status='approved'), name='one_effective_client_certificate')]


class CertificateLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    certificate = models.ForeignKey(ClientCertificate, on_delete=models.CASCADE, related_name='lines')
    line_key = models.CharField(max_length=40)
    code = models.CharField(max_length=40)
    description = models.TextField()
    uom = models.CharField(max_length=20)
    rate = models.DecimalField(max_digits=18, decimal_places=4)
    submitted_qty = models.DecimalField(max_digits=18, decimal_places=3)
    certified_qty = models.DecimalField(max_digits=18, decimal_places=3)
    withheld_qty = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    withheld_reason = models.CharField(max_length=1000, blank=True)
    certified_amount = models.DecimalField(max_digits=18, decimal_places=2)
    withheld_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    seq = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['seq', 'code']
        constraints = [models.UniqueConstraint(fields=['certificate', 'line_key'], name='unique_certificate_line'),
                       models.CheckConstraint(condition=Q(certified_qty__gte=0, withheld_qty__gte=0), name='certificate_line_non_negative')]


class WithheldItem(models.Model):
    """Uncertified portion kept visible until reclaimed in a later bill or written off with a reason."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, related_name='+')
    agreement = models.ForeignKey('projects.ClientAgreement', on_delete=models.PROTECT, related_name='+')
    certificate = models.ForeignKey(ClientCertificate, on_delete=models.PROTECT, related_name='withheld_items')
    line_key = models.CharField(max_length=40)
    code = models.CharField(max_length=40)
    description = models.TextField()
    uom = models.CharField(max_length=20)
    qty = models.DecimalField(max_digits=18, decimal_places=3)
    rate = models.DecimalField(max_digits=18, decimal_places=4)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    reason = models.CharField(max_length=1000)
    status = models.CharField(max_length=12, default='open')  # open / reclaimed / written_off / superseded
    reclaimed_by = models.ForeignKey(RaBill, on_delete=models.PROTECT, null=True, blank=True, related_name='reclaims')
    closed_note = models.CharField(max_length=1000, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    at = models.DateTimeField(auto_now_add=True)


class ClientReceipt(Envelope):
    """SL-07: bank receipt allocated across certified bills; excess is on-account credit; posts once per bank reference."""
    DOC_TYPE = 'CRC'
    RESOURCE = 'client_receipt'
    agreement = models.ForeignKey('projects.ClientAgreement', on_delete=models.PROTECT, related_name='client_receipts')
    bank_ref = models.CharField(max_length=100)
    bank_ref_key = models.CharField(max_length=100)
    received_on = models.DateField()
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    mode = models.CharField(max_length=10, default='RTGS')
    bank_account = models.CharField(max_length=200)
    payer = models.CharField(max_length=200, blank=True)
    remarks = models.TextField(blank=True)
    duplicate_of = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    duplicate_note = models.CharField(max_length=1000, blank=True)
    allocated = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    on_account = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    credit_applied = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    posted_at = models.DateTimeField(null=True, blank=True)
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    reconciled_on = models.DateField(null=True, blank=True)
    statement_ref = models.CharField(max_length=200, blank=True)
    reconciled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    reversed_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['entity', 'bank_ref_key'], condition=Q(status='posted'), name='one_posted_receipt_per_bank_ref'),
                       models.CheckConstraint(condition=Q(amount__gt=0), name='client_receipt_positive')]


class ReceiptAllocation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    receipt = models.ForeignKey(ClientReceipt, on_delete=models.PROTECT, related_name='allocations')
    certificate = models.ForeignKey(ClientCertificate, on_delete=models.PROTECT, related_name='receipt_allocations')
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    kind = models.CharField(max_length=10, default='receipt')  # receipt / credit (on-account applied later)
    active = models.BooleanField(default=True)  # becomes effective only when the receipt is posted
    effective = models.BooleanField(default=False)
    applied_on = models.DateField(null=True, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name='receipt_allocation_positive')]


class ReceiptReversal(Envelope):
    """Reversal of a posted receipt keeps the original posting and adds a separately approved negative history."""
    DOC_TYPE = 'CRV'
    RESOURCE = 'client_receipt'
    receipt = models.ForeignKey(ClientReceipt, on_delete=models.PROTECT, related_name='reversals')
    reason = models.TextField()
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['receipt'], condition=~Q(status__in=['cancelled', 'rejected']), name='one_live_receipt_reversal')]


class ReceivableEvent(models.Model):
    """Balanced operational AR source event (certificate / receipt / reversal). Phase E consumes these for the GL."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, related_name='+')
    agreement = models.ForeignKey('projects.ClientAgreement', on_delete=models.PROTECT, related_name='+')
    certificate = models.ForeignKey(ClientCertificate, on_delete=models.PROTECT, null=True, blank=True, related_name='ar_events')
    receipt = models.ForeignKey(ClientReceipt, on_delete=models.PROTECT, null=True, blank=True, related_name='ar_events')
    source_key = models.CharField(max_length=160, unique=True)
    kind = models.CharField(max_length=24)
    on = models.DateField()
    entries = models.JSONField()
    debit_total = models.DecimalField(max_digits=18, decimal_places=2)
    credit_total = models.DecimalField(max_digits=18, decimal_places=2)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(debit_total=F('credit_total')), name='receivable_event_balanced')]
