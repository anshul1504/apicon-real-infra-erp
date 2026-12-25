"""⭐ SEC-01..08 Security & Guards (client requirement 2026-12-25) for bridge sites, camps, stores and plant yards.

Posts & checkpoints, guards (own staff or agency), duty roster with attendance and handover, visitor and vehicle gate
registers, QR patrol rounds and the incident (occurrence) book. Gate registers and incidents carry server numbers."""
import secrets
import uuid

from django.conf import settings
from django.db import models

from core.models import Envelope, LegalEntity, Organisation, Project, Site

POST_KINDS = ['main_gate', 'store_yard', 'batching_plant', 'casting_yard', 'labour_camp', 'office', 'fuel_point', 'checkpoint', 'other']
SHIFTS = ['day', 'night', 'general']
SHIFT_HOURS = {'day': ('08:00', '20:00'), 'night': ('20:00', '08:00'), 'general': ('09:00', '18:00')}
DUTY_STATES = ['planned', 'on_duty', 'relieved', 'absent']
VISIT_PURPOSES = ['meeting', 'inspection', 'client_visit', 'vendor', 'delivery', 'interview', 'govt_official', 'contractor', 'other']
VEHICLE_TYPES = ['truck', 'trailer', 'transit_mixer', 'tipper', 'crane', 'machinery', 'car', 'bike', 'tanker', 'other']
VEHICLE_PURPOSES = ['material_in', 'material_out', 'machinery', 'staff', 'visitor', 'fuel', 'scrap_out', 'other']
INCIDENT_TYPES = ['theft', 'trespass', 'fire', 'accident', 'property_damage', 'fight', 'suspicious', 'unauthorised_material_out', 'other']
SEVERITIES = ['low', 'medium', 'high', 'critical']
HOST_RESPONSES = ['coming', 'send_up', 'wait', 'not_available']
COURIER_ITEMS = ['letter', 'document', 'parcel', 'cheque', 'tender_document', 'govt_letter', 'invoice', 'other']
COURIER_COMPANIES = ['India Post', 'Speed Post', 'Blue Dart', 'DTDC', 'Delhivery', 'Professional Couriers', 'Trackon', 'By hand']
ID_TYPES = ['aadhaar', 'driving_licence', 'pan', 'voter_id', 'company_id', 'other']


def qr_token(): return secrets.token_urlsafe(12)


class SiteRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey(LegalEntity, on_delete=models.PROTECT, related_name='+')
    project = models.ForeignKey(Project, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    site = models.ForeignKey(Site, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class GuardPost(SiteRecord):
    """SEC-01 a place that needs a guard (gate, store yard, camp …) or a patrol checkpoint (QR on the wall)."""
    RESOURCE = 'security_post'
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=20, default='main_gate')
    guards_day = models.PositiveSmallIntegerField(default=1)
    guards_night = models.PositiveSmallIntegerField(default=1)
    instructions = models.TextField(blank=True)
    qr = models.CharField(max_length=32, default=qr_token, unique=True)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['project', 'name'], name='security_post_name_per_project')]


class Guard(SiteRecord):
    """SEC-02 a security guard: own employee or from a security agency (vendor)."""
    RESOURCE = 'security_guard'
    name = models.CharField(max_length=120)
    mobile = models.CharField(max_length=15, blank=True)
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    agency = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    agency_name = models.CharField(max_length=160, blank=True)
    id_type = models.CharField(max_length=20, blank=True)
    id_last4 = models.CharField(max_length=4, blank=True)
    police_verified = models.BooleanField(default=False)
    police_verified_on = models.DateField(null=True, blank=True)
    licence_no = models.CharField(max_length=40, blank=True)  # PSARA guard licence / training certificate
    is_supervisor = models.BooleanField(default=False)
    active = models.BooleanField(default=True)


class GuardDuty(SiteRecord):
    """SEC-03 roster line: guard × post × date × shift; marked on duty / relieved (with handover) / absent."""
    RESOURCE = 'guard_duty'
    date = models.DateField(db_index=True)
    shift = models.CharField(max_length=10, default='day')
    post = models.ForeignKey(GuardPost, on_delete=models.PROTECT, related_name='duties')
    guard = models.ForeignKey(Guard, on_delete=models.PROTECT, related_name='duties')
    status = models.CharField(max_length=12, default='planned')
    check_in_at = models.DateTimeField(null=True, blank=True)
    check_out_at = models.DateTimeField(null=True, blank=True)
    handover_notes = models.TextField(blank=True)
    remarks = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['guard', 'date', 'shift'], name='one_duty_per_guard_shift')]


