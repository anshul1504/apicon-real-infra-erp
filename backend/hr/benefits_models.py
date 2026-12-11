"""HR-03 travel reimbursement · HR-06 claims · HR-07 insurance · HR-09 evaluation.

Claims: one expense claim document (travel or general) with lines; each line carries a receipt fingerprint so duplicates
are flagged and an already-paid item can never be paid again (unique `PaidExpense`). Partial rejection is line-level
with a note and never overwrites the submitted amount. Settlement through payroll (reimbursement earning) or bank.
Insurance: policy versions with eligibility, enrolment, restricted dependants (benefits role + the employee only),
claim references with a policy snapshot at claim date, expiry review flags. ⭐ Employees' Compensation (EC Act 1923)
policy per project for site staff alongside group health / GPA / GTL.
Evaluation: cycles with a frozen criteria template; employee self-review → reviewer scores → HR calibrates → published.
The reviewer who scored is preserved; draft feedback is visible only to the reviewer chain.
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.models import Envelope

Z = Decimal('0')
CLAIM_KINDS = ['travel', 'general']
CITY_CLASSES = ['A', 'B', 'C']
CAP_BASIS = ['per_claim', 'per_day', 'per_km', 'none']
CHANNELS = ['payroll', 'bank']
LINE_DECISIONS = ['pending', 'approved', 'partial', 'rejected']
POLICY_KINDS = ['group_health', 'group_accident', 'group_term_life', 'employees_compensation']
ENROL_STATUS = ['enrolled', 'exited']
INS_CLAIM_STATUS = ['intimated', 'documents_pending', 'under_process', 'settled', 'repudiated']
RELATIONS = ['spouse', 'child', 'father', 'mother', 'father_in_law', 'mother_in_law']
EVAL_STATUS = ['self_review', 'manager_review', 'calibration', 'published']


class ExpenseCategory(models.Model):
    """Policy per company: cap (per claim / day / km), receipt threshold, grade overrides, ⭐ city class for DA / hotel."""
    RESOURCE = 'expense_claim'
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=80)
    travel = models.BooleanField(default=False)  # appears on travel claims
    general = models.BooleanField(default=True)  # appears on general claims
    cap_basis = models.CharField(max_length=10, default='per_claim')
    cap = models.DecimalField(max_digits=10, decimal_places=2, default=Z)  # 0 = no cap
    city_caps = models.JSONField(default=dict)  # {'A': '4000', 'B': '3000', 'C': '2000'} overrides cap by city class
    grade_caps = models.JSONField(default=dict)  # {'M1': '6000'} overrides by grade
    receipt_above = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('500'))  # below: self-declared allowed
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ['code']
        constraints = [models.UniqueConstraint(fields=['entity', 'code'], name='unique_expense_category')]


class ExpenseClaim(Envelope):
    """HR-03 (kind=travel, trip details) and HR-06 (kind=general). Employee → manager → finance → settle."""
    DOC_TYPE = 'CLM'
    RESOURCE = 'expense_claim'
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='expense_claims')
    kind = models.CharField(max_length=10, default='general')
    purpose = models.CharField(max_length=500)
    trip_from = models.CharField(max_length=120, blank=True)
    trip_to = models.CharField(max_length=120, blank=True)
    start_date = models.DateField()
    end_date = models.DateField()
    city_class = models.CharField(max_length=1, blank=True)
    channel = models.CharField(max_length=10, default='payroll')
    claimed_total = models.DecimalField(max_digits=12, decimal_places=2, default=Z)
    approved_total = models.DecimalField(max_digits=12, decimal_places=2, default=Z)
    approved_at = models.DateTimeField(null=True, blank=True)
    settled_at = models.DateTimeField(null=True, blank=True)
    settled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    settlement_ref = models.CharField(max_length=120, blank=True)
    payroll_run = models.ForeignKey('hr.PayrollRun', on_delete=models.PROTECT, null=True, blank=True, related_name='claims')

    class Meta(Envelope.Meta):
        ordering = ['-created_at']


class ExpenseLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    claim = models.ForeignKey(ExpenseClaim, on_delete=models.CASCADE, related_name='lines')
    category = models.ForeignKey(ExpenseCategory, on_delete=models.PROTECT, related_name='+')
    date = models.DateField()
    description = models.CharField(max_length=300)
    vendor = models.CharField(max_length=160, blank=True)
    receipt_no = models.CharField(max_length=60, blank=True)
    has_receipt = models.BooleanField(default=True)
    km = models.DecimalField(max_digits=8, decimal_places=1, null=True, blank=True)
    days = models.DecimalField(max_digits=4, decimal_places=1, default=Decimal('1'))
    amount = models.DecimalField(max_digits=12, decimal_places=2)  # as submitted — never overwritten
    eligible = models.DecimalField(max_digits=12, decimal_places=2, default=Z)  # policy cap applied
    exception_reason = models.CharField(max_length=300, blank=True)  # over cap / no receipt
    fingerprint = models.CharField(max_length=64, db_index=True)
    duplicate_of = models.CharField(max_length=60, blank=True)  # flagged candidate (another claim)
    decision = models.CharField(max_length=10, default='pending')
    approved_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    decision_note = models.CharField(max_length=300, blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    sort = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['sort', 'date']


class PaidExpense(models.Model):
    """Every paid expense item (claims or travel) — a fingerprint can be paid only once."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    fingerprint = models.CharField(max_length=64)
    line = models.OneToOneField(ExpenseLine, on_delete=models.PROTECT, related_name='paid')
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['entity', 'fingerprint'], name='expense_paid_once')]


