"""WBS skeleton and the government tender / client agreement foundation."""
import uuid
from django.conf import settings
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from core.models import Project, TimeStamped, Envelope
from masters.models import Uom


class WbsNode(TimeStamped):
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="wbs")
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=200)
    uom = models.ForeignKey(Uom, on_delete=models.PROTECT, null=True, blank=True)
    quantity = models.DecimalField(max_digits=18, decimal_places=3, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    # PL-08: ownership, cost code and deliverable; structure locks once published / referenced.
    owner = models.ForeignKey("iam.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    cost_code = models.CharField(max_length=40, blank=True)
    deliverable = models.CharField(max_length=300, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [("project", "code")]
        ordering = ["code"]

    def clean(self):
        # PL-08: cycles and cross-project parents are rejected
        if self.parent_id:
            if self.parent.project_id != self.project_id:
                raise ValidationError({"parent": "Parent must be in the same project"})
            node = self.parent
            while node:
                if node.pk == self.pk:
                    raise ValidationError({"parent": "Cycle in WBS hierarchy"})
                node = node.parent

    @property
    def entity_id(self):
        return self.project.entity_id

    def __str__(self):
        return f"{self.code} {self.name}"


# Govt contract foundation: bid authority and the resulting signed client agreement are separate documents.


class Tender(Envelope):
    DOC_TYPE = 'TND'
    RESOURCE = 'tender'
    nit_no = models.CharField(max_length=100)
    nit_key = models.CharField(max_length=100)
    authority = models.CharField(max_length=200)
    authority_key = models.CharField(max_length=200)
    title = models.CharField(max_length=300)
    publication_date = models.DateField()
    submission_deadline = models.DateTimeField()
    estimated_value = models.DecimalField(max_digits=18, decimal_places=2)
    bid_value = models.DecimalField(max_digits=18, decimal_places=2)
    completion_days = models.PositiveIntegerField()
    location = models.CharField(max_length=300, blank=True)
    notes = models.TextField(blank=True)
    bid_reference = models.CharField(max_length=100, blank=True)
    bid_submitted_at = models.DateTimeField(null=True, blank=True)
    result_date = models.DateField(null=True, blank=True)
    result_note = models.CharField(max_length=1000, blank=True)
    evidence_snapshot = models.JSONField(default=dict)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['entity','authority_key','nit_key'], name='unique_entity_authority_nit')]


class ClientAgreement(Envelope):
    DOC_TYPE = 'LOA'
    RESOURCE = 'client_agreement'
    tender = models.OneToOneField(Tender, on_delete=models.PROTECT, related_name='agreement')
    loa_no = models.CharField(max_length=100)
    loa_date = models.DateField()
    agreement_no = models.CharField(max_length=100)
    agreement_key = models.CharField(max_length=100)
    agreement_date = models.DateField()
    contract_value = models.DecimalField(max_digits=18, decimal_places=2)
    commencement_date = models.DateField()
    completion_date = models.DateField()
    engineer = models.CharField(max_length=200, blank=True)
    variation_reason = models.CharField(max_length=1000, blank=True)
    notes = models.TextField(blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['entity','agreement_key'], name='unique_entity_client_agreement')]


class ContractSecurity(Envelope):
    DOC_TYPE = 'SEC'
    RESOURCE = 'contract_security'
    tender = models.ForeignKey(Tender, on_delete=models.PROTECT, related_name='securities')
    agreement = models.ForeignKey(ClientAgreement, on_delete=models.PROTECT, null=True, blank=True, related_name='securities')
    kind = models.CharField(max_length=20)  # emd / performance_bg / security_deposit
    form = models.CharField(max_length=20)  # bank_guarantee / cash / fdr
    instrument_no = models.CharField(max_length=100)
    instrument_key = models.CharField(max_length=100)
    bank = models.CharField(max_length=200)  # issuer / remitting bank; no account secrets
    bank_key = models.CharField(max_length=200)
    beneficiary = models.CharField(max_length=200)
    issue_date = models.DateField()
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    expiry_date = models.DateField(null=True, blank=True)
    claim_deadline = models.DateField(null=True, blank=True)
    return_due_date = models.DateField(null=True, blank=True)
    custodian = models.CharField(max_length=200)
    notes = models.TextField(blank=True)
    released_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    invoked_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['entity','bank_key','instrument_key'], name='unique_entity_security_instrument'),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name='security_amount_positive'),
            models.CheckConstraint(condition=models.Q(released_amount__gte=0,invoked_amount__gte=0,amount__gte=models.F('released_amount')+models.F('invoked_amount')),name='security_exposure_nonnegative')]


class SecurityAction(Envelope):
    DOC_TYPE = 'SECCH'
    RESOURCE = 'contract_security_action'
    instrument = models.ForeignKey(ContractSecurity, on_delete=models.PROTECT, related_name='changes')
    kind = models.CharField(max_length=10)  # renew / release / invoke
    reference = models.CharField(max_length=100)
    reference_key = models.CharField(max_length=100)
    action_date = models.DateField()
    amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    expiry_date = models.DateField(null=True, blank=True)
    claim_deadline = models.DateField(null=True, blank=True)
    return_due_date = models.DateField(null=True, blank=True)
    reason = models.CharField(max_length=1000)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['instrument','reference_key'], name='unique_security_change_reference'),
            models.UniqueConstraint(fields=['instrument'],condition=models.Q(status__in=['draft','returned','in_review']),name='one_pending_security_action')]


class SecurityEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    instrument = models.ForeignKey(ContractSecurity, on_delete=models.PROTECT, related_name='events')
    action = models.OneToOneField(SecurityAction, on_delete=models.PROTECT, null=True, blank=True)
    source_key = models.CharField(max_length=150, unique=True)
    kind = models.CharField(max_length=10)
    delta = models.DecimalField(max_digits=18, decimal_places=2)
    snapshot = models.JSONField()  # exact before / after terms and remaining exposure
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT)
    at = models.DateTimeField(auto_now_add=True)


class SecurityAlert(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    instrument = models.ForeignKey(ContractSecurity, on_delete=models.PROTECT, related_name='alerts')
    source_key = models.CharField(max_length=200, unique=True)
    kind = models.CharField(max_length=12)  # validity / claim / return
    deadline = models.DateField()
    as_of = models.DateField()
    level = models.CharField(max_length=12)
    exposure = models.DecimalField(max_digits=18, decimal_places=2)
    at = models.DateTimeField(auto_now_add=True)


class WorkCategory(Envelope):
    DOC_TYPE = 'WCAT'
    RESOURCE = 'work_category'
    code = models.CharField(max_length=40)
    code_key = models.CharField(max_length=40)
    name = models.CharField(max_length=200)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['entity','code_key'],name='unique_entity_work_category')]


class WorkItem(Envelope):
    DOC_TYPE = 'WORK'
    RESOURCE = 'work_catalogue'
    family = models.UUIDField(default=uuid.uuid4,db_index=True)
    revision = models.PositiveIntegerField(default=0)
    code = models.CharField(max_length=40)
    code_key = models.CharField(max_length=40)
    description = models.TextField()
    uom = models.ForeignKey(Uom,on_delete=models.PROTECT)
    category = models.ForeignKey(WorkCategory,on_delete=models.PROTECT,related_name='works')
    parent = models.ForeignKey('self',on_delete=models.PROTECT,null=True,blank=True,related_name='subworks')
    revision_reason = models.CharField(max_length=1000,blank=True)
    category_snapshot = models.JSONField(default=dict)
    uom_snapshot = models.JSONField(default=dict)
    approved_at = models.DateTimeField(null=True,blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['entity','code_key','revision'],name='unique_entity_work_revision'),
            models.UniqueConstraint(fields=['family','revision'],name='unique_work_family_revision'),
            models.UniqueConstraint(fields=['family'],condition=models.Q(status='approved'),name='one_approved_work_revision'),
            models.UniqueConstraint(fields=['family'],condition=models.Q(status__in=['draft','returned','in_review']),name='one_open_work_revision')]


class WbsWorkBinding(models.Model):
    """Exact approved library revision copied into an existing project WBS node."""
    id = models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    wbs = models.OneToOneField(WbsNode,on_delete=models.PROTECT,related_name='work_binding')
    work = models.ForeignKey(WorkItem,on_delete=models.PROTECT,related_name='project_bindings')
    snapshot = models.JSONField()
    created_by = models.ForeignKey('iam.User',on_delete=models.PROTECT)
    at = models.DateTimeField(auto_now_add=True)


class ScheduleOfRates(Envelope):
    DOC_TYPE = 'SOR'
    RESOURCE = 'schedule_of_rates'
    family = models.UUIDField(default=uuid.uuid4,db_index=True)
    revision = models.PositiveIntegerField(default=0)
    edition_code = models.CharField(max_length=80)
    edition_key = models.CharField(max_length=80)
    publisher = models.CharField(max_length=200)
    region = models.CharField(max_length=200)
    effective_from = models.DateField()
    publication_ref = models.CharField(max_length=200)
    revision_reason = models.CharField(max_length=1000,blank=True)
    notes = models.TextField(blank=True)
    approved_at = models.DateTimeField(null=True,blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['entity','edition_key','revision'],name='unique_entity_sor_revision'),
            models.UniqueConstraint(fields=['family','revision'],name='unique_sor_family_revision'),
            models.UniqueConstraint(fields=['family'],condition=models.Q(status='approved'),name='one_approved_sor_revision'),
            models.UniqueConstraint(fields=['family'],condition=models.Q(status__in=['draft','returned','in_review']),name='one_open_sor_revision')]


class SorLine(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    sor = models.ForeignKey(ScheduleOfRates,on_delete=models.PROTECT,related_name='lines')
    work = models.ForeignKey(WorkItem,on_delete=models.PROTECT)
    rate = models.DecimalField(max_digits=18,decimal_places=4)
    rate_basis = models.CharField(max_length=1000)
    work_snapshot = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['sor','work'],name='unique_sor_work_line'),
            models.CheckConstraint(condition=models.Q(rate__gte=0),name='sor_rate_nonnegative')]


