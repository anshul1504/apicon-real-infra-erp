"""AS-01–06 asset management for govt bridge projects.

One asset identity per legal entity (unique tag), with cost / acquisition evidence verified by finance before it can be
commissioned. Custody is a chain of issue intervals (only one open interval per asset); disposal freezes book value and
emits a gain/loss finance event; depreciation runs post once per asset and period with reversal support; maintenance
jobs can hold the asset unavailable until a maintenance checker verifies completion. Survey / QC instruments carry
calibration validity (NABL certificate) because govt QA rejects readings from out-of-calibration instruments.
"""
from decimal import Decimal
from django.conf import settings
from django.db import models
from django.db.models import Q
from core.models import Envelope

# Default useful-life policy (years) per Companies Act 2013 Schedule II; editable per asset with a recorded basis.
CATEGORY_POLICY = {
    'survey_instrument': ('Survey instrument (total station, auto level, DGPS)', 10, True),
    'qc_lab_equipment': ('QC / lab equipment (CTM, sieve shaker, rebound hammer)', 10, True),
    'computer_it': ('Computer / laptop / tablet', 3, False),
    'server_network': ('Server / network equipment', 6, False),
    'office_equipment': ('Office equipment (printer, plotter, AC)', 5, False),
    'furniture': ('Furniture & fittings', 10, False),
    'vehicle': ('Motor vehicle (car / jeep / pickup)', 8, False),
    'formwork': ('Formwork, shuttering & staging', 12, False),
    'site_infrastructure': ('Site infrastructure (porta cabin, temporary structure)', 3, False),
    'power_equipment': ('DG set / power equipment', 15, False),
    'safety_equipment': ('Safety equipment (harness set, safety net, fire system)', 5, False),
    'tools': ('Tools & small equipment', 5, False),
    'other': ('Other', 5, False),
}
CATEGORIES = list(CATEGORY_POLICY)
METHODS = ['slm', 'wdv']
AVAILABILITY = ['available', 'reserved', 'issued', 'maintenance', 'disposed', 'not_commissioned']
CONDITIONS = ['new', 'good', 'fair', 'damaged', 'unserviceable']
RECIPIENT_TYPES = ['employee', 'subcontractor', 'site']
DISPOSAL_TYPES = ['sale', 'scrap', 'write_off']
JOB_KINDS = ['preventive', 'corrective', 'breakdown', 'calibration']
JOB_STAGES = ['logged', 'scheduled', 'in_progress', 'completed']
PRIORITIES = ['normal', 'critical']
OPEN_CUSTODY = ('in_review', 'approved', 'issued')
OPEN_JOB = ('draft', 'returned', 'rejected', 'in_review')


