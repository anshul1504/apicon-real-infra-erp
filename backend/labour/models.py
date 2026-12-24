"""LB-01–07 labour management for govt bridge sites.

Worker master keeps minimal identity (masked ID + salted hash for dedupe), BOCW registration and safety induction;
trades are entity-level categories snapshotted on attendance and wages; rate cards resolve by explicit precedence;
attendance is confirmed per shift without overlaps; wage runs freeze hours + rates and create payables only when the
company pays directly (contractor-paid labour is memo cost, never a second accrual); payment attempts reconcile
success / failure per obligation.
"""
import uuid
from decimal import Decimal
from django.conf import settings
from django.db import models
from django.db.models import Q
from core.models import Envelope

CATEGORIES = ['unskilled', 'semi_skilled', 'skilled', 'highly_skilled']
WAGE_UNITS = ['day', 'hour', 'month']
ID_TYPES = ['aadhaar', 'voter_id', 'pan', 'driving_licence', 'labour_card', 'passport', 'other']
GENDERS = ['male', 'female', 'other']
PAY_MODES = ['bank', 'upi', 'cash']
SHIFTS = ['day', 'night', 'general']
RESPONSIBILITY = ['direct', 'contractor']
LIVE = ('draft', 'returned', 'in_review', 'approved')


class LabourTrade(Envelope):
    """LB-02 trade / category with skill grade and wage unit; archived trades stay linked to history."""
    DOC_TYPE = 'LTR'
    RESOURCE = 'labour_trade'
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=120)
    category = models.CharField(max_length=20)  # minimum-wages skill category
    skill_grade = models.CharField(max_length=20, blank=True)  # e.g. Grade I / II / Helper
    wage_unit = models.CharField(max_length=10, default='day')
    dlr_trade = models.CharField(max_length=20, blank=True)  # maps to WK-02 deployment trade
    description = models.CharField(max_length=500, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    archive_reason = models.CharField(max_length=500, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['code']
        constraints = [models.UniqueConstraint(fields=['entity', 'code'], condition=~Q(status__in=['cancelled', 'rejected']), name='unique_labour_trade_code')]


class LabourWorker(Envelope):
    """LB-01 worker. project / site / trade / contractor mirror the current effective assignment."""
    DOC_TYPE = 'LBW'
    RESOURCE = 'labour_worker'
    name = models.CharField(max_length=120)
    father_name = models.CharField(max_length=120, blank=True)
    gender = models.CharField(max_length=10, blank=True)
    birth_year = models.PositiveIntegerField(null=True, blank=True)
    mobile = models.CharField(max_length=15, blank=True)
    id_type = models.CharField(max_length=20)
    id_last4 = models.CharField(max_length=4)
    id_hash = models.CharField(max_length=64, db_index=True)  # salted per org; full ID number is never stored
    contractor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, null=True, blank=True, related_name='+')  # null = departmental
    trade = models.ForeignKey(LabourTrade, on_delete=models.PROTECT, related_name='workers')
    bocw_reg_no = models.CharField(max_length=40, blank=True)
    bocw_valid_to = models.DateField(null=True, blank=True)
    induction_on = models.DateField(null=True, blank=True)
    induction_valid_to = models.DateField(null=True, blank=True)
    pay_mode = models.CharField(max_length=10, default='bank')
    bank_last4 = models.CharField(max_length=4, blank=True)
    ifsc = models.CharField(max_length=11, blank=True)
    upi_id = models.CharField(max_length=80, blank=True)
    pf_applicable = models.BooleanField(default=False)
    uan = models.CharField(max_length=12, blank=True)
    esi_applicable = models.BooleanField(default=False)
    active_from = models.DateField(null=True, blank=True)
    deactivated_on = models.DateField(null=True, blank=True)
    deactivation_reason = models.CharField(max_length=500, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['org', 'id_hash'], condition=~Q(status__in=['cancelled', 'rejected']), name='unique_labour_worker_identity')]