class BillOfQuantities(Envelope):
    DOC_TYPE = 'BOQ'
    RESOURCE = 'client_boq'
    agreement = models.ForeignKey(ClientAgreement,on_delete=models.PROTECT,related_name='boqs')
    revision = models.PositiveIntegerField(default=0)
    effective_date = models.DateField()
    revision_reason = models.CharField(max_length=1000,blank=True)
    value_basis = models.CharField(max_length=1000)
    reconciliation_note = models.CharField(max_length=1000,blank=True)
    total = models.DecimalField(max_digits=18,decimal_places=2,default=0)
    approved_at = models.DateTimeField(null=True,blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['agreement','revision'],name='unique_client_boq_revision'),
            models.UniqueConstraint(fields=['agreement'],condition=models.Q(status='approved'),name='one_approved_client_boq'),
            models.UniqueConstraint(fields=['agreement'],condition=models.Q(status__in=['draft','returned','in_review']),name='one_open_client_boq')]


class BoqLine(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    boq = models.ForeignKey(BillOfQuantities,on_delete=models.PROTECT,related_name='lines')
    code = models.CharField(max_length=40)
    code_key = models.CharField(max_length=40)
    description = models.TextField()
    work = models.ForeignKey(WorkItem,on_delete=models.PROTECT)
    sor_line = models.ForeignKey(SorLine,on_delete=models.PROTECT,null=True,blank=True)
    qty = models.DecimalField(max_digits=18,decimal_places=3)
    rate = models.DecimalField(max_digits=18,decimal_places=4)
    amount = models.DecimalField(max_digits=18,decimal_places=2)
    rate_basis = models.CharField(max_length=1000)
    snapshot = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['boq','code_key'],name='unique_boq_line_code'),
            models.CheckConstraint(condition=models.Q(qty__gt=0,rate__gte=0),name='boq_qty_rate_valid')]


# ---- PL-01 Project Master ------------------------------------------------------------------------------------------
CLIENT_AUTHORITIES = ['NHAI', 'MORTH', 'NHIDCL', 'STATE_PWD', 'STATE_RDC', 'RAILWAYS', 'RVNL', 'METRO', 'MUNICIPAL', 'PRIVATE', 'OTHER']
WORK_TYPES = ['MAJOR_BRIDGE', 'MINOR_BRIDGE', 'ROB', 'RUB', 'FLYOVER', 'VIADUCT', 'ELEVATED_CORRIDOR', 'CABLE_STAYED', 'SUSPENSION_BRIDGE', 'TRUSS_GIRDER_BRIDGE', 'FOB', 'CULVERT', 'OTHER']
CONTRACT_MODES = ['ITEM_RATE', 'EPC', 'HAM', 'BOT', 'PERCENTAGE', 'LUMP_SUM']


class ProjectProfile(models.Model):
    """Govt bridge contract particulars of a project (client authority, package, location, contract)."""
    project = models.OneToOneField(Project, on_delete=models.PROTECT, primary_key=True, related_name='profile')
    client_authority = models.CharField(max_length=20, default='OTHER')
    client_division = models.CharField(max_length=200, blank=True)
    agreement = models.ForeignKey(ClientAgreement, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    contract_mode = models.CharField(max_length=20, default='ITEM_RATE')
    work_type = models.CharField(max_length=20, default='MAJOR_BRIDGE')
    contract_value = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    state = models.CharField(max_length=100, blank=True)
    district = models.CharField(max_length=100, blank=True)
    location = models.CharField(max_length=300, blank=True)
    chainage_from = models.CharField(max_length=30, blank=True)
    chainage_to = models.CharField(max_length=30, blank=True)
    map_link = models.URLField(max_length=500, blank=True)  # Google Maps (or any map) link to the site
    engineer = models.CharField(max_length=200, blank=True)  # Independent / Authority Engineer
    description = models.TextField(blank=True)


class ProjectCalendar(models.Model):
    """Append-only calendar versions; schedules (PL-09) store the version they were computed with."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name='calendars')
    version_no = models.PositiveIntegerField()
    weekly_off = models.JSONField(default=list)  # ISO weekday numbers 1=Mon … 7=Sun
    holidays = models.JSONField(default=list)  # [{"date": "2026-01-26", "name": "Republic Day"}]
    hours_per_day = models.DecimalField(max_digits=4, decimal_places=2, default=8)
    effective_from = models.DateField()
    note = models.CharField(max_length=1000, blank=True)
    created_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-version_no']
        constraints = [models.UniqueConstraint(fields=['project', 'version_no'], name='unique_project_calendar_version')]


class ProjectLifecycleEvent(models.Model):
    """Append-only project lifecycle trail with the exact readiness / closure review that justified it."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name='lifecycle')
    kind = models.CharField(max_length=30)  # created / updated / activated / closed / calendar / team_added / team_revoked / site_added / store_added
    reason = models.CharField(max_length=2000, blank=True)
    snapshot = models.JSONField(default=dict)
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-at']

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise RuntimeError('Project lifecycle events are append-only')
        super().save(*args, **kwargs)


class ProjectCorrection(Envelope):
    """Approved, time-bound correction window that reopens entry on a closed project (PL-01)."""
    DOC_TYPE = 'PCW'
    RESOURCE = 'project_correction'
    reason = models.CharField(max_length=2000)
    valid_from = models.DateField()
    valid_until = models.DateField()
    approved_at = models.DateTimeField(null=True, blank=True)



# ---- PL-08 WBS structure versions and controlled revisions ------------------------------------------------------------
class WbsStructureVersion(models.Model):
    """Append-only published snapshot of a project's WBS tree (paths as they were at that version)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name='wbs_versions')
    version_no = models.PositiveIntegerField()
    tree = models.JSONField()
    reason = models.CharField(max_length=2000, blank=True)
    change = models.ForeignKey('WbsChange', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    created_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-version_no']
        constraints = [models.UniqueConstraint(fields=['project', 'version_no'], name='unique_wbs_structure_version')]


class WbsChange(Envelope):
    """Controlled revision of published WBS structure (reparent / recode / quantity / deactivate), PM approved."""
    DOC_TYPE = 'WBSC'
    RESOURCE = 'wbs_change'
    reason = models.CharField(max_length=2000)
    lines = models.JSONField(default=list)  # [{node, kind, after:{...}, before:{...}}]
    applied_at = models.DateTimeField(null=True, blank=True)


class WbsNodeEvent(models.Model):
    """Append-only node history; `before.path` keeps the reference used by older reports."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    node = models.ForeignKey(WbsNode, on_delete=models.PROTECT, related_name='events')
    change = models.ForeignKey(WbsChange, on_delete=models.PROTECT, null=True, blank=True, related_name='events')
    kind = models.CharField(max_length=20)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-at']


# ---- PL-09 / PL-10 / PL-11 planning, scheduling and rescheduling ----------------------------------------------------
class Schedule(Envelope):
    """A schedule revision. The first approved revision is the original baseline; later approvals become the current plan."""
    DOC_TYPE = 'SCH'
    RESOURCE = 'schedule'
    revision_no = models.PositiveIntegerField()
    source = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    calendar = models.ForeignKey(ProjectCalendar, on_delete=models.PROTECT, related_name='+')
    start_date = models.DateField()
    data_date = models.DateField(null=True, blank=True)
    reason = models.CharField(max_length=2000)
    is_baseline = models.BooleanField(default=False)
    is_current = models.BooleanField(default=False)
    calculated_at = models.DateTimeField(null=True, blank=True)
    finish_date = models.DateField(null=True, blank=True)
    issues = models.JSONField(default=list)
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_snapshot = models.JSONField(default=dict)  # frozen activity dates at approval

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['project', 'revision_no'], name='unique_schedule_revision'),
                       models.UniqueConstraint(fields=['project'], condition=models.Q(is_current=True), name='one_current_schedule'),
                       models.UniqueConstraint(fields=['project'], condition=models.Q(is_baseline=True), name='one_original_baseline'),
                       models.UniqueConstraint(fields=['project'], condition=models.Q(status__in=['draft', 'returned', 'in_review']), name='one_open_schedule_revision')]


