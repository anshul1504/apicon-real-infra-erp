"""HR-17 redevelopment / R&R tenant management · HR-18 parking management.

⭐ Bridge / road-widening and metro work displaces households and shops along the alignment. A tenant case records the
project-affected household (PAH) at its origin structure (chainage, survey / CTS no.), verifies eligibility against the
cut-off date (RFCTLARR Act 2013 / state SRA policy), approves the entitlement (rehab unit, transit rent, shifting
allowance) and tracks milestones to handover. Household members, contact and identity are restricted PII.
Allotments: provisional or final; a rehab unit can carry only one active final allotment (DB constraint) and a conflicting
allotment goes through an authorised override stage that supersedes the earlier one atomically.
Parking: bay inventory per site / building; allocations are confirmed only when no other confirmed allocation of the same
bay overlaps the dates — extensions are checked against the same rule.
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.models import Envelope

Z = Decimal('0')
USAGE = ['residential', 'commercial', 'mixed', 'religious', 'other']
OCCUPANCY = ['owner', 'tenant', 'licensee', 'encroacher']
ELIGIBILITY = ['pending', 'eligible', 'ineligible']
MILESTONES = ['survey', 'notice_served', 'eligibility_verified', 'entitlement_approved', 'vacated', 'transit', 'allotted', 'handed_over']
UNIT_STATUS = ['available', 'reserved', 'allotted', 'handed_over', 'blocked']
ALLOT_KINDS = ['provisional', 'final']
ACTIVE_ALLOT = ['approved', 'handed_over']
BAY_CATEGORIES = ['car', 'two_wheeler', 'truck', 'ev', 'visitor', 'official']
PARTY_KINDS = ['employee', 'tenant', 'contractor', 'client_official', 'visitor', 'company_vehicle']  # tenant = R&R household (E2E-06)


class TenantCase(Envelope):
    """One project-affected household / shop at its origin structure."""
    DOC_TYPE = 'TNC'
    RESOURCE = 'tenant_case'
    survey_ref = models.CharField(max_length=60)  # biometric / socio-economic survey no.
    head_name = models.CharField(max_length=120)
    origin_structure = models.CharField(max_length=60)  # structure / door no. on the alignment
    origin_address = models.CharField(max_length=300, blank=True)
    chainage = models.CharField(max_length=30, blank=True)  # ⭐ km chainage on the alignment
    cts_no = models.CharField(max_length=60, blank=True)  # survey / CTS / gat no.
    usage = models.CharField(max_length=20, default='residential')
    occupancy = models.CharField(max_length=20, default='tenant')
    carpet_area = models.DecimalField(max_digits=8, decimal_places=2, default=Z)  # sq m at origin
    occupied_since = models.DateField(null=True, blank=True)
    cut_off_date = models.DateField(null=True, blank=True)  # eligibility cut-off of the scheme
    # restricted PII
    contact = models.CharField(max_length=40, blank=True)
    id_kind = models.CharField(max_length=30, blank=True)  # aadhaar / voter id / ration card
    id_last4 = models.CharField(max_length=4, blank=True)  # never the full number
    members = models.JSONField(default=list)  # [{name, relation, age}]
    bank_last4 = models.CharField(max_length=4, blank=True)
    # verification & entitlement
    eligibility = models.CharField(max_length=20, default='pending')
    eligibility_note = models.CharField(max_length=500, blank=True)
    entitled_usage = models.CharField(max_length=20, blank=True)
    entitled_area = models.DecimalField(max_digits=8, decimal_places=2, default=Z)  # sq m rehab carpet area
    transit_rent = models.DecimalField(max_digits=10, decimal_places=2, default=Z)  # per month
    shifting_allowance = models.DecimalField(max_digits=10, decimal_places=2, default=Z)
    milestones = models.JSONField(default=dict)  # code → {on, by, note}
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['project', 'survey_ref'], condition=~Q(status__in=['cancelled', 'rejected']), name='unique_tenant_survey_ref')]


class RehabUnit(models.Model):
    """Rehabilitation tenement / shop built or purchased for allotment."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, related_name='+')
    building = models.CharField(max_length=60)
    unit_no = models.CharField(max_length=30)
    floor = models.CharField(max_length=10, blank=True)
    usage = models.CharField(max_length=20, default='residential')
    carpet_area = models.DecimalField(max_digits=8, decimal_places=2)
    status = models.CharField(max_length=20, default='available')
    blocked_reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ['building', 'unit_no']
        constraints = [models.UniqueConstraint(fields=['project', 'building', 'unit_no'], name='unique_rehab_unit')]

    def __str__(self): return f'{self.building}-{self.unit_no}'


class TenantAllotment(Envelope):
    """Provisional / final allotment of a rehab unit to an approved case. Override supersedes the conflicting allotment."""
    DOC_TYPE = 'ALT'
    RESOURCE = 'tenant_allotment'
    case = models.ForeignKey(TenantCase, on_delete=models.PROTECT, related_name='allotments')
    unit = models.ForeignKey(RehabUnit, on_delete=models.PROTECT, related_name='allotments')
    kind = models.CharField(max_length=12, default='final')
    reason = models.CharField(max_length=500, blank=True)
    override_of = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='overridden_by')
    override_reason = models.CharField(max_length=500, blank=True)
    lottery_ref = models.CharField(max_length=60, blank=True)  # draw / committee resolution ref
    approved_at = models.DateTimeField(null=True, blank=True)
    handed_over_at = models.DateTimeField(null=True, blank=True)
    handover_note = models.CharField(max_length=500, blank=True)
    superseded_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['unit'], condition=Q(kind='final', status__in=ACTIVE_ALLOT), name='one_active_final_allotment_per_unit'),
            models.UniqueConstraint(fields=['case'], condition=Q(kind='final', status__in=ACTIVE_ALLOT), name='one_active_final_allotment_per_case'),
        ]


class ParkingBay(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, null=True, blank=True, related_name='+')  # blank = HO
    site = models.ForeignKey('core.Site', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    building = models.CharField(max_length=60)  # HO tower / site office / batching plant yard
    level = models.CharField(max_length=20, blank=True)
    code = models.CharField(max_length=20)
    category = models.CharField(max_length=20, default='car')
    covered = models.BooleanField(default=False)
    ev_charger = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    notes = models.CharField(max_length=200, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['building', 'level', 'code']
        constraints = [models.UniqueConstraint(fields=['entity', 'building', 'code'], name='unique_parking_bay')]


class ParkingAllocation(Envelope):
    """Reserve → approve (confirmed, overlap-checked under a bay lock) → release / extend / expire."""
    DOC_TYPE = 'PRK'
    RESOURCE = 'parking_allocation'
    bay = models.ForeignKey(ParkingBay, on_delete=models.PROTECT, related_name='allocations')
    party_kind = models.CharField(max_length=20, default='employee')
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, null=True, blank=True, related_name='parking_allocations')
    tenant_case = models.ForeignKey('hr.TenantCase', on_delete=models.PROTECT, null=True, blank=True, related_name='parking_allocations')
    party_name = models.CharField(max_length=120)
    vehicle_no = models.CharField(max_length=15)  # normalised MH12AB1234
    vehicle_kind = models.CharField(max_length=20, default='car')
    start_date = models.DateField()
    end_date = models.DateField()
    purpose = models.CharField(max_length=300, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)
    history = models.JSONField(default=list)  # [{at, by, action, from, to, note}]

    class Meta(Envelope.Meta):
        ordering = ['-start_date']
