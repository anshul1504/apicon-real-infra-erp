"""HR-01 / 02 / 04 / 14 human resources for a govt bridge contractor.

Employee master is activated only after review; salary, identity and bank fields are separated by role (roster vs personal vs
pay) and the employee always sees their own record. Changes are effective-dated (history kept, never overwritten);
offboarding closes login access at the effective date. Transfers keep the old assignment row so time and payroll
attribution never move; the user's project access follows the new assignment from the effective date.
Aadhaar is never stored in full (UIDAI): only the last 4 digits + a keyed hash for duplicate detection.
⭐ Bridge-site statutory licences (crane operator, rigger, welder, height-work fitness, driving licence) carry validity
and expiry alerts.
"""
from decimal import Decimal
from django.conf import settings
from django.db import models
from django.db.models import Q
from core.models import Envelope

EMPLOYMENT_TYPES = ['permanent', 'probation', 'contract', 'fixed_term', 'trainee', 'consultant']
DEPARTMENTS = ['execution', 'planning', 'design', 'qa_qc', 'safety', 'survey', 'plant', 'stores', 'procurement', 'billing', 'contracts',
               'accounts', 'hr_admin', 'it', 'management', 'other']
GRADES = ['M1', 'M2', 'M3', 'M4', 'E1', 'E2', 'E3', 'S1', 'S2', 'S3', 'W1', 'W2', 'T1']
GENDERS = ['male', 'female', 'other']
EXIT_TYPES = ['resignation', 'termination', 'retirement', 'contract_end', 'absconding', 'death']
CHANGE_KINDS = ['designation', 'grade', 'department', 'supervisor', 'pay', 'employment', 'personal', 'bank']
# Fields a change may touch, per kind (model field names).
CHANGE_FIELDS = {
    'designation': ['designation'], 'grade': ['grade'], 'department': ['department'], 'supervisor': ['supervisor'],
    'pay': ['basic_monthly', 'hra_monthly', 'conveyance_monthly', 'special_monthly', 'other_monthly', 'ctc_annual', 'pf_applicable', 'esi_applicable',
            'pf_wage_ceiling'],
    'employment': ['employment_type', 'probation_end', 'contract_end'],
    'personal': ['mobile', 'personal_email', 'address', 'emergency_name', 'emergency_phone', 'emergency_relation', 'blood_group', 'marital_status', 'qualification', 'qualification_year'],
    'bank': ['bank_name', 'bank_account', 'ifsc'],
}
DOC_TYPES = {
    # code: (label, confidential, validity expected, ⭐ site licence)
    'offer_letter': ('Offer letter', True, False, False), 'appointment': ('Appointment letter', True, False, False),
    'contract': ('Employment contract / NDA', True, False, False), 'pan': ('PAN card', True, False, False),
    'aadhaar': ('Aadhaar (masked copy)', True, False, False), 'address_proof': ('Address proof', True, False, False),
    'photo': ('Passport-size photo', False, False, False), 'resume': ('Resume / CV', False, False, False),
    'education': ('Education certificate', False, False, False), 'experience': ('Experience / relieving letter', False, False, False),
    'bank_proof': ('Cancelled cheque / bank proof', True, False, False), 'police_verification': ('Police verification', True, True, False),
    'medical_fitness': ('Medical fitness (height work)', True, True, True), 'crane_operator': ('Crane operator licence', False, True, True),
    'rigger': ('Rigger / signalman certificate', False, True, True), 'welder': ('Welder qualification (WPQ)', False, True, True),
    'driving_licence': ('Driving licence (HMV)', False, True, True), 'safety_training': ('Safety induction / training', False, True, True),
    'professional': ('Professional registration (engineer)', False, True, False), 'other': ('Other', False, False, False),
}
STAGES = ['applied', 'screening', 'interview', 'offer', 'offer_accepted', 'joined', 'rejected', 'withdrawn']
SOURCES = ['portal', 'referral', 'walk_in', 'consultant', 'campus', 'website', 'internal', 'other']
ROUND_RESULTS = ['pending', 'selected', 'rejected', 'hold', 'no_show']
ROUND_MODES = ['in_person', 'video', 'phone', 'site_test']