class Activity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    schedule = models.ForeignKey(Schedule, on_delete=models.CASCADE, related_name='activities')
    key = models.CharField(max_length=30)  # stable across revisions (A100 …)
    name = models.CharField(max_length=200)
    wbs = models.ForeignKey(WbsNode, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    duration = models.PositiveIntegerField(default=1)  # working days; 0 = milestone
    is_milestone = models.BooleanField(default=False)
    constraint_start = models.DateField(null=True, blank=True)  # start no earlier than
    crew = models.CharField(max_length=100, blank=True)
    crew_size = models.PositiveIntegerField(default=0)
    start = models.DateField(null=True, blank=True)
    finish = models.DateField(null=True, blank=True)
    total_float = models.IntegerField(null=True, blank=True)
    is_critical = models.BooleanField(default=False)
    adjustments = models.JSONField(default=list)
    actual_start = models.DateField(null=True, blank=True)
    actual_finish = models.DateField(null=True, blank=True)
    percent_complete = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    sort_order = models.PositiveIntegerField(default=0)
    planned_qty = models.DecimalField(max_digits=18, decimal_places=3, null=True, blank=True)  # PL-06 work limit
    uom = models.ForeignKey(Uom, on_delete=models.PROTECT, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['sort_order', 'key']
        constraints = [models.UniqueConstraint(fields=['schedule', 'key'], name='unique_activity_key')]


class ActivityLink(models.Model):
    TYPES = ['FS', 'SS', 'FF', 'SF']
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    schedule = models.ForeignKey(Schedule, on_delete=models.CASCADE, related_name='links')
    predecessor = models.ForeignKey(Activity, on_delete=models.CASCADE, related_name='successor_links')
    successor = models.ForeignKey(Activity, on_delete=models.CASCADE, related_name='predecessor_links')
    type = models.CharField(max_length=2, default='FS')
    lag = models.IntegerField(default=0)  # working days

    class Meta:
        constraints = [models.UniqueConstraint(fields=['predecessor', 'successor'], name='unique_activity_link')]


class ProgressEvent(models.Model):
    """Append-only actual progress per activity key (DPR feeds this); revisions never rewrite it."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name='progress_events')
    activity_key = models.CharField(max_length=30)
    actual_start = models.DateField(null=True, blank=True)
    actual_finish = models.DateField(null=True, blank=True)
    percent_complete = models.DecimalField(max_digits=5, decimal_places=2)
    source = models.CharField(max_length=60)  # manual / dpr:<id>
    source_key = models.CharField(max_length=150, unique=True)
    note = models.CharField(max_length=1000, blank=True)
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-at']



# ---- PL-06 activity breakdown & daily progress report ---------------------------------------------------------------
DELAY_CATEGORIES = ['weather', 'drawing', 'client_decision', 'material', 'labour', 'equipment', 'utility_shifting', 'row_land', 'traffic_block', 'other']


class Dpr(Envelope):
    DOC_TYPE = 'DPR'
    RESOURCE = 'dpr'
    report_date = models.DateField()
    shift = models.CharField(max_length=10, default='day')  # day / night / general
    weather = models.CharField(max_length=60, blank=True)
    remarks = models.TextField(blank=True)
    operation_id = models.CharField(max_length=80)  # client-generated; offline retries replay the same DPR
    schedule = models.ForeignKey(Schedule, on_delete=models.PROTECT, related_name='+')
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['project', 'operation_id'], name='unique_dpr_operation'),
                       models.UniqueConstraint(fields=['project', 'site', 'report_date', 'shift'], condition=~models.Q(status__in=['cancelled', 'rejected']), name='one_dpr_per_site_shift')]


class DprLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dpr = models.ForeignKey(Dpr, on_delete=models.CASCADE, related_name='lines')
    activity_key = models.CharField(max_length=30)
    activity_name = models.CharField(max_length=200)
    wbs = models.ForeignKey(WbsNode, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    uom = models.CharField(max_length=10, blank=True)
    planned_qty = models.DecimalField(max_digits=18, decimal_places=3, null=True, blank=True)
    previous_qty = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    qty = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    percent_after = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    completed = models.BooleanField(default=False)
    constraint_note = models.CharField(max_length=1000, blank=True)
    drawing_ref = models.CharField(max_length=120, blank=True)  # PL-05: drawing revision used at capture
    drawing_revision = models.ForeignKey('DrawingRevision', on_delete=models.PROTECT, null=True, blank=True, related_name='+')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['dpr', 'activity_key'], name='unique_dpr_activity')]


class DprResource(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dpr = models.ForeignKey(Dpr, on_delete=models.CASCADE, related_name='resources')
    kind = models.CharField(max_length=10)  # manpower / equipment
    category = models.CharField(max_length=100)  # e.g. Skilled — bar bender / Piling rig
    contractor = models.CharField(max_length=200, blank=True)
    count = models.PositiveIntegerField(default=0)
    hours = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    idle_hours = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    idle_reason = models.CharField(max_length=300, blank=True)


class DprDelay(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dpr = models.ForeignKey(Dpr, on_delete=models.CASCADE, related_name='delays')
    activity_key = models.CharField(max_length=30, blank=True)
    category = models.CharField(max_length=20)
    hours_lost = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    description = models.CharField(max_length=1000)



# ---- PL-05 drawing management -------------------------------------------------------------------------------------
DRAWING_DISCIPLINES = ['structural', 'geotechnical', 'highway', 'drainage', 'utility', 'architectural', 'electrical', 'temporary_works']
DRAWING_TYPES = ['gad', 'general_arrangement', 'structural', 'reinforcement', 'cable_profile', 'bearing_layout', 'launching_scheme', 'shop_drawing', 'other']
DRAWING_PURPOSES = ['information', 'approval', 'construction']  # construction = GFC


class Drawing(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name='drawings')
    number = models.CharField(max_length=80)
    number_key = models.CharField(max_length=80)
    title = models.CharField(max_length=300)
    discipline = models.CharField(max_length=20)
    drawing_type = models.CharField(max_length=24)
    wbs = models.ManyToManyField(WbsNode, blank=True, related_name='drawings')
    created_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ['number']
        constraints = [models.UniqueConstraint(fields=['project', 'number_key'], name='unique_project_drawing_number')]

    @property
    def entity_id(self):
        return self.project.entity_id


class DrawingRevision(Envelope):
    DOC_TYPE = 'DRG'
    RESOURCE = 'drawing'
    drawing = models.ForeignKey(Drawing, on_delete=models.PROTECT, related_name='revisions')
    revision_code = models.CharField(max_length=10)
    purpose = models.CharField(max_length=15, default='construction')
    change_note = models.CharField(max_length=2000, blank=True)
    client_approval_ref = models.CharField(max_length=200, blank=True)  # IE / AE / client letter for GFC
    file_snapshot = models.JSONField(default=dict)  # exact issued file revision + checksum
    issued_at = models.DateTimeField(null=True, blank=True)
    issued_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    superseded_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['drawing', 'revision_code'], name='unique_drawing_revision_code'),
                       models.UniqueConstraint(fields=['drawing'], condition=models.Q(status='issued'), name='one_current_issued_revision'),
                       models.UniqueConstraint(fields=['drawing'], condition=models.Q(status__in=['draft', 'returned', 'in_review', 'approved']), name='one_open_drawing_revision')]


class DrawingDistribution(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    revision = models.ForeignKey(DrawingRevision, on_delete=models.PROTECT, related_name='distribution')
    user = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    notified_at = models.DateTimeField(auto_now_add=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['revision', 'user'], name='unique_drawing_recipient')]


# ---- PL-03 / PL-04 estimate, resource build-up and rate analysis ---------------------------------------------------
RESOURCE_TYPES = ['material', 'labour', 'equipment', 'subcontract']


class ResourceRate(models.Model):
    """Append-only dated rate master per legal entity; estimates snapshot a row and never follow later edits."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    resource_type = models.CharField(max_length=12)
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=200)
    uom = models.ForeignKey(Uom, on_delete=models.PROTECT, related_name='+')
    rate = models.DecimalField(max_digits=18, decimal_places=4)
    effective_from = models.DateField()
    source = models.CharField(max_length=300)  # e.g. PO average / labour notification / hire quote
    item = models.ForeignKey('masters.Item', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    created_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['code', '-effective_from']
        constraints = [models.UniqueConstraint(fields=['entity', 'code', 'effective_from'], name='unique_rate_code_date'),
                       models.CheckConstraint(condition=models.Q(rate__gte=0), name='resource_rate_nonnegative')]


class ProjectEstimate(Envelope):
    DOC_TYPE = 'EST'
    RESOURCE = 'estimate'
    revision_no = models.PositiveIntegerField()
    previous = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    title = models.CharField(max_length=200)
    rate_date = models.DateField()  # rates are snapshotted as of this date
    overhead_pct = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    variance_note = models.TextField(blank=True)
    direct_cost = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    overhead = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['project', 'revision_no'], name='unique_estimate_revision'),
                       models.UniqueConstraint(fields=['project'], condition=models.Q(status='approved'), name='one_approved_estimate'),
                       models.UniqueConstraint(fields=['project'], condition=models.Q(status__in=['draft', 'returned', 'in_review']), name='one_open_estimate')]


class EstimateLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    estimate = models.ForeignKey(ProjectEstimate, on_delete=models.CASCADE, related_name='lines')
    key = models.CharField(max_length=40)  # BOQ item code or own code; stable across revisions
    description = models.CharField(max_length=500)
    uom = models.CharField(max_length=10)
    quantity = models.DecimalField(max_digits=18, decimal_places=3)
    qty_source = models.CharField(max_length=200)  # e.g. Client BOQ BOQ/APC/… item 2.1 / WBS 1.2 / manual take-off
    boq_line = models.ForeignKey(BoqLine, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    wbs = models.ForeignKey(WbsNode, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    site = models.ForeignKey('core.Site', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    direct_cost = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    unit_rate = models.DecimalField(max_digits=18, decimal_places=2, default=0)  # incl. overhead
    amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'key']
        constraints = [models.UniqueConstraint(fields=['estimate', 'key'], name='unique_estimate_line_key'),
                       models.CheckConstraint(condition=models.Q(quantity__gt=0), name='estimate_qty_positive')]


class EstimateResource(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    line = models.ForeignKey(EstimateLine, on_delete=models.CASCADE, related_name='resources')
    resource_type = models.CharField(max_length=12)
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=200)
    uom = models.CharField(max_length=10)
    norm = models.DecimalField(max_digits=18, decimal_places=6)  # resource units per unit of work
    productivity = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)  # units of work per resource unit (alt. basis)
    wastage_pct = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    rate = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)  # snapshot; null = missing
    rate_date = models.DateField(null=True, blank=True)
    rate_source = models.CharField(max_length=300, blank=True)
    rate_ref = models.ForeignKey(ResourceRate, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    qty_before_wastage = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    qty = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    cost = models.DecimalField(max_digits=18, decimal_places=2, default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['line', 'code'], name='unique_line_resource')]