class InsurancePolicy(Envelope):
    """HR-07 policy / renewal. Approved coverage enrols eligible staff; an expired policy flags its members for review."""
    DOC_TYPE = 'INS'
    RESOURCE = 'insurance_policy'
    kind = models.CharField(max_length=30, default='group_health')
    insurer = models.CharField(max_length=160)
    policy_no = models.CharField(max_length=60)
    tpa = models.CharField(max_length=160, blank=True)
    coverage_start = models.DateField()
    coverage_end = models.DateField()
    sum_insured = models.DecimalField(max_digits=14, decimal_places=2)
    premium = models.DecimalField(max_digits=14, decimal_places=2, default=Z)
    covers_dependants = models.BooleanField(default=False)
    eligible_types = models.JSONField(default=list)  # employment types; empty = all
    eligible_grades = models.JSONField(default=list)
    project_only = models.BooleanField(default=False)  # ⭐ EC policy covers staff of the policy's project
    renewal_of = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='renewals')
    approved_at = models.DateTimeField(null=True, blank=True)
    notes = models.CharField(max_length=500, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-coverage_start']
        constraints = [models.UniqueConstraint(fields=['entity', 'policy_no'], condition=~Q(status__in=['cancelled', 'rejected']), name='unique_insurance_policy_no')]


class InsuranceEnrollment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    policy = models.ForeignKey(InsurancePolicy, on_delete=models.PROTECT, related_name='enrollments')
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='insurance_enrollments')
    status = models.CharField(max_length=10, default='enrolled')
    from_date = models.DateField()
    to_date = models.DateField(null=True, blank=True)
    sum_insured = models.DecimalField(max_digits=14, decimal_places=2)
    member_id = models.CharField(max_length=60, blank=True)
    dependants = models.JSONField(default=list)  # restricted: [{name, relation, dateOfBirth}]
    review_flag = models.CharField(max_length=200, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['employee__code']
        constraints = [models.UniqueConstraint(fields=['policy', 'employee'], condition=Q(status='enrolled'), name='one_active_enrollment')]


class InsuranceClaimRef(models.Model):
    """Reference to an insurer / TPA claim (no medical detail stored). Keeps the policy snapshot at the claim date."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    enrollment = models.ForeignKey(InsuranceEnrollment, on_delete=models.PROTECT, related_name='claims')
    claim_no = models.CharField(max_length=60)
    claim_date = models.DateField()
    claimant = models.CharField(max_length=20, default='self')  # self or the dependant relation
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    settled_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=20, default='intimated')
    policy_snapshot = models.JSONField(default=dict)
    note = models.CharField(max_length=300, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-claim_date']


class ReviewCycle(Envelope):
    """HR-09 cycle. Criteria template (name, weight) is frozen on approval (launch)."""
    DOC_TYPE = 'EVC'
    RESOURCE = 'review_cycle'
    name = models.CharField(max_length=120)
    period_start = models.DateField()
    period_end = models.DateField()
    self_due = models.DateField()
    manager_due = models.DateField()
    criteria = models.JSONField(default=list)  # [{code, name, weight}]
    template_version = models.PositiveIntegerField(default=1)
    scale_max = models.PositiveIntegerField(default=5)
    departments = models.JSONField(default=list)  # empty = all
    approved_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-period_end']


class Evaluation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    cycle = models.ForeignKey(ReviewCycle, on_delete=models.PROTECT, related_name='evaluations')
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='evaluations')
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')  # current
    reviewer_history = models.JSONField(default=list)  # [{userId, name, from, to, reason}]
    status = models.CharField(max_length=20, default='self_review')
    goals = models.JSONField(default=list)  # [{title, weight, selfResult, selfScore, managerScore, managerComment}]
    self_comment = models.TextField(blank=True)
    self_submitted_at = models.DateTimeField(null=True, blank=True)
    scores = models.JSONField(default=dict)  # criterion code → score
    manager_comment = models.TextField(blank=True)
    scored_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')  # preserved
    scored_at = models.DateTimeField(null=True, blank=True)
    weighted_score = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    final_rating = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    calibration_note = models.CharField(max_length=500, blank=True)
    calibrated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    published_at = models.DateTimeField(null=True, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    template_version = models.PositiveIntegerField(default=1)
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['employee__code']
        constraints = [models.UniqueConstraint(fields=['cycle', 'employee'], name='one_evaluation_per_cycle')]
