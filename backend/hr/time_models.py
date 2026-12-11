"""HR-10 / 11 / 13 time: shifts, holidays, punches, attendance days, regularisation, monthly freeze, leave ledger, OT / comp-off.

Bridge-site rules: punches come from the site QR (or an approved fallback) and carry the project / site at that moment, so a
mid-month transfer keeps attendance attributed to the old site; denied location is an exception (or a block) per company
policy; only one open punch per employee. Leave balances are a signed ledger (credit, reserve, release, consume, lapse) —
never an overwritten number. Overtime is checked against attendance and one hour can be paid or credited as comp-off,
not both (unless policy explicitly allows it). ⭐ Night shifts for concrete pours, OT at 2× (Factories Act s.59 / BOCW s.29).
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.models import Envelope

Z = Decimal('0')
DAY_STATUS = ['present', 'half_day', 'absent', 'leave', 'holiday', 'weekly_off', 'missing_punch', 'pending', 'not_employed']
PUNCH_SOURCES = ['qr', 'web', 'supervisor', 'regularization', 'on_duty']
LOCATION = ['ok', 'outside', 'denied', 'not_checked', 'approved']
REG_KINDS = ['missing_punch', 'forgot_in', 'on_duty', 'location', 'correction']
SESSIONS = ['full', 'first_half', 'second_half']
ACCRUALS = ['yearly', 'monthly', 'none']
INSUFFICIENT = ['block', 'lop', 'hr']
LEDGER_KINDS = ['opening', 'accrual', 'carry', 'credit', 'adjust', 'reserve', 'release', 'consume', 'reverse', 'lapse']
COMPENSATION = ['pay', 'comp_off', 'split']
HOLIDAY_KINDS = ['national', 'festival', 'restricted', 'local']


class Shift(models.Model):
    """Shift master per company. Overnight when end <= start (⭐ night pours)."""
    RESOURCE = 'attendance'
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=80)
    start_time = models.TimeField()
    end_time = models.TimeField()
    grace_minutes = models.PositiveIntegerField(default=10)
    half_day_minutes = models.PositiveIntegerField(default=240)
    full_day_minutes = models.PositiveIntegerField(default=480)
    ot_after_minutes = models.PositiveIntegerField(default=30)  # extra time below this is not OT-eligible
    weekly_off = models.JSONField(default=list)  # weekday numbers, 0 = Monday … 6 = Sunday
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['code']
        constraints = [models.UniqueConstraint(fields=['entity', 'code'], name='unique_shift_code'),
                       models.UniqueConstraint(fields=['entity'], condition=Q(is_default=True), name='one_default_shift')]

    @property
    def overnight(self): return self.end_time <= self.start_time


class EmployeeShift(models.Model):
    """Effective-dated shift roster for one employee (history kept)."""
    employee = models.ForeignKey('hr.Employee', on_delete=models.CASCADE, related_name='shifts')
    shift = models.ForeignKey(Shift, on_delete=models.PROTECT, related_name='+')
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['valid_from', 'created_at']
        constraints = [models.UniqueConstraint(fields=['employee'], condition=Q(valid_to__isnull=True), name='one_open_shift')]


class Holiday(models.Model):
    """Company holiday; project set = local / state holiday for that project only."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    date = models.DateField()
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=20, default='festival')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['date']
        constraints = [models.UniqueConstraint(fields=['entity', 'date'], condition=Q(project__isnull=True), name='unique_company_holiday'),
                       models.UniqueConstraint(fields=['entity', 'project', 'date'], condition=Q(project__isnull=False), name='unique_project_holiday')]


class TimePolicy(models.Model):
    """Company time policy (one row per legal entity)."""
    entity = models.OneToOneField('core.LegalEntity', on_delete=models.CASCADE, primary_key=True, related_name='time_policy')
    geofence_mode = models.CharField(max_length=10, default='flag')  # flag = record as exception · block = refuse the punch
    web_punch_allowed = models.BooleanField(default=True)  # punch from the web page without scanning the site QR
    stale_open_hours = models.PositiveIntegerField(default=16)  # an open punch older than this is a missing out-punch
    ot_daily_cap_minutes = models.PositiveIntegerField(default=240)
    ot_monthly_cap_minutes = models.PositiveIntegerField(default=3000)  # 50 h
    ot_rate_multiplier = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal('2.00'))
    comp_off_expiry_days = models.PositiveIntegerField(default=90)
    comp_off_half_day_minutes = models.PositiveIntegerField(default=240)
    comp_off_full_day_minutes = models.PositiveIntegerField(default=480)
    allow_pay_and_credit = models.BooleanField(default=False)  # explicit policy: same hour both paid and credited
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')


