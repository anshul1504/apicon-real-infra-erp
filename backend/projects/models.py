"""WBS skeleton and the government tender / client agreement foundation."""
import uuid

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
WORK_TYPES = ['MAJOR_BRIDGE', 'MINOR_BRIDGE', 'ROB', 'RUB', 'FLYOVER', 'VIADUCT', 'ELEVATED_CORRIDOR', 'CABLE_STAYED', 'CULVERT', 'OTHER']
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