class Employee(Envelope):
    """HR-01 employee master. project / site = current assignment (HO staff leave them blank)."""
    DOC_TYPE = 'EMP'
    RESOURCE = 'employee'
    code = models.CharField(max_length=30)  # employee ID (server numbered when blank)
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='employees')  # login (self-service)
    designation = models.CharField(max_length=120)
    department = models.CharField(max_length=30, default='execution')
    grade = models.CharField(max_length=10, blank=True)
    employment_type = models.CharField(max_length=20, default='permanent')
    date_of_joining = models.DateField()
    probation_end = models.DateField(null=True, blank=True)
    contract_end = models.DateField(null=True, blank=True)
    supervisor = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='reportees')
    work_location = models.CharField(max_length=160, blank=True)
    # roster contact
    mobile = models.CharField(max_length=15, blank=True)
    official_email = models.EmailField(blank=True)
    # personal (HR / self)
    personal_email = models.EmailField(blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=10, blank=True)
    marital_status = models.CharField(max_length=10, blank=True)
    blood_group = models.CharField(max_length=5, blank=True)
    father_name = models.CharField(max_length=120, blank=True)
    address = models.CharField(max_length=500, blank=True)
    emergency_name = models.CharField(max_length=120, blank=True)
    emergency_phone = models.CharField(max_length=15, blank=True)
    emergency_relation = models.CharField(max_length=40, blank=True)
    qualification = models.CharField(max_length=200, blank=True)  # highest qualification
    qualification_year = models.PositiveSmallIntegerField(null=True, blank=True)  # year of passing
    pan = models.CharField(max_length=10, blank=True)
    aadhaar_last4 = models.CharField(max_length=4, blank=True)
    aadhaar_hash = models.CharField(max_length=64, blank=True, db_index=True)
    # pay (payroll / HR / self)
    uan = models.CharField(max_length=12, blank=True)
    esic_no = models.CharField(max_length=17, blank=True)
    bank_name = models.CharField(max_length=80, blank=True)
    bank_account = models.CharField(max_length=20, blank=True)
    ifsc = models.CharField(max_length=11, blank=True)
    ctc_annual = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    basic_monthly = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    hra_monthly = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    conveyance_monthly = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    special_monthly = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    other_monthly = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    pf_applicable = models.BooleanField(default=True)
    pf_wage_ceiling = models.BooleanField(default=True)  # PF on ₹15,000 ceiling (else on actual basic)
    esi_applicable = models.BooleanField(default=False)
    # lifecycle
    source_candidate = models.OneToOneField('hr.Candidate', on_delete=models.PROTECT, null=True, blank=True, related_name='employee')
    approved_at = models.DateTimeField(null=True, blank=True)
    exit_type = models.CharField(max_length=20, blank=True)
    exit_date = models.DateField(null=True, blank=True)  # last working day; access closes after it
    exit_reason = models.CharField(max_length=500, blank=True)
    exit_requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    exit_approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    exit_approved_at = models.DateTimeField(null=True, blank=True)
    separated_at = models.DateTimeField(null=True, blank=True)
    notes = models.CharField(max_length=1000, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['code']
        constraints = [
            models.UniqueConstraint(fields=['entity', 'code'], condition=~Q(status__in=['cancelled', 'rejected']), name='unique_employee_code'),
            models.UniqueConstraint(fields=['entity', 'aadhaar_hash'], condition=~Q(aadhaar_hash='') & ~Q(status__in=['cancelled', 'rejected']),
                                    name='unique_employee_aadhaar'),
            models.UniqueConstraint(fields=['user'], condition=Q(user__isnull=False) & ~Q(status__in=['cancelled', 'rejected', 'separated']),
                                    name='one_employee_per_login'),
            models.UniqueConstraint(fields=['entity', 'pan'], condition=~Q(pan='') & ~Q(status__in=['cancelled', 'rejected']), name='unique_employee_pan')]

    @property
    def name(self): return f'{self.first_name} {self.last_name}'.strip()

    @property
    def gross_monthly(self):
        return self.basic_monthly + self.hra_monthly + self.conveyance_monthly + self.special_monthly + self.other_monthly


class EmployeeAssignment(models.Model):
    """HR-04 assignment history — time, payroll and cost-centre attribution never moves when someone is transferred."""
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='assignments')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    site = models.ForeignKey('core.Site', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    department = models.CharField(max_length=30)
    supervisor = models.ForeignKey(Employee, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    source = models.CharField(max_length=40)  # activation / transfer document no.
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['valid_from', 'created_at']
        constraints = [models.UniqueConstraint(fields=['employee'], condition=Q(valid_to__isnull=True), name='one_open_assignment')]


class EmployeeChange(Envelope):
    """HR-01 effective-dated change (designation, pay, bank …). Approved changes apply on the effective date."""
    DOC_TYPE = 'ECH'
    RESOURCE = 'employee_change'
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='changes')
    kind = models.CharField(max_length=20)
    changes = models.JSONField(default=dict)  # {field: new value}
    previous = models.JSONField(default=dict)  # {field: old value} captured when applied
    reason = models.CharField(max_length=500)
    approved_at = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-effective_date', '-created_at']


class Separation(Envelope):
    """HR-01 offboarding. effective_date = last working day; login access ends after it (assignment valid_to)."""
    DOC_TYPE = 'SEP'
    RESOURCE = 'employee_separation'
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='separations')
    exit_type = models.CharField(max_length=20)
    resignation_date = models.DateField(null=True, blank=True)
    notice_days_required = models.PositiveIntegerField(default=30)
    notice_shortfall_days = models.PositiveIntegerField(default=0)
    reason = models.CharField(max_length=1000)
    clearance = models.JSONField(default=dict)  # {asset, accounts, site, hr: bool} — no-dues
    rehire_eligible = models.BooleanField(default=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-effective_date', '-created_at']
        constraints = [models.UniqueConstraint(fields=['employee'], condition=Q(status__in=['draft', 'returned', 'in_review', 'approved']),
                                               name='one_open_separation')]


class EmployeeDocument(Envelope):
    """HR-14 verified, versioned HR document. A revision supersedes the earlier verified copy."""
    DOC_TYPE = 'EDC'
    RESOURCE = 'employee_document'
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='documents')
    doc_type = models.CharField(max_length=30)
    title = models.CharField(max_length=160, blank=True)
    doc_number = models.CharField(max_length=60, blank=True)
    issued_by = models.CharField(max_length=160, blank=True)
    issued_on = models.DateField(null=True, blank=True)
    valid_to = models.DateField(null=True, blank=True)
    confidential = models.BooleanField(default=False)
    revision = models.PositiveIntegerField(default=1)
    approved_at = models.DateTimeField(null=True, blank=True)
    superseded_at = models.DateTimeField(null=True, blank=True)
    notes = models.CharField(max_length=500, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['employee', 'doc_type', '-revision']


class Transfer(Envelope):
    """HR-04 transfer / deputation. project/site = releasing assignment; to_* = receiving assignment."""
    DOC_TYPE = 'TRF'
    RESOURCE = 'employee_transfer'
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='transfers')
    kind = models.CharField(max_length=12, default='transfer')  # transfer / deputation
    to_project = models.ForeignKey('core.Project', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    to_site = models.ForeignKey('core.Site', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    from_department = models.CharField(max_length=30)
    to_department = models.CharField(max_length=30)
    from_supervisor = models.ForeignKey(Employee, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    to_supervisor = models.ForeignKey(Employee, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    retain_old_access = models.BooleanField(default=False)
    retain_until = models.DateField(null=True, blank=True)
    reason = models.CharField(max_length=500)
    approved_at = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-effective_date', '-created_at']


class Vacancy(Envelope):
    """HR-02 manpower requisition / vacancy."""
    DOC_TYPE = 'VAC'
    RESOURCE = 'vacancy'
    title = models.CharField(max_length=160)
    designation = models.CharField(max_length=120)
    department = models.CharField(max_length=30, default='execution')
    grade = models.CharField(max_length=10, blank=True)
    employment_type = models.CharField(max_length=20, default='permanent')
    positions = models.PositiveIntegerField(default=1)
    min_experience = models.PositiveIntegerField(default=0)
    qualification = models.CharField(max_length=300, blank=True)
    budget_ctc = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    required_by = models.DateField(null=True, blank=True)
    justification = models.CharField(max_length=1000, blank=True)
    on_website = models.BooleanField(default=False)  # HR switch: listed on the company website while open
    website_text = models.CharField(max_length=3000, blank=True)  # job description for applicants
    skills = models.CharField(max_length=500, blank=True)  # required skills, comma separated — used for the resume match
    match_min = models.PositiveSmallIntegerField(default=0)  # 0 = off; website resumes below this match % are rejected, at or above shortlisted
    round_plan = models.JSONField(default=list, blank=True)  # interview rounds HR plans for this job, e.g. ["Screening", "Technical", "HR"]
    approved_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-created_at']


class Candidate(Envelope):
    """HR-02 candidate / resume. Envelope status = offer approval; `stage` = pipeline position."""
    DOC_TYPE = 'OFR'
    RESOURCE = 'candidate'
    vacancy = models.ForeignKey(Vacancy, on_delete=models.PROTECT, null=True, blank=True, related_name='candidates')
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80, blank=True)
    email = models.EmailField(blank=True)
    mobile = models.CharField(max_length=15, blank=True)
    dedupe_key = models.CharField(max_length=120, db_index=True, blank=True)
    duplicate_of = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    source = models.CharField(max_length=20, default='portal')
    current_company = models.CharField(max_length=160, blank=True)
    current_designation = models.CharField(max_length=120, blank=True)
    experience_years = models.DecimalField(max_digits=4, decimal_places=1, default=Decimal('0'))
    current_ctc = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    expected_ctc = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    notice_days = models.PositiveIntegerField(null=True, blank=True)
    qualification = models.CharField(max_length=300, blank=True)
    skills = models.CharField(max_length=500, blank=True)
    stage = models.CharField(max_length=20, default='applied', db_index=True)
    offer_designation = models.CharField(max_length=120, blank=True)
    offer_grade = models.CharField(max_length=10, blank=True)
    offer_ctc = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    offer_basic = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    joining_date = models.DateField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    rejected_reason = models.CharField(max_length=500, blank=True)
    notes = models.CharField(max_length=1000, blank=True)
    applied_for = models.CharField(max_length=160, blank=True)  # role typed on the website when no vacancy was chosen
    website_ref = models.UUIDField(null=True, blank=True, unique=True)  # website application id: a resend never creates a second record
    # resume match against the job description
    resume_text = models.TextField(blank=True)
    match_score = models.PositiveSmallIntegerField(null=True, blank=True)
    match_detail = models.JSONField(default=dict, blank=True)
    # offer and joining (candidate answers through a personal link, no login)
    portal_nonce = models.CharField(max_length=32, blank=True)
    offer_letter = models.TextField(blank=True)  # the letter exactly as sent
    offer_sent_at = models.DateTimeField(null=True, blank=True)
    offer_expires_at = models.DateTimeField(null=True, blank=True)
    offer_answered_at = models.DateTimeField(null=True, blank=True)
    offer_signed_name = models.CharField(max_length=160, blank=True)
    joining_letter = models.TextField(blank=True)
    joining_sent_at = models.DateTimeField(null=True, blank=True)
    bgv_status = models.CharField(max_length=12, blank=True)  # '' · pending (link sent) · submitted · cleared · failed
    bgv_until = models.DateTimeField(null=True, blank=True)  # the document link stops working after this
    confirmed_at = models.DateTimeField(null=True, blank=True)  # joining confirmation sent

    class Meta(Envelope.Meta):
        ordering = ['-created_at']

    @property
    def name(self): return f'{self.first_name} {self.last_name}'.strip()


class InterviewRound(models.Model):
    """HR-02 interview stage. Feedback is visible to the assigned interviewer and HR only."""
    candidate = models.ForeignKey(Candidate, on_delete=models.CASCADE, related_name='rounds')
    sequence = models.PositiveIntegerField()
    name = models.CharField(max_length=80)
    mode = models.CharField(max_length=12, default='in_person')
    scheduled_at = models.DateTimeField(null=True, blank=True)  # blank = planned, not yet scheduled
    interviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    location = models.CharField(max_length=200, blank=True)
    event = models.ForeignKey('meetings.Event', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    result = models.CharField(max_length=10, default='pending')
    score = models.PositiveIntegerField(null=True, blank=True)  # out of 10
    feedback = models.CharField(max_length=2000, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['sequence']
        unique_together = [('candidate', 'sequence')]


from .hiring_models import *  # noqa: E402,F401,F403  offer / joining letters, background verification
from .time_models import *  # noqa: E402,F401,F403  HR-10 / 11 / 13
from .payroll_models import *  # noqa: E402,F401,F403  HR-05 / 08 / 12
from .benefits_models import *  # noqa: E402,F401,F403
from .property_models import *  # noqa: E402,F401,F403  HR-17 / 18
from .income_tax import TaxDeclaration  # noqa: E402,F401  ⭐ TDS on salary declarations
from .workreport_models import WorkReport  # noqa: E402,F401  ⭐ HR-20 end-of-day work reports