class WorkerAssignment(models.Model):
    """Effective-dated site / trade / contractor history; transfers close the previous row."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    worker = models.ForeignKey(LabourWorker, on_delete=models.CASCADE, related_name='assignments')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, related_name='+')
    site = models.ForeignKey('core.Site', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    trade = models.ForeignKey(LabourTrade, on_delete=models.PROTECT, related_name='+')
    contractor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    kind = models.CharField(max_length=20)  # onboard / transfer / deactivate / reactivate
    reason = models.CharField(max_length=500, blank=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['effective_from', 'at']


class LabourRate(Envelope):
    """LB-03 dated rate card. precedence: 6 site+contractor, 5 project+contractor, 4 contractor, 3 site, 2 project, 1 entity."""
    DOC_TYPE = 'LRT'
    RESOURCE = 'labour_rate'
    trade = models.ForeignKey(LabourTrade, on_delete=models.PROTECT, related_name='rates')
    contractor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    precedence = models.PositiveSmallIntegerField(default=1)
    rate = models.DecimalField(max_digits=12, decimal_places=2)
    unit = models.CharField(max_length=10, default='day')
    normal_hours = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal('8'))  # hours in a paid day
    ot_multiplier = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal('2'))  # statutory double rate
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    basis = models.CharField(max_length=300, blank=True)  # e.g. Central minimum wages + VDA notification ref
    rate_version = models.PositiveIntegerField(default=1)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-precedence', '-valid_from']
        constraints = [models.CheckConstraint(condition=Q(rate__gt=0), name='labour_rate_positive')]


class AttendanceSheet(Envelope):
    """LB-04 shift roster for one site + contractor; approval confirms (publishes) hours and headcount."""
    DOC_TYPE = 'LAT'
    RESOURCE = 'labour_attendance'
    contractor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    work_date = models.DateField()
    shift = models.CharField(max_length=10)
    shift_start = models.TimeField()
    shift_end = models.TimeField()
    source = models.CharField(max_length=12, default='manual')  # qr_roster / manual
    work_area = models.CharField(max_length=200, blank=True)
    remarks = models.TextField(blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    # GPS of the supervisor's phone at the last create / save (ok / outside / denied / not_checked vs the site geofence)
    marked_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    marked_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    marked_location = models.CharField(max_length=12, blank=True)
    marked_distance_m = models.PositiveIntegerField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-work_date']


class AttendanceLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sheet = models.ForeignKey(AttendanceSheet, on_delete=models.CASCADE, related_name='lines')
    basis = models.CharField(max_length=10, default='roster')  # roster = named worker; aggregate = crew count
    worker = models.ForeignKey(LabourWorker, on_delete=models.PROTECT, null=True, blank=True, related_name='attendance')
    trade = models.ForeignKey(LabourTrade, on_delete=models.PROTECT, related_name='+')
    trade_code = models.CharField(max_length=20)  # LB-02 snapshot
    trade_name = models.CharField(max_length=120)
    category = models.CharField(max_length=20)
    present = models.BooleanField(default=True)
    time_in = models.TimeField(null=True, blank=True)
    time_out = models.TimeField(null=True, blank=True)
    hours = models.DecimalField(max_digits=5, decimal_places=2, default=0)  # normal hours
    ot_hours = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    headcount = models.PositiveIntegerField(default=1)
    capture = models.CharField(max_length=10, default='manual')  # qr / manual
    correction_reason = models.CharField(max_length=500, blank=True)
    # GPS of the QR scan (supervisor's phone)
    lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    location = models.CharField(max_length=12, blank=True)
    distance_m = models.PositiveIntegerField(null=True, blank=True)
    wage_line = models.ForeignKey('WageLine', on_delete=models.SET_NULL, null=True, blank=True, related_name='attendance')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['sheet', 'worker'], condition=Q(worker__isnull=False), name='unique_attendance_worker'),
                       models.UniqueConstraint(fields=['sheet', 'trade'], condition=Q(basis='aggregate'), name='unique_attendance_crew_trade')]


class WageRun(Envelope):
    """LB-05 wage sheet for a project period and payment responsibility."""
    DOC_TYPE = 'LWR'
    RESOURCE = 'labour_wage'
    contractor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    period_from = models.DateField()
    period_to = models.DateField()
    responsibility = models.CharField(max_length=12, default='direct')  # direct = company pays workers; contractor = memo cost only
    pf_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('12'))
    esi_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.75'))
    gross = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    deductions = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    net = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    blocked_lines = models.PositiveIntegerField(default=0)
    frozen_at = models.DateTimeField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    remarks = models.TextField(blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-period_to']


class WageLine(models.Model):
    """One worker (or crew trade) per run; blocked lines carry an exception and no amount."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(WageRun, on_delete=models.CASCADE, related_name='lines')
    worker = models.ForeignKey(LabourWorker, on_delete=models.PROTECT, null=True, blank=True, related_name='wage_lines')
    trade = models.ForeignKey(LabourTrade, on_delete=models.PROTECT, related_name='+')
    trade_code = models.CharField(max_length=20)
    trade_name = models.CharField(max_length=120)
    category = models.CharField(max_length=20)
    headcount = models.PositiveIntegerField(default=1)
    days = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    hours = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    ot_hours = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    rate_card = models.ForeignKey(LabourRate, on_delete=models.PROTECT, null=True, blank=True, related_name='consumed_by')
    rate = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    unit = models.CharField(max_length=10, blank=True)
    ot_multiplier = models.DecimalField(max_digits=4, decimal_places=2, default=0)
    basic = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    ot_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    gross = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    pf = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    esi = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    advance = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    other_deduction = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    deduction_note = models.CharField(max_length=300, blank=True)
    net = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    exception = models.CharField(max_length=30, blank=True)  # NO_RATE / NO_PAYMENT_DETAILS / CREW_DIRECT_PAY
    exception_note = models.CharField(max_length=300, blank=True)
    payable = models.BooleanField(default=False)  # direct responsibility + approved + not blocked
    paid = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        ordering = ['trade_code', 'id']