class VisitorEntry(Envelope):
    """SEC-04 visitor register: in → out. Only the last 4 digits of the ID are kept."""
    DOC_TYPE = 'VIS'
    RESOURCE = 'visitor_entry'
    name = models.CharField(max_length=120)
    mobile = models.CharField(max_length=15, blank=True)
    company = models.CharField(max_length=160, blank=True)
    purpose = models.CharField(max_length=20, default='meeting')
    host = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    host_name = models.CharField(max_length=120, blank=True)
    people = models.PositiveSmallIntegerField(default=1)
    id_type = models.CharField(max_length=20, blank=True)
    id_last4 = models.CharField(max_length=4, blank=True)
    vehicle_no = models.CharField(max_length=20, blank=True)
    badge_no = models.CharField(max_length=20, blank=True)
    post = models.ForeignKey(GuardPost, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    in_at = models.DateTimeField(null=True, blank=True)  # blank while only expected (pre-registered)
    out_at = models.DateTimeField(null=True, blank=True)
    # SEC-09 reception: staff pre-register guests; reception checks them in, prints the pass; the host answers from the bell
    expected_at = models.DateTimeField(null=True, blank=True, db_index=True)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    host_response = models.CharField(max_length=20, blank=True)  # coming · send_up · wait · not_available
    host_note = models.CharField(max_length=200, blank=True)
    safety_briefed = models.BooleanField(default=False)  # PPE / site safety induction given at the gate
    remarks = models.CharField(max_length=300, blank=True)


class VehicleEntry(Envelope):
    """SEC-05 vehicle register: in → out with challan / gate-pass reference, seal and load check."""
    DOC_TYPE = 'VEH'
    RESOURCE = 'vehicle_entry'
    vehicle_no = models.CharField(max_length=20, db_index=True)
    vehicle_type = models.CharField(max_length=20, default='truck')
    purpose = models.CharField(max_length=20, default='material_in')
    driver_name = models.CharField(max_length=120, blank=True)
    driver_mobile = models.CharField(max_length=15, blank=True)
    transporter = models.CharField(max_length=160, blank=True)
    reference_no = models.CharField(max_length=60, blank=True)  # challan / e-way bill / gate pass / PO
    material = models.CharField(max_length=200, blank=True)
    seal_no = models.CharField(max_length=40, blank=True)
    post = models.ForeignKey(GuardPost, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    in_at = models.DateTimeField()
    out_at = models.DateTimeField(null=True, blank=True)
    in_odometer = models.PositiveIntegerField(null=True, blank=True)
    out_checked = models.BooleanField(default=False)  # load checked against the gate pass on the way out
    out_remarks = models.CharField(max_length=300, blank=True)
    remarks = models.CharField(max_length=300, blank=True)


class PatrolScan(SiteRecord):
    """SEC-06 patrol round: a guard scans (or picks) a checkpoint; any issue is noted on the spot."""
    RESOURCE = 'patrol_round'
    post = models.ForeignKey(GuardPost, on_delete=models.PROTECT, related_name='scans')
    guard = models.ForeignKey(Guard, on_delete=models.PROTECT, null=True, blank=True, related_name='scans')
    scanned_at = models.DateTimeField(db_index=True)
    by_qr = models.BooleanField(default=False)
    all_ok = models.BooleanField(default=True)
    note = models.CharField(max_length=300, blank=True)


class Incident(Envelope):
    """SEC-07 incident / occurrence book: open → investigating → closed (closing needs action taken)."""
    DOC_TYPE = 'SIR'
    RESOURCE = 'security_incident'
    kind = models.CharField(max_length=30, default='other')
    severity = models.CharField(max_length=10, default='medium')
    occurred_at = models.DateTimeField()
    location = models.CharField(max_length=200, blank=True)
    post = models.ForeignKey(GuardPost, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    description = models.TextField()
    people_involved = models.CharField(max_length=300, blank=True)
    loss_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    police_informed = models.BooleanField(default=False)
    fir_no = models.CharField(max_length=60, blank=True)
    action_taken = models.TextField(blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')


class CourierEntry(Envelope):
    """SEC-10 courier / dak register at reception. Inward: received → handed over (recipient is told on the bell).
    Outward: dispatched → delivered (proof of delivery)."""
    DOC_TYPE = 'DAK'
    RESOURCE = 'courier_entry'
    direction = models.CharField(max_length=3, default='in')  # in · out
    item = models.CharField(max_length=20, default='document')
    party = models.CharField(max_length=200)  # from (inward) / to (outward)
    party_address = models.CharField(max_length=500, blank=True)
    courier = models.CharField(max_length=80, blank=True)
    docket_no = models.CharField(max_length=60, blank=True, db_index=True)
    pieces = models.PositiveSmallIntegerField(default=1)
    subject = models.CharField(max_length=300, blank=True)
    employee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')  # recipient / sender
    department = models.CharField(max_length=80, blank=True)
    at = models.DateTimeField()  # received / dispatched
    handed_at = models.DateTimeField(null=True, blank=True)  # inward handed over · outward delivered
    handed_to = models.CharField(max_length=120, blank=True)  # who collected / POD signed by
    cost = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    remarks = models.CharField(max_length=300, blank=True)