class Asset(Envelope):
    """AS-01 asset master. project / site hold the current home location (null project = head-office pool)."""
    DOC_TYPE = 'AST'
    RESOURCE = 'asset'
    tag = models.CharField(max_length=30)
    name = models.CharField(max_length=160)
    category = models.CharField(max_length=30)
    make = models.CharField(max_length=80, blank=True)
    model_no = models.CharField(max_length=80, blank=True)
    serial_no = models.CharField(max_length=80, blank=True)
    location = models.CharField(max_length=200, blank=True)
    custodian = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    invoice_no = models.CharField(max_length=60, blank=True)
    po_ref = models.CharField(max_length=60, blank=True)
    acquisition_date = models.DateField()
    cost = models.DecimalField(max_digits=14, decimal_places=2)  # capitalised cost incl. non-recoverable tax, freight, installation
    method = models.CharField(max_length=5, default='slm')
    life_months = models.PositiveIntegerField()
    wdv_rate = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal('0'))  # % per year, WDV only
    residual_value = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))
    policy_basis = models.CharField(max_length=300, blank=True)
    opening_accumulated = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))  # migrated assets
    opening_as_of = models.DateField(null=True, blank=True)  # date the opening accumulated depreciation is computed up to
    accumulated = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))
    dep_posted_to = models.DateField(null=True, blank=True)
    put_to_use_on = models.DateField(null=True, blank=True)
    commissioned_at = models.DateTimeField(null=True, blank=True)
    commissioned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    commission_note = models.CharField(max_length=500, blank=True)
    availability = models.CharField(max_length=20, default='not_commissioned', db_index=True)
    critical = models.BooleanField(default=False)  # critical asset: open blocking maintenance stops issue
    calibration_required = models.BooleanField(default=False)
    calibration_valid_to = models.DateField(null=True, blank=True)
    calibration_cert_no = models.CharField(max_length=60, blank=True)
    insurance_policy = models.CharField(max_length=60, blank=True)
    insurance_valid_to = models.DateField(null=True, blank=True)
    service_interval_days = models.PositiveIntegerField(null=True, blank=True)
    next_service_due = models.DateField(null=True, blank=True)
    disposed_on = models.DateField(null=True, blank=True)
    last_verified_on = models.DateField(null=True, blank=True)
    last_verification = models.CharField(max_length=20, blank=True)  # found / relocated / damaged / missing
    approved_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    archive_reason = models.CharField(max_length=500, blank=True)
    notes = models.CharField(max_length=1000, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['tag']
        constraints = [models.UniqueConstraint(fields=['entity', 'tag'], condition=~Q(status__in=['cancelled', 'rejected']), name='unique_asset_tag'),
                       models.CheckConstraint(condition=Q(cost__gt=0), name='asset_cost_positive')]

    @property
    def book_value(self): return (self.cost or 0) - (self.accumulated or 0)


class AssetIssue(Envelope):
    """AS-02 / AS-03 custody interval: reserve → approve → handover (recipient acknowledgement) → return."""
    DOC_TYPE = 'AIS'
    RESOURCE = 'asset_issue'
    asset = models.ForeignKey(Asset, on_delete=models.PROTECT, related_name='issues')
    recipient_type = models.CharField(max_length=20, default='employee')
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    recipient_vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    recipient_name = models.CharField(max_length=160)
    location = models.CharField(max_length=200, blank=True)
    purpose = models.CharField(max_length=500, blank=True)
    issue_date = models.DateField()
    due_return = models.DateField(null=True, blank=True)
    condition_out = models.CharField(max_length=20, default='good')
    accessories = models.CharField(max_length=500, blank=True)  # e.g. tripod, prism, charger
    approved_at = models.DateTimeField(null=True, blank=True)
    handed_over_at = models.DateTimeField(null=True, blank=True)
    handed_over_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    acknowledged_by = models.CharField(max_length=160, blank=True)  # recipient signature name on the issue slip
    returned_on = models.DateField(null=True, blank=True)
    condition_in = models.CharField(max_length=20, blank=True)
    damage_note = models.CharField(max_length=1000, blank=True)
    return_outcome = models.CharField(max_length=20, blank=True)  # available / maintenance
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    received_at = models.DateTimeField(null=True, blank=True)
    maintenance_job = models.ForeignKey('assets.MaintenanceJob', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta(Envelope.Meta):
        ordering = ['-issue_date', '-created_at']
        constraints = [models.UniqueConstraint(fields=['asset'], condition=Q(status__in=list(OPEN_CUSTODY)), name='one_open_custody_per_asset')]


class AssetDisposal(Envelope):
    """AS-04 sale / scrap / write-off. Book value and accumulated depreciation are frozen on submission."""
    DOC_TYPE = 'ADS'
    RESOURCE = 'asset_disposal'
    asset = models.ForeignKey(Asset, on_delete=models.PROTECT, related_name='disposals')
    disposal_type = models.CharField(max_length=20)
    value = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))  # sale proceeds / scrap value (excl. GST)
    buyer_name = models.CharField(max_length=160, blank=True)
    buyer_gstin = models.CharField(max_length=15, blank=True)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0'))
    reference = models.CharField(max_length=120, blank=True)  # auction / committee / FIR / survey report ref
    reason = models.CharField(max_length=1000)
    cost_at = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    accumulated_at = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    book_value_at = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    gain_loss = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['asset'], condition=~Q(status__in=['cancelled', 'rejected']), name='one_disposal_per_asset')]