class PaymentBatch(Envelope):
    """LB-06 disbursement of approved direct wage obligations."""
    DOC_TYPE = 'LPB'
    RESOURCE = 'labour_payment'
    run = models.ForeignKey(WageRun, on_delete=models.PROTECT, related_name='batches')
    mode = models.CharField(max_length=10, default='bank')
    bank_account = models.CharField(max_length=120, blank=True)  # company debit account label
    pay_date = models.DateField()
    total = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    paid_total = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    approved_at = models.DateTimeField(null=True, blank=True)
    remarks = models.TextField(blank=True)


class PaymentLine(models.Model):
    """Obligation identity inside a batch; retries add attempts, never new lines."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(PaymentBatch, on_delete=models.CASCADE, related_name='lines')
    wage_line = models.ForeignKey(WageLine, on_delete=models.PROTECT, related_name='payments')
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    state = models.CharField(max_length=10, default='pending')  # pending / success / failed

    class Meta:
        constraints = [models.UniqueConstraint(fields=['batch', 'wage_line'], name='unique_payment_obligation'),
                       models.CheckConstraint(condition=Q(amount__gt=0), name='labour_payment_positive')]


class PaymentAttempt(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    line = models.ForeignKey(PaymentLine, on_delete=models.CASCADE, related_name='attempts')
    attempt_no = models.PositiveIntegerField()
    outcome = models.CharField(max_length=10)  # success / failed
    reference = models.CharField(max_length=60, blank=True)  # UTR / bank ref / cash voucher
    reason = models.CharField(max_length=300, blank=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['attempt_no']
        constraints = [models.UniqueConstraint(fields=['line', 'attempt_no'], name='unique_payment_attempt_no')]


class MinimumWage(models.Model):
    """⭐ Notified minimum wage (basic + VDA) per skill category; project row overrides the company row (site state differs).
    Rate cards below it cannot be submitted or approved (Minimum Wages Act / Code on Wages)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    category = models.CharField(max_length=20)
    per_day = models.DecimalField(max_digits=10, decimal_places=2)
    valid_from = models.DateField()
    reference = models.CharField(max_length=200, blank=True)  # state + notification no. / date
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['category', '-valid_from']