class AttendancePeriod(Envelope):
    """HR-10 monthly attendance freeze (company-wide). Approved = locked; payroll reads its lines."""
    DOC_TYPE = 'ATP'
    RESOURCE = 'attendance_period'
    period_start = models.DateField()
    period_end = models.DateField()
    approved_at = models.DateTimeField(null=True, blank=True)
    locked_at = models.DateTimeField(null=True, blank=True)
    totals = models.JSONField(default=dict)

    class Meta(Envelope.Meta):
        ordering = ['-period_start']
        constraints = [models.UniqueConstraint(fields=['entity', 'period_start'], condition=~Q(status__in=['cancelled', 'rejected']),
                                               name='one_attendance_period')]


class AttendanceDay(models.Model):
    """One employee-day. project / site = where the employee was assigned (attribution survives transfers)."""
    RESOURCE = 'attendance'
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    site = models.ForeignKey('core.Site', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='attendance_days')
    date = models.DateField()
    shift = models.ForeignKey(Shift, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    status = models.CharField(max_length=20, default='pending')
    first_in = models.DateTimeField(null=True, blank=True)
    last_out = models.DateTimeField(null=True, blank=True)
    worked_minutes = models.PositiveIntegerField(default=0)
    late_minutes = models.PositiveIntegerField(default=0)
    early_minutes = models.PositiveIntegerField(default=0)
    extra_minutes = models.PositiveIntegerField(default=0)  # OT-eligible minutes (beyond shift, or all time on an off day)
    present_units = models.DecimalField(max_digits=3, decimal_places=1, default=Z)
    leave_units = models.DecimalField(max_digits=3, decimal_places=1, default=Z)
    leave_code = models.CharField(max_length=10, blank=True)
    leave_paid = models.BooleanField(default=True)
    holiday = models.CharField(max_length=120, blank=True)
    exceptions = models.JSONField(default=list)
    period = models.ForeignKey(AttendancePeriod, on_delete=models.PROTECT, null=True, blank=True, related_name='days')
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['date']
        constraints = [models.UniqueConstraint(fields=['employee', 'date'], name='one_attendance_day')]


class Punch(models.Model):
    """In / out punch. At most one open punch per employee (DB enforced)."""
    RESOURCE = 'attendance'
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    site = models.ForeignKey('core.Site', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='punches')
    day = models.ForeignKey(AttendanceDay, on_delete=models.PROTECT, related_name='punches')
    source = models.CharField(max_length=20, default='web')
    qr_alias = models.ForeignKey('qr.QrAlias', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    in_at = models.DateTimeField()
    out_at = models.DateTimeField(null=True, blank=True)
    in_location = models.CharField(max_length=15, default='not_checked')
    out_location = models.CharField(max_length=15, blank=True)
    in_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    in_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    in_distance_m = models.PositiveIntegerField(null=True, blank=True)
    out_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    out_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    out_distance_m = models.PositiveIntegerField(null=True, blank=True)
    marked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    reason = models.CharField(max_length=500, blank=True)
    client_ref = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['in_at']
        constraints = [models.UniqueConstraint(fields=['employee'], condition=Q(out_at__isnull=True), name='one_open_punch')]


class Regularization(Envelope):
    """HR-10 exception resolution (missing punch, on duty, location exception) — supervisor reviews."""
    DOC_TYPE = 'ARG'
    RESOURCE = 'attendance_regularization'
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='regularizations')
    date = models.DateField()
    kind = models.CharField(max_length=20)
    in_time = models.TimeField(null=True, blank=True)
    out_time = models.TimeField(null=True, blank=True)
    out_next_day = models.BooleanField(default=False)
    reason = models.CharField(max_length=500)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-date', '-created_at']
        constraints = [models.UniqueConstraint(fields=['employee', 'date'], condition=Q(status__in=['draft', 'returned', 'in_review']),
                                               name='one_open_regularization')]


class LeaveType(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    code = models.CharField(max_length=10)
    name = models.CharField(max_length=80)
    paid = models.BooleanField(default=True)
    tracks_balance = models.BooleanField(default=True)  # LOP / permission do not
    annual_quota = models.DecimalField(max_digits=6, decimal_places=1, default=Z)
    accrual = models.CharField(max_length=10, default='yearly')
    carry_forward_max = models.DecimalField(max_digits=6, decimal_places=1, default=Z)
    half_day_allowed = models.BooleanField(default=True)
    hourly = models.BooleanField(default=False)  # short-leave permission in hours
    max_hours_per_month = models.DecimalField(max_digits=5, decimal_places=1, default=Z)
    count_holidays = models.BooleanField(default=False)  # sandwich rule: offs inside the interval count as leave
    evidence_after_days = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    max_consecutive_days = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    insufficient = models.CharField(max_length=10, default='block')  # block · lop (excess unpaid) · hr (advance with HR approval)
    gender = models.CharField(max_length=10, blank=True)
    min_service_days = models.PositiveIntegerField(default=0)
    is_comp_off = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    sort = models.PositiveSmallIntegerField(default=50)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ['sort', 'code']
        constraints = [models.UniqueConstraint(fields=['entity', 'code'], name='unique_leave_type')]


class LeaveLedger(models.Model):
    """Append-only signed leave units. Balance = sum(units). period_key makes credits idempotent."""
    id = models.BigAutoField(primary_key=True)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='leave_ledger')
    leave_type = models.ForeignKey(LeaveType, on_delete=models.PROTECT, related_name='ledger')
    kind = models.CharField(max_length=10)
    units = models.DecimalField(max_digits=6, decimal_places=2)
    on_date = models.DateField()
    expires_on = models.DateField(null=True, blank=True)
    period_key = models.CharField(max_length=80, blank=True)
    source = models.CharField(max_length=60, blank=True)  # document no.
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['on_date', 'id']
        constraints = [models.UniqueConstraint(fields=['employee', 'leave_type', 'kind', 'period_key'], condition=~Q(period_key=''),
                                               name='unique_leave_credit')]


class LeaveRequest(Envelope):
    DOC_TYPE = 'LVR'
    RESOURCE = 'leave_request'
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='leave_requests')
    leave_type = models.ForeignKey(LeaveType, on_delete=models.PROTECT, related_name='+')
    from_date = models.DateField()
    to_date = models.DateField()
    from_session = models.CharField(max_length=12, default='full')
    to_session = models.CharField(max_length=12, default='full')
    hours = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    units = models.DecimalField(max_digits=6, decimal_places=1, default=Z)  # balance units applied
    lop_units = models.DecimalField(max_digits=6, decimal_places=1, default=Z)  # excess booked unpaid
    shortfall = models.DecimalField(max_digits=6, decimal_places=1, default=Z)  # advance beyond balance (HR approval)
    days = models.JSONField(default=list)  # [{date, units, note}]
    reason = models.CharField(max_length=500)
    contact = models.CharField(max_length=120, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-from_date', '-created_at']


class OvertimeClaim(Envelope):
    DOC_TYPE = 'OTC'
    RESOURCE = 'overtime'
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='overtime_claims')
    day = models.ForeignKey(AttendanceDay, on_delete=models.PROTECT, related_name='overtime_claims')
    work_date = models.DateField()
    eligible_minutes = models.PositiveIntegerField(default=0)  # attendance snapshot
    compensation = models.CharField(max_length=10, default='pay')
    pay_minutes = models.PositiveIntegerField(default=0)
    credit_minutes = models.PositiveIntegerField(default=0)
    credit_units = models.DecimalField(max_digits=3, decimal_places=1, default=Z)
    credit_expires = models.DateField(null=True, blank=True)
    rate_multiplier = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal('2.00'))
    work_done = models.CharField(max_length=500)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-work_date', '-created_at']
        constraints = [models.UniqueConstraint(fields=['employee', 'work_date'], condition=~Q(status__in=['cancelled', 'rejected']),
                                               name='one_overtime_claim_per_day')]
