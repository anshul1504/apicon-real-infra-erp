"""HR-05 loans & advances · HR-08 PF / statutory configuration · HR-12 payroll run & accounts update.

Payroll reads only locked inputs: a frozen attendance month (HR-10), approved OT (HR-13), approved loans (HR-05) and the
statutory configuration signed off by the payroll checker (HR-08). A run is generated as a preview, exceptions are resolved
(or the line is held), the run is locked on submission, approved by the payroll checker, then finance posts one balanced
journal per run (unique source key — re-posting can never create a second journal) and slips are published to employees.
Rates, configuration and the calculation version are frozen on every line; anything after posting goes through a
supplementary run or a reversal. ⭐ Govt-contractor additions: project-wise salary cost split from attendance (cost centres
for NHAI / PWD project accounts), EPFO ECR 2.0 file, ESIC contribution file, bank transfer advice, Payment of Wages Act
s.7(3) 50 % deduction cap on loan recovery, EPS stops at age 58.
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.models import Envelope

Z = Decimal('0')
CALC_VERSION = 'payroll-v1'
LOAN_KINDS = ['loan', 'salary_advance', 'festival_advance', 'site_advance']
LOAN_EVENTS = ['disburse', 'recover', 'settle', 'reverse']
REVISION_KINDS = ['pause', 'resume', 'reschedule', 'settle']
RUN_KINDS = ['regular', 'supplementary']
ADJ_KINDS = ['earning', 'deduction']
EARNING_CODES = ['arrear', 'bonus', 'incentive', 'reimbursement', 'night_allowance', 'site_allowance', 'other_earning']
DEDUCTION_CODES = ['tds', 'canteen', 'recovery', 'other_deduction']
LINE_STATUS = ['ok', 'exception', 'hold']
OT_BASIS = ['basic', 'gross']
# Maharashtra Profession Tax (monthly, men) — company changes it in the config for its state.
DEFAULT_PT = [{'upTo': '7500', 'amount': '0'}, {'upTo': '10000', 'amount': '175'}, {'upTo': None, 'amount': '200', 'february': '300'}]


class PayrollConfig(Envelope):
    """HR-08 statutory rules, effective dated. Only an approved (payroll-checker signed) version is used by a run."""
    DOC_TYPE = 'PSC'
    RESOURCE = 'payroll_config'
    name = models.CharField(max_length=120, default='Statutory payroll rules')
    pf_employee_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('12.00'))
    pf_employer_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('12.00'))  # EPF + EPS together
    eps_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('8.33'))
    pf_ceiling = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('15000'))  # PF / EPS / EDLI wage ceiling
    edli_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.50'))
    pf_admin_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.50'))
    eps_age_limit = models.PositiveIntegerField(default=58)
    esi_employee_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.75'))
    esi_employer_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('3.25'))
    esi_wage_limit = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('21000'))
    pt_state = models.CharField(max_length=60, default='Maharashtra')
    pt_slabs = models.JSONField(default=list)
    # ⭐ Labour Welfare Fund (state act): fixed contribution deducted in the listed months (e.g. Maharashtra June & December)
    lwf_employee = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal('0'))
    lwf_employer = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal('0'))
    lwf_months = models.JSONField(default=list)
    ot_basis = models.CharField(max_length=10, default='basic')  # hourly rate from basic or full gross
    ot_divisor_days = models.PositiveIntegerField(default=26)
    ot_hours_per_day = models.PositiveIntegerField(default=8)
    max_deduction_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('50.00'))  # Payment of Wages Act s.7(3)
    notes = models.CharField(max_length=500, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-effective_date', '-created_at']
        constraints = [models.UniqueConstraint(fields=['entity', 'effective_date'], condition=~Q(status__in=['cancelled', 'rejected']),
                                               name='one_payroll_config_per_date')]


class EmployeeLoan(Envelope):
    """HR-05 loan / advance. Outstanding = sum of the append-only LoanEvent ledger, never a stored number."""
    DOC_TYPE = 'LON'
    RESOURCE = 'employee_loan'
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='loans')
    kind = models.CharField(max_length=20, default='loan')
    principal = models.DecimalField(max_digits=12, decimal_places=2)
    interest_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Z)  # flat, simple, per annum
    installments = models.PositiveIntegerField(default=1)
    emi = models.DecimalField(max_digits=12, decimal_places=2, default=Z)
    first_recovery = models.DateField()  # first month of recovery (1st of the month)
    purpose = models.CharField(max_length=500)
    paused = models.BooleanField(default=False)
    approved_at = models.DateTimeField(null=True, blank=True)
    disbursed_at = models.DateTimeField(null=True, blank=True)
    disbursed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    disbursement_ref = models.CharField(max_length=80, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-created_at']

    @property
    def total_payable(self):
        months = Decimal(self.installments)
        return (self.principal + self.principal * self.interest_pct / 100 * months / 12).quantize(Decimal('1'))


class LoanEvent(models.Model):
    """Append-only loan ledger: disburse (+), recover / settle (−), reverse (undo of a recovery)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    loan = models.ForeignKey(EmployeeLoan, on_delete=models.PROTECT, related_name='events')
    kind = models.CharField(max_length=10)
    amount = models.DecimalField(max_digits=12, decimal_places=2)  # signed: + increases outstanding
    on = models.DateField()
    run = models.ForeignKey('hr.PayrollRun', on_delete=models.PROTECT, null=True, blank=True, related_name='loan_events')
    source_key = models.CharField(max_length=150, unique=True)
    note = models.CharField(max_length=300, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['on', 'at']


class LoanRevision(Envelope):
    """HR-05 authorised revision — recovery can pause, resume, be rescheduled or settled early only through this."""
    DOC_TYPE = 'LRV'
    RESOURCE = 'loan_revision'
    loan = models.ForeignKey(EmployeeLoan, on_delete=models.PROTECT, related_name='revisions')
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='+')
    kind = models.CharField(max_length=12)
    new_emi = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    settle_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    settle_ref = models.CharField(max_length=80, blank=True)
    reason = models.CharField(max_length=500)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['loan'], condition=Q(status__in=['draft', 'returned', 'in_review']), name='one_open_loan_revision')]