# ---- PL-07 budgeting & forecasting ----------------------------------------------------------------------------------
COST_CATEGORIES = ['material', 'labour', 'equipment', 'subcontract', 'overhead', 'other']


class Budget(Envelope):
    """Versioned WBS × cost category × period budget. First approval = original baseline (never rewritten)."""
    DOC_TYPE = 'BUD'
    RESOURCE = 'budget'
    revision_no = models.PositiveIntegerField()
    previous = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    reason = models.CharField(max_length=2000)
    source_estimate = models.ForeignKey(ProjectEstimate, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    total = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    is_baseline = models.BooleanField(default=False)
    is_current = models.BooleanField(default=False)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['project', 'revision_no'], name='unique_budget_revision'),
                       models.UniqueConstraint(fields=['project'], condition=models.Q(is_current=True), name='one_current_budget'),
                       models.UniqueConstraint(fields=['project'], condition=models.Q(is_baseline=True), name='one_original_budget'),
                       models.UniqueConstraint(fields=['project'], condition=models.Q(status__in=['draft', 'returned', 'in_review']), name='one_open_budget')]


class BudgetLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    budget = models.ForeignKey(Budget, on_delete=models.CASCADE, related_name='lines')
    wbs = models.ForeignKey(WbsNode, on_delete=models.PROTECT, related_name='+')
    category = models.CharField(max_length=12)
    period = models.CharField(max_length=7)  # YYYY-MM
    amount = models.DecimalField(max_digits=18, decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['budget', 'wbs', 'category', 'period'], name='unique_budget_cell'),
                       models.CheckConstraint(condition=models.Q(amount__gte=0), name='budget_amount_nonnegative')]


