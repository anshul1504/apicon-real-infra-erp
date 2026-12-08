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