class PayrollRun(Envelope):
    """HR-12 monthly run. draft (preview) → in_review (locked) → approved → posted (journal) → published (slips)."""
    DOC_TYPE = 'PRN'
    RESOURCE = 'payroll_run'
    kind = models.CharField(max_length=15, default='regular')
    period_start = models.DateField()
    period_end = models.DateField()
    base_run = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='supplementaries')
    attendance_period = models.ForeignKey('hr.AttendancePeriod', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    config = models.ForeignKey(PayrollConfig, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    config_snapshot = models.JSONField(default=dict)
    calc_version = models.CharField(max_length=20, default=CALC_VERSION)
    totals = models.JSONField(default=dict)
    remarks = models.CharField(max_length=500, blank=True)
    locked_at = models.DateTimeField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    published_at = models.DateTimeField(null=True, blank=True)
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversal_reason = models.CharField(max_length=500, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-period_start', '-created_at']
        constraints = [models.UniqueConstraint(fields=['entity', 'period_start'], condition=Q(kind='regular') & ~Q(status__in=['cancelled', 'rejected', 'reversed']),
                                               name='one_regular_payroll_run')]


class PayrollLine(models.Model):
    """One employee in a run. `rates` freezes the pay structure used; amounts are whole rupees."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(PayrollRun, on_delete=models.CASCADE, related_name='lines')
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='payroll_lines')
    status = models.CharField(max_length=10, default='ok')
    exceptions = models.JSONField(default=list)  # [{code, label, blocking}]
    hold_reason = models.CharField(max_length=300, blank=True)
    month_days = models.PositiveIntegerField(default=0)
    employed_days = models.DecimalField(max_digits=4, decimal_places=1, default=Z)
    paid_days = models.DecimalField(max_digits=4, decimal_places=1, default=Z)
    lop_days = models.DecimalField(max_digits=4, decimal_places=1, default=Z)
    ot_minutes = models.PositiveIntegerField(default=0)
    rates = models.JSONField(default=dict)
    earnings = models.JSONField(default=list)  # [{code, label, amount}]
    deductions = models.JSONField(default=list)
    employer = models.JSONField(default=list)
    pf_wages = models.DecimalField(max_digits=12, decimal_places=2, default=Z)
    eps_wages = models.DecimalField(max_digits=12, decimal_places=2, default=Z)
    esi_wages = models.DecimalField(max_digits=12, decimal_places=2, default=Z)
    gross = models.DecimalField(max_digits=12, decimal_places=2, default=Z)
    total_deductions = models.DecimalField(max_digits=12, decimal_places=2, default=Z)
    net = models.DecimalField(max_digits=12, decimal_places=2, default=Z)
    employer_cost = models.DecimalField(max_digits=12, decimal_places=2, default=Z)
    projects = models.JSONField(default=list)  # [{projectId, code, days}] cost-centre split
    inputs = models.JSONField(default=dict)  # {'ot': [claim ids], 'loans': [{id, amount}]}
    slip_no = models.CharField(max_length=80, blank=True)

    class Meta:
        ordering = ['employee__code']
        constraints = [models.UniqueConstraint(fields=['run', 'employee'], name='one_payroll_line_per_employee')]


class PayrollAdjustment(models.Model):
    """Arrears, bonus, reimbursement, TDS, recoveries … entered on a draft run with a reason."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(PayrollRun, on_delete=models.CASCADE, related_name='adjustments')
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='+')
    kind = models.CharField(max_length=10)
    code = models.CharField(max_length=20)
    label = models.CharField(max_length=120)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    pf_wage = models.BooleanField(default=False)  # e.g. basic arrears attract PF
    reason = models.CharField(max_length=500)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['at']


class PayrollInputUse(models.Model):
    """Locks a payroll input (approved OT claim, loan instalment) to one run — the same input can never be paid twice."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(PayrollRun, on_delete=models.CASCADE, related_name='input_uses')
    source_key = models.CharField(max_length=150, unique=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2, default=Z)
    at = models.DateTimeField(auto_now_add=True)


class PayrollPosting(models.Model):
    """Balanced operational journal (payroll accrual / reversal / loan disbursement / settlement). Phase E consumes it for GL."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    run = models.ForeignKey(PayrollRun, on_delete=models.PROTECT, null=True, blank=True, related_name='postings')
    loan = models.ForeignKey(EmployeeLoan, on_delete=models.PROTECT, null=True, blank=True, related_name='postings')
    source_key = models.CharField(max_length=150, unique=True)
    kind = models.CharField(max_length=20)
    on = models.DateField()
    entries = models.JSONField()
    debit_total = models.DecimalField(max_digits=18, decimal_places=2)
    credit_total = models.DecimalField(max_digits=18, decimal_places=2)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['at']
        constraints = [models.CheckConstraint(condition=Q(debit_total=models.F('credit_total')), name='payroll_posting_balanced')]