class ForecastVersion(models.Model):
    """Named, frozen forecast scenario: budget vs actual / committed / uncommitted forecast at a cut-off."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name='forecasts')
    name = models.CharField(max_length=120)
    as_of = models.DateField()
    budget = models.ForeignKey(Budget, on_delete=models.PROTECT, related_name='+')
    assumptions = models.TextField()
    method = models.CharField(max_length=20)  # remaining_budget / manual
    rows = models.JSONField()
    totals = models.JSONField()
    fingerprint = models.CharField(max_length=64)
    created_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['project', 'name'], name='unique_forecast_name')]


# ---- Govt contract administration: terms, EOT / LD, IE-AE inspections, advances, price variation ------------------
class ContractTerms(Envelope):
    """PM-approved commercial terms of the signed agreement used by LD, advance recovery and price variation."""
    DOC_TYPE = 'CTR'
    RESOURCE = 'contract_terms'
    agreement = models.ForeignKey(ClientAgreement, on_delete=models.PROTECT, related_name='terms')
    revision = models.PositiveIntegerField(default=0)
    ld_basis = models.CharField(max_length=8, default='week')  # day / week
    ld_rate_pct = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal('0.05'))  # % of contract value per day/week
    ld_cap_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('10'))
    mob_advance_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('10'))
    machinery_advance_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('5'))
    advance_interest_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0'))
    recovery_start_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('10'))
    recovery_end_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('80'))
    retention_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('5'))
    dlp_months = models.PositiveIntegerField(default=60)
    pv_fixed_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('15'))  # non-adjustable portion
    pv_base_date = models.DateField(null=True, blank=True)
    pv_components = models.JSONField(default=list)  # [{code,name,weight,series,baseIndex}]
    notes = models.TextField(blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['project'], condition=models.Q(status='approved'), name='one_approved_contract_terms'),
                       models.UniqueConstraint(fields=['project'], condition=models.Q(status__in=['draft', 'returned', 'in_review']), name='one_open_contract_terms')]


class EotClaim(Envelope):
    DOC_TYPE = 'EOT'
    RESOURCE = 'eot'
    agreement = models.ForeignKey(ClientAgreement, on_delete=models.PROTECT, related_name='eot_claims')
    cause = models.CharField(max_length=20)  # client_delay / drawing / row_land / utility / force_majeure / variation / other
    hindrance_from = models.DateField()
    hindrance_to = models.DateField()
    claimed_days = models.PositiveIntegerField()
    justification = models.TextField()
    hindrance_snapshot = models.JSONField(default=dict)  # DPR delay hours by category in the window, frozen at submit
    client_ref = models.CharField(max_length=200, blank=True)
    submitted_to_client_on = models.DateField(null=True, blank=True)
    granted_days = models.PositiveIntegerField(null=True, blank=True)
    with_ld = models.BooleanField(default=False)  # granted with LD (time only) vs without LD
    with_pv = models.BooleanField(default=True)
    decision_ref = models.CharField(max_length=200, blank=True)
    decided_on = models.DateField(null=True, blank=True)


class LdEntry(models.Model):
    """Append-only LD levied / withheld / released by the client against RA bills."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name='ld_entries')
    kind = models.CharField(max_length=10)  # levied / withheld / released
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    bill_ref = models.CharField(max_length=100)
    on = models.DateField()
    note = models.CharField(max_length=1000, blank=True)
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)


class InspectionVisit(Envelope):
    """Independent / Authority Engineer (or client) site inspection with observations tracked to closure."""
    DOC_TYPE = 'IEV'
    RESOURCE = 'ie_inspection'
    visit_date = models.DateField()
    inspector = models.CharField(max_length=200)
    inspector_org = models.CharField(max_length=10)  # IE / AE / client / third_party
    kind = models.CharField(max_length=20)  # routine / stage / hold_point / test_witness / joint_measurement
    wbs = models.ForeignKey(WbsNode, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    location = models.CharField(max_length=300, blank=True)
    summary = models.TextField(blank=True)
    letter_ref = models.CharField(max_length=200, blank=True)
    hold_point_released = models.BooleanField(null=True, blank=True)


class InspectionObservation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    visit = models.ForeignKey(InspectionVisit, on_delete=models.CASCADE, related_name='observations')
    seq = models.PositiveIntegerField()
    severity = models.CharField(max_length=10)  # minor / major / critical
    description = models.TextField()
    required_action = models.TextField(blank=True)
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, default='open')  # open / responded / closed
    response = models.TextField(blank=True)
    responded_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    responded_at = models.DateTimeField(null=True, blank=True)
    closure_ref = models.CharField(max_length=200, blank=True)
    closed_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['seq']
        constraints = [models.UniqueConstraint(fields=['visit', 'seq'], name='unique_observation_seq')]


