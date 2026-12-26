"""Phase E statements, tax working papers, forecasts and Tally export batches (imported by accounting.models)."""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.models import Envelope


class FinancialStatement(Envelope):
    """AC-07 / 09 / 10 / ⭐ project P&L signed snapshot: figures frozen at approval; a later change needs a new statement."""
    DOC_TYPE = 'FST'
    RESOURCE = 'financial_statement'
    kind = models.CharField(max_length=12)  # pnl / bs / cf / project_pnl
    period_start = models.DateField()
    period_end = models.DateField()
    data = models.JSONField(default=dict)
    generated_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=500, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)


class TaxWorkingPaper(Envelope):
    """AC-06 GST / ⭐ TDS monthly working paper snapshot, reviewed and approved with unresolved rows kept visible."""
    DOC_TYPE = 'TXW'
    RESOURCE = 'tax_working'
    kind = models.CharField(max_length=6)  # gst / tds
    period_start = models.DateField()
    period_end = models.DateField()
    data = models.JSONField(default=dict)
    generated_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=1000, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['entity', 'kind', 'period_start'], condition=Q(status='approved'), name='one_approved_tax_paper_per_month')]


class ForecastScenario(Envelope):
    """AC-11 cash forecast scenario — kept apart from the ledger; approved versions are frozen and revised by copy."""
    DOC_TYPE = 'FCS'
    RESOURCE = 'cash_forecast'
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=12, default='base')  # base / optimistic / stress
    actual_cutoff = models.DateField()
    horizon_start = models.DateField()
    horizon_months = models.PositiveSmallIntegerField(default=6)
    assumptions = models.TextField(blank=True)
    lines = models.JSONField(default=list, blank=True)  # [{month, category, projectId, amount, driver, note}]
    drivers_imported_at = models.DateTimeField(null=True, blank=True)
    revision_no = models.PositiveIntegerField(default=1)
    revises = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='revisions')
    is_baseline = models.BooleanField(default=False)
    approved_at = models.DateTimeField(null=True, blank=True)


class TallyLedgerMap(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    account = models.OneToOneField('accounting.GlAccount', on_delete=models.CASCADE, related_name='tally_map')
    tally_name = models.CharField(max_length=200)
    tally_group = models.CharField(max_length=120, blank=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now=True)


class TallyBatch(Envelope):
    """TL-01 versioned export batch with control totals and the Tally import acknowledgement."""
    DOC_TYPE = 'TLX'
    RESOURCE = 'tally_export'
    period_start = models.DateField()
    period_end = models.DateField()
    kind = models.CharField(max_length=6, default='full')  # full / delta
    base = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='deltas')
    note = models.CharField(max_length=500, blank=True)
    dry_run = models.JSONField(default=dict, blank=True)
    control = models.JSONField(default=dict, blank=True)
    frozen_at = models.DateTimeField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    exported_at = models.DateTimeField(null=True, blank=True)
    export_count = models.PositiveIntegerField(default=0)
    ack_ref = models.CharField(max_length=200, blank=True)
    ack_at = models.DateTimeField(null=True, blank=True)
    ack_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    reconciliation = models.JSONField(default=dict, blank=True)


class TallyBatchItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(TallyBatch, on_delete=models.CASCADE, related_name='items')
    voucher = models.ForeignKey('accounting.Voucher', on_delete=models.PROTECT, related_name='tally_items')
    voucher_uid = models.CharField(max_length=40)
    vtype = models.CharField(max_length=10, blank=True)
    checksum = models.CharField(max_length=16, blank=True)
    lines = models.JSONField(default=list, blank=True)
    live = models.BooleanField(default=True)
    status = models.CharField(max_length=10, default='pending')  # pending / accepted / rejected
    tally_no = models.CharField(max_length=60, blank=True)
    error = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['voucher'], condition=Q(live=True), name='one_live_tally_item_per_voucher')]


class ComplianceFiling(models.Model):
    """⭐ Statutory compliance calendar: a return / deposit marked done for a period (ack / challan no. kept for audit)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    form = models.CharField(max_length=20)  # gstr1 / gstr3b / tds_challan / pf_ecr / esi / pt / q26 / q24 / f16a / adv_tax / f16 / gstr9 / tax_audit / itr
    period = models.DateField()  # first day of the month / quarter / FY the filing is for
    filed_on = models.DateField()
    ack_no = models.CharField(max_length=60, blank=True)
    amount = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)
    filed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['entity', 'form', 'period'], name='unique_compliance_filing')]


class RcmEntry(models.Model):
    """⭐ GST reverse charge (sec 9(3)/9(4)): GTA freight, advocate fees, security, vehicle hire, sponsorship, govt services, unregistered
    suppliers — tax paid in cash by us (GSTR-3B 3.1(d)), self-invoice kept, ITC claimed back in 4A(3) where eligible."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    self_invoice_no = models.CharField(max_length=40)
    supply_date = models.DateField()
    category = models.CharField(max_length=20)
    supplier = models.CharField(max_length=200)
    supplier_gstin = models.CharField(max_length=15, blank=True)
    supplier_state = models.CharField(max_length=2, blank=True)  # GST state code when unregistered
    invoice_ref = models.CharField(max_length=60, blank=True)
    taxable = models.DecimalField(max_digits=16, decimal_places=2)
    rate = models.DecimalField(max_digits=5, decimal_places=2)
    igst = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    cgst = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    sgst = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    itc_eligible = models.BooleanField(default=True)
    paid_challan = models.CharField(max_length=40, blank=True)
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-supply_date', '-created_at']
        constraints = [models.UniqueConstraint(fields=['entity', 'self_invoice_no'], name='unique_rcm_self_invoice')]


class TallyImport(models.Model):
    """⭐ TL-02 one Tally XML upload (masters or day book): parsed rows kept for preview, then applied once."""
    KINDS = ['masters', 'vouchers']
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    kind = models.CharField(max_length=10)
    file_name = models.CharField(max_length=200)
    status = models.CharField(max_length=10, default='ready')  # ready / applying / applied / failed
    summary = models.JSONField(default=dict)
    data = models.JSONField(default=list)
    result = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    applied_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