class DepreciationRun(Envelope):
    """AS-05 period run: preview lines, checker posts, reversal returns the assets to their previous basis."""
    DOC_TYPE = 'ADR'
    RESOURCE = 'asset_depreciation'
    period_start = models.DateField()
    period_end = models.DateField()
    total = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal('0'))
    note = models.CharField(max_length=500, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    reversal_reason = models.CharField(max_length=500, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-period_start', '-created_at']


class DepreciationLine(models.Model):
    run = models.ForeignKey(DepreciationRun, on_delete=models.CASCADE, related_name='lines')
    asset = models.ForeignKey(Asset, on_delete=models.PROTECT, related_name='depreciation')
    period_start = models.DateField()
    period_end = models.DateField()
    days = models.PositiveIntegerField()
    method = models.CharField(max_length=5)
    basis = models.CharField(max_length=200)  # frozen policy: life / rate / residual used
    opening_book = models.DecimalField(max_digits=14, decimal_places=2)
    charge = models.DecimalField(max_digits=14, decimal_places=2)
    closing_book = models.DecimalField(max_digits=14, decimal_places=2)
    prev_posted_to = models.DateField(null=True, blank=True)
    posted = models.BooleanField(default=False)
    reversed = models.BooleanField(default=False)

    class Meta:
        ordering = ['asset__tag']
        constraints = [models.UniqueConstraint(fields=['asset', 'period_end'], condition=Q(posted=True), name='one_posting_per_asset_period')]


class MaintenanceJob(Envelope):
    """AS-06 preventive / corrective / calibration job. Blocking jobs keep the asset unavailable until verified."""
    DOC_TYPE = 'AMJ'
    RESOURCE = 'asset_maintenance'
    asset = models.ForeignKey(Asset, on_delete=models.PROTECT, related_name='jobs')
    kind = models.CharField(max_length=20)
    task = models.CharField(max_length=500)
    priority = models.CharField(max_length=10, default='normal')
    blocks_issue = models.BooleanField(default=True)
    stage = models.CharField(max_length=20, default='logged')
    due_date = models.DateField(null=True, blank=True)
    scheduled_on = models.DateField(null=True, blank=True)
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    started_on = models.DateField(null=True, blank=True)
    completed_on = models.DateField(null=True, blank=True)
    findings = models.CharField(max_length=2000, blank=True)
    parts_cost = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    labour_cost = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    total_cost = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    vendor_invoice = models.CharField(max_length=60, blank=True)
    calibration_cert_no = models.CharField(max_length=60, blank=True)
    calibration_valid_to = models.DateField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-created_at']


class AssetVerification(Envelope):
    """⭐ Physical verification (annual stock-take of fixed assets): list frozen at creation, each line found / missing."""
    DOC_TYPE = 'AVF'
    RESOURCE = 'asset_verification'
    as_of = models.DateField()
    note = models.CharField(max_length=500, blank=True)
    team = models.CharField(max_length=300, blank=True)  # verification committee members
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-as_of', '-created_at']


class VerificationLine(models.Model):
    verification = models.ForeignKey(AssetVerification, on_delete=models.CASCADE, related_name='lines')
    asset = models.ForeignKey(Asset, on_delete=models.PROTECT, related_name='verifications')
    expected_location = models.CharField(max_length=300, blank=True)
    expected_holder = models.CharField(max_length=160, blank=True)
    listed = models.BooleanField(default=True)  # False = found here but not on this list (expected elsewhere)
    result = models.CharField(max_length=10, default='pending')  # pending / found / missing
    condition = models.CharField(max_length=20, blank=True)
    found_location = models.CharField(max_length=300, blank=True)
    note = models.CharField(max_length=500, blank=True)
    method = models.CharField(max_length=10, blank=True)  # scan / manual
    checked_at = models.DateTimeField(null=True, blank=True)
    checked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['asset__tag']
        constraints = [models.UniqueConstraint(fields=['verification', 'asset'], name='one_line_per_asset_per_verification')]


class CompanyPolicy(Envelope):
    """⭐ POL-01 company insurance register: every policy the company holds — employees' compensation, group mediclaim /
    accident, gratuity, fire & burglary, marine cargo, contractor's all risk, public liability and vehicle / machine motor
    insurance — with insurer, agent, period, premium, sum insured, the policy copy and renewal chain.
    status: active | renewed (a newer policy replaced it) | cancelled. Expiry is derived from end_date (days left)."""
    DOC_TYPE = 'POL'
    RESOURCE = 'company_policy'
    KINDS = [('employees_compensation', "Employees' compensation"), ('group_mediclaim', 'Group mediclaim'), ('group_accident', 'Group accidental'),
             ('gratuity', 'Gratuity (LIC)'), ('fire_burglary', 'Fire & burglary'), ('marine', 'Marine cargo'), ('car', "Contractor's all risk (CAR)"),
             ('public_liability', 'Public liability'), ('motor', 'Vehicle / machine (motor)'), ('other', 'Other')]
    kind = models.CharField(max_length=30, choices=KINDS, default='other')
    title = models.CharField(max_length=200)
    policy_no = models.CharField(max_length=80, blank=True)
    insurer = models.CharField(max_length=160, blank=True)
    agent_name = models.CharField(max_length=120, blank=True)
    agent_phone = models.CharField(max_length=60, blank=True)
    covered = models.CharField(max_length=160, blank=True)  # vehicle no. / site / what the policy covers
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    premium = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    sum_insured = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    remarks = models.CharField(max_length=500, blank=True)
    renewal_of = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='renewals')

    class Meta(Envelope.Meta):
        ordering = ['end_date', 'title']
        constraints = [models.CheckConstraint(condition=Q(end_date__isnull=True) | Q(start_date__isnull=True) | Q(end_date__gte=models.F('start_date')), name='policy_end_after_start')]