class ContractAdvance(Envelope):
    DOC_TYPE = 'ADV'
    RESOURCE = 'contract_advance'
    kind = models.CharField(max_length=12)  # mobilisation / machinery
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    received_on = models.DateField()
    client_ref = models.CharField(max_length=200)
    security = models.ForeignKey(ContractSecurity, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    interest_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    recovery_start_pct = models.DecimalField(max_digits=5, decimal_places=2)
    recovery_end_pct = models.DecimalField(max_digits=5, decimal_places=2)


class AdvanceRecovery(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advance = models.ForeignKey(ContractAdvance, on_delete=models.PROTECT, related_name='recoveries')
    bill_ref = models.CharField(max_length=100)
    bill_date = models.DateField()
    cumulative_work_value = models.DecimalField(max_digits=18, decimal_places=2)
    principal = models.DecimalField(max_digits=18, decimal_places=2)
    interest = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    expected_cumulative = models.DecimalField(max_digits=18, decimal_places=2)
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['bill_date', 'at']
        constraints = [models.UniqueConstraint(fields=['advance', 'bill_ref'], name='unique_advance_bill')]


class PriceIndex(models.Model):
    """Published index values (RBI WPI / Labour Bureau CPI / MoRTH-notified series) by month."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    series = models.CharField(max_length=60)
    month = models.CharField(max_length=7)  # YYYY-MM
    value = models.DecimalField(max_digits=12, decimal_places=3)
    source = models.CharField(max_length=300)
    created_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['series', 'month']
        constraints = [models.UniqueConstraint(fields=['org', 'series', 'month'], name='unique_index_month')]


class PriceVariationClaim(Envelope):
    DOC_TYPE = 'PVC'
    RESOURCE = 'price_variation'
    terms = models.ForeignKey(ContractTerms, on_delete=models.PROTECT, related_name='+')
    period = models.CharField(max_length=7)  # YYYY-MM of work done
    bill_ref = models.CharField(max_length=100)
    work_value = models.DecimalField(max_digits=18, decimal_places=2)  # R: value of work in the period (net of advances / free-issue)
    excluded_note = models.CharField(max_length=1000, blank=True)
    computation = models.JSONField(default=dict)  # frozen components with indices
    amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['project', 'period'], condition=~models.Q(status__in=['cancelled', 'rejected']), name='one_pv_claim_per_period')]


# ---- ⭐ Bridge registers: structure, piling, BBS, prestressing & grouting, girder casting & launching ---------------
ELEMENT_TYPES = ['foundation', 'pile', 'well', 'pile_cap', 'pier', 'pier_cap', 'abutment', 'bearing', 'span', 'girder', 'deck_slab', 'expansion_joint', 'crash_barrier', 'approach_slab']


class StructureElement(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name='structure')
    parent = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='children')
    element_type = models.CharField(max_length=20)
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=200, blank=True)
    chainage = models.CharField(max_length=30, blank=True)
    span_length_m = models.DecimalField(max_digits=8, decimal_places=3, null=True, blank=True)
    wbs = models.ForeignKey(WbsNode, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    drawing = models.ForeignKey('Drawing', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    stages = models.JSONField(default=list)  # planned construction stages in order
    design = models.JSONField(default=dict)  # e.g. pile: dia_mm, cutoff_level, founding_level, design_length_m; girder: grade, required_strength
    created_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ['code']
        constraints = [models.UniqueConstraint(fields=['project', 'code'], name='unique_structure_code')]

    @property
    def entity_id(self):
        return self.project.entity_id


class StageRecord(models.Model):
    """Append-only stage completion per element (pour card / DPR / IE approval references)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    element = models.ForeignKey(StructureElement, on_delete=models.PROTECT, related_name='stage_records')
    stage = models.CharField(max_length=60)
    completed_on = models.DateField()
    reference = models.CharField(max_length=200, blank=True)
    ie_approval_ref = models.CharField(max_length=200, blank=True)
    data = models.JSONField(default=dict)  # register-specific measurements (bore log, concreting, stressing, grouting, launching)
    remarks = models.CharField(max_length=1000, blank=True)
    flags = models.JSONField(default=list)
    actor = models.ForeignKey('iam.User', on_delete=models.PROTECT, related_name='+')
    verified_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    verified_at = models.DateTimeField(null=True, blank=True)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['completed_on', 'at']
        constraints = [models.UniqueConstraint(fields=['element', 'stage'], name='unique_element_stage')]


class Bbs(Envelope):
    DOC_TYPE = 'BBS'
    RESOURCE = 'bbs'
    element = models.ForeignKey(StructureElement, on_delete=models.PROTECT, related_name='bbs')
    revision = models.PositiveIntegerField(default=0)
    drawing_revision = models.ForeignKey('DrawingRevision', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    total_kg = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['element', 'revision'], name='unique_bbs_revision'),
                       models.UniqueConstraint(fields=['element'], condition=models.Q(status='approved'), name='one_approved_bbs')]


class BbsLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bbs = models.ForeignKey(Bbs, on_delete=models.CASCADE, related_name='lines')
    bar_mark = models.CharField(max_length=20)
    dia_mm = models.PositiveIntegerField()
    shape_code = models.CharField(max_length=10)  # IS 2502 shape code
    members = models.PositiveIntegerField()
    bars_per_member = models.PositiveIntegerField()
    cut_length_mm = models.PositiveIntegerField()
    total_length_m = models.DecimalField(max_digits=14, decimal_places=3)
    unit_weight = models.DecimalField(max_digits=8, decimal_places=4)  # kg/m = d²/162
    weight_kg = models.DecimalField(max_digits=14, decimal_places=3)
    remarks = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['bbs', 'bar_mark'], name='unique_bbs_bar_mark')]


class ProjectCompletion(models.Model):
    """⭐ Physical completion / taking-over recorded from the client's completion certificate; starts the Defect Liability Period."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.OneToOneField('core.Project', on_delete=models.PROTECT, related_name='completion')
    completed_on = models.DateField()
    certificate_ref = models.CharField(max_length=200)
    issued_by = models.CharField(max_length=200, blank=True)
    retention_released = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    dlp_closed_on = models.DateField(null=True, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    recorded_at = models.DateTimeField(auto_now=True)
