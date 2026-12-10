"""MC-01–10 plant & machinery for govt bridge projects.

A machine is either OWNED (linked to exactly one asset identity from the asset register, so accounting keeps one
identity) or RENTED (vendor + agreement window + rate; bookings outside the window need an approved exception).
Specifications are versioned; work logs keep the spec / fuel norm they were recorded under. Scheduling uses a
transaction-safe slot-overlap guard (machine row lock). Open downtime takes the machine out of dispatch; fuel is
issued from accepted stock lots as one inventory debit; repairs and services close only with a permitted verifier.
⭐ Heavy-lift equipment (cranes, launching gantries, piling rigs, hydra) carries load-test / fitness certificates —
expired certificates block confirmation and dispatch.
"""
from decimal import Decimal
from django.conf import settings
from django.db import models
from django.db.models import Q
from core.models import Envelope

# category: (label, heavy-lift: load test required, road vehicle: RTO fitness required, default meter unit)
CATEGORY_INFO = {
    'crane': ('Mobile / crawler crane', True, False, 'hours'),
    'hydra': ('Pick-and-carry crane (Hydra / Escorts)', True, True, 'hours'),
    'launching_gantry': ('Launching gantry / segment launcher', True, False, 'hours'),
    'piling_rig': ('Piling rig (hydraulic / rotary)', True, False, 'hours'),
    'tower_crane': ('Tower crane', True, False, 'hours'),
    'excavator': ('Excavator / backhoe loader', False, False, 'hours'),
    'batching_plant': ('Concrete batching plant', False, False, 'hours'),
    'concrete_pump': ('Concrete pump / boom placer', False, False, 'hours'),
    'transit_mixer': ('Transit mixer', False, True, 'km'),
    'tipper': ('Tipper / dumper', False, True, 'km'),
    'trailer': ('Trailer / prime mover', False, True, 'km'),
    'roller': ('Roller / compactor', False, False, 'hours'),
    'dg_set': ('DG set', False, False, 'hours'),
    'compressor': ('Air compressor', False, False, 'hours'),
    'other': ('Other', False, False, 'hours'),
}
OWNERSHIP = ['owned', 'rented']
RATE_BASIS = ['hour', 'day', 'month', 'trip']
METER_UNITS = ['hours', 'km']
FUEL_TYPES = ['diesel', 'petrol', 'electric', 'none']
AVAILABILITY = ['inactive', 'available', 'dispatched', 'breakdown', 'maintenance', 'retired']
SEVERITY = ['minor', 'major', 'breakdown']
CAUSES = ['mechanical', 'hydraulic', 'electrical', 'tyre_track', 'structural', 'accident', 'operator', 'other']
RESET_KINDS = ['meter_replaced', 'rollover', 'correction']
READINESS = ['fit', 'fit_restricted', 'not_fit']
JOB_TYPES = ['operation', 'hire_out', 'shifting', 'standby']
OPEN_BOOKING = ('in_review', 'confirmed', 'dispatched')
OPEN_DOWN = ('open', 'in_review')
REPAIR_DONE = ('closed', 'cancelled', 'rejected')
DEFAULT_CHECKLIST = ['Engine oil & filter', 'Fuel filter / water separator', 'Air filter', 'Hydraulic oil level & leaks', 'Coolant level',
                     'Greasing of pins & bushes', 'Belts & hoses', 'Battery & wiring', 'Tyres / tracks', 'Brakes & steering',
                     'Lights, horn & reverse alarm', 'Fire extinguisher & first-aid kit']
HEAVY_LIFT_CHECKLIST = ['Safe load indicator (SLI / ARD)', 'Hoist / boom limit switches', 'Wire rope & sheaves', 'Hook & safety latch',
                        'Outriggers / stabilisers', 'Load chart displayed']


class Machine(Envelope):
    """MC-01 / MC-03 machine master. project / site = current home deployment."""
    DOC_TYPE = 'MCH'
    RESOURCE = 'machine'
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=160)
    category = models.CharField(max_length=30)
    ownership = models.CharField(max_length=10, default='owned')
    asset = models.ForeignKey('assets.Asset', on_delete=models.PROTECT, null=True, blank=True, related_name='machines')
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    agreement_ref = models.CharField(max_length=80, blank=True)
    rental_from = models.DateField(null=True, blank=True)
    rental_to = models.DateField(null=True, blank=True)
    rental_rate = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    rate_basis = models.CharField(max_length=10, default='hour')
    cost_rate = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))  # internal ₹ per rate basis (owned)
    make = models.CharField(max_length=80, blank=True)
    model_no = models.CharField(max_length=80, blank=True)
    serial_no = models.CharField(max_length=80, blank=True)
    registration_no = models.CharField(max_length=20, blank=True)  # RTO number for road vehicles
    year = models.PositiveIntegerField(null=True, blank=True)
    custodian = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    meter_unit = models.CharField(max_length=10, default='hours')
    current_meter = models.DecimalField(max_digits=12, decimal_places=1, default=Decimal('0'))
    meter_on = models.DateField(null=True, blank=True)
    availability = models.CharField(max_length=20, default='inactive', db_index=True)
    load_test_required = models.BooleanField(default=False)
    load_test_cert = models.CharField(max_length=60, blank=True)
    load_test_valid_to = models.DateField(null=True, blank=True)
    fitness_required = models.BooleanField(default=False)
    fitness_valid_to = models.DateField(null=True, blank=True)
    insurance_policy = models.CharField(max_length=60, blank=True)
    insurance_valid_to = models.DateField(null=True, blank=True)
    service_interval_hours = models.PositiveIntegerField(null=True, blank=True)  # in meter units
    service_interval_days = models.PositiveIntegerField(null=True, blank=True)
    last_service_meter = models.DecimalField(max_digits=12, decimal_places=1, null=True, blank=True)
    last_service_on = models.DateField(null=True, blank=True)
    active_spec = models.ForeignKey('plant.MachineSpec', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    approved_at = models.DateTimeField(null=True, blank=True)
    retired_at = models.DateTimeField(null=True, blank=True)
    retire_reason = models.CharField(max_length=500, blank=True)
    notes = models.CharField(max_length=1000, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['code']
        constraints = [
            models.UniqueConstraint(fields=['entity', 'code'], condition=~Q(status__in=['cancelled', 'rejected']), name='unique_machine_code'),
            models.UniqueConstraint(fields=['asset'], condition=Q(asset__isnull=False) & ~Q(status__in=['cancelled', 'rejected', 'retired']),
                                    name='one_machine_per_asset')]


class MachineRental(models.Model):
    """MC-03 rental agreement history (initial + renewals); never edited."""
    machine = models.ForeignKey(Machine, on_delete=models.CASCADE, related_name='rentals')
    kind = models.CharField(max_length=10, default='initial')  # initial / renewal
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    agreement_ref = models.CharField(max_length=80)
    valid_from = models.DateField()
    valid_to = models.DateField()
    rate = models.DecimalField(max_digits=12, decimal_places=2)
    rate_basis = models.CharField(max_length=10)
    note = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-valid_to', '-created_at']


class MachineSpec(Envelope):
    """MC-02 versioned specification. Approved → active; the previous active revision is superseded (never rewritten)."""
    DOC_TYPE = 'MSP'
    RESOURCE = 'machine_spec'
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name='specs')
    revision = models.PositiveIntegerField(default=1)
    make = models.CharField(max_length=80, blank=True)
    model_no = models.CharField(max_length=80, blank=True)
    capacity = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    capacity_unit = models.CharField(max_length=20, blank=True)  # t (SWL), m³, m³/h, kVA, cfm, m
    fuel_type = models.CharField(max_length=10, default='diesel')
    tank_litres = models.DecimalField(max_digits=8, decimal_places=1, null=True, blank=True)
    meter_unit = models.CharField(max_length=10, default='hours')
    fuel_norm = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)  # litres per meter unit (L/h or L/km)
    tolerance_pct = models.DecimalField(max_digits=5, decimal_places=1, default=Decimal('20'))
    conversion_factor = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)  # new unit per old unit
    attachments = models.CharField(max_length=500, blank=True)
    inspection_params = models.TextField(blank=True)  # one checklist item per line (service / pre-start)
    effective_from = models.DateField()
    change_note = models.CharField(max_length=500, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['machine', '-revision']
        constraints = [models.UniqueConstraint(fields=['machine'], condition=Q(status='active'), name='one_active_spec_per_machine')]


class MachineBooking(Envelope):
    """MC-04 slot reservation → confirm (exception approval outside the rental window) → dispatch → close."""
    DOC_TYPE = 'MBK'
    RESOURCE = 'machine_booking'
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name='bookings')
    activity = models.CharField(max_length=300)
    wbs = models.ForeignKey('projects.WbsNode', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    operator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    operator_name = models.CharField(max_length=160, blank=True)
    work_order = models.ForeignKey('plant.MachineWorkOrder', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    outside_rental = models.BooleanField(default=False)
    exception_reason = models.CharField(max_length=500, blank=True)
    spec = models.ForeignKey(MachineSpec, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    approved_at = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    dispatched_at = models.DateTimeField(null=True, blank=True)
    dispatched_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    start_meter = models.DecimalField(max_digits=12, decimal_places=1, null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    end_meter = models.DecimalField(max_digits=12, decimal_places=1, null=True, blank=True)
    release_reason = models.CharField(max_length=500, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-start_at']
        constraints = [models.CheckConstraint(condition=Q(end_at__gt=models.F('start_at')), name='booking_end_after_start')]


class MeterReset(Envelope):
    """MC-05 / MC-09 reviewed meter reset or correction. Approval moves the reading and recomputes service due openly."""
    DOC_TYPE = 'MMR'
    RESOURCE = 'machine_meter'
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name='resets')
    kind = models.CharField(max_length=20)
    reading_date = models.DateField()
    old_reading = models.DecimalField(max_digits=12, decimal_places=1)
    new_reading = models.DecimalField(max_digits=12, decimal_places=1)
    reason = models.CharField(max_length=500)
    due_before = models.DecimalField(max_digits=12, decimal_places=1, null=True, blank=True)
    due_after = models.DecimalField(max_digits=12, decimal_places=1, null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-reading_date', '-created_at']


class MachineLog(Envelope):
    """MC-05 daily log: meter start / end, hours, fuel consumed; efficiency vs the spec norm in force."""
    DOC_TYPE = 'MLG'
    RESOURCE = 'machine_log'
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name='logs')
    booking = models.ForeignKey(MachineBooking, on_delete=models.SET_NULL, null=True, blank=True, related_name='logs')
    log_date = models.DateField()
    activity = models.CharField(max_length=300, blank=True)
    operator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    operator_name = models.CharField(max_length=160, blank=True)
    start_meter = models.DecimalField(max_digits=12, decimal_places=1)
    end_meter = models.DecimalField(max_digits=12, decimal_places=1)
    hours = models.DecimalField(max_digits=6, decimal_places=1, default=Decimal('0'))  # operating hours
    idle_hours = models.DecimalField(max_digits=6, decimal_places=1, default=Decimal('0'))
    fuel_litres = models.DecimalField(max_digits=9, decimal_places=1, default=Decimal('0'))
    reset = models.OneToOneField(MeterReset, on_delete=models.PROTECT, null=True, blank=True, related_name='log')
    spec = models.ForeignKey(MachineSpec, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    meter_unit = models.CharField(max_length=10, default='hours')  # snapshot
    norm = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)  # snapshot of spec fuel norm
    tolerance_pct = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    efficiency = models.DecimalField(max_digits=9, decimal_places=3, null=True, blank=True)  # litres per meter unit
    flags = models.JSONField(default=list, blank=True)
    remarks = models.CharField(max_length=1000, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-log_date', '-created_at']


class MachineDowntime(Envelope):
    """MC-06 breakdown / interruption. open → (return to service requested) in_review → closed by maintenance checker."""
    DOC_TYPE = 'MDT'
    RESOURCE = 'machine_downtime'
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name='downtimes')
    booking = models.ForeignKey(MachineBooking, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    start_at = models.DateTimeField()
    end_at = models.DateTimeField(null=True, blank=True)
    fault = models.CharField(max_length=500)
    severity = models.CharField(max_length=10, default='breakdown')
    cause = models.CharField(max_length=20, default='mechanical')
    action_taken = models.CharField(max_length=1000, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-start_at']
        constraints = [models.UniqueConstraint(fields=['machine'], condition=Q(status__in=list(OPEN_DOWN)), name='one_open_downtime_per_machine')]


class FuelIssue(Envelope):
    """MC-07 fuel issue from an accepted stock lot; approval posts ONE inventory debit (source key fuel:<id>)."""
    DOC_TYPE = 'MFI'
    RESOURCE = 'machine_fuel'
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name='fuel_issues')
    lot = models.ForeignKey('procurement.StockLot', on_delete=models.PROTECT, related_name='+')
    qty = models.DecimalField(max_digits=12, decimal_places=3)  # base UOM (litres)
    issue_date = models.DateField()
    meter_reading = models.DecimalField(max_digits=12, decimal_places=1, null=True, blank=True)
    receiver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    receiver_name = models.CharField(max_length=160, blank=True)
    note = models.CharField(max_length=500, blank=True)
    unit_cost = models.DecimalField(max_digits=18, decimal_places=6, default=Decimal('0'))
    amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))
    approved_at = models.DateTimeField(null=True, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-issue_date', '-created_at']
        constraints = [models.CheckConstraint(condition=Q(qty__gt=0), name='fuel_qty_positive')]


class RepairJob(Envelope):
    """MC-08 repair: estimate (PM approval) → parts issued from stock / work → completed with readiness → verified & closed."""
    DOC_TYPE = 'MRJ'
    RESOURCE = 'machine_repair'
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name='repairs')
    downtime = models.ForeignKey(MachineDowntime, on_delete=models.SET_NULL, null=True, blank=True, related_name='repairs')
    fault = models.CharField(max_length=500)
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    holds_machine = models.BooleanField(default=True)
    estimate_parts = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    estimate_labour = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    labour_cost = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    outside_parts_cost = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))  # vendor-supplied parts on invoice
    vendor_invoice = models.CharField(max_length=60, blank=True)
    work_done = models.CharField(max_length=2000, blank=True)
    readiness = models.CharField(max_length=20, blank=True)
    readiness_note = models.CharField(max_length=500, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    completed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    verify_note = models.CharField(max_length=500, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-created_at']


class RepairPart(models.Model):
    """Spare issued from stock to a repair job — one inventory debit per line (source key repair:<job>:<line>)."""
    job = models.ForeignKey(RepairJob, on_delete=models.CASCADE, related_name='parts')
    lot = models.ForeignKey('procurement.StockLot', on_delete=models.PROTECT, related_name='+')
    qty = models.DecimalField(max_digits=12, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=18, decimal_places=6, default=Decimal('0'))
    amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    issued_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['issued_at']


class ServiceRecord(Envelope):
    """MC-09 periodic service against meter / calendar threshold with checklist; verification resets next due."""
    DOC_TYPE = 'MSV'
    RESOURCE = 'machine_service'
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name='services')
    service_type = models.CharField(max_length=60)
    due_basis = models.CharField(max_length=20, blank=True)  # meter / calendar / both — snapshot when booked
    due_meter = models.DecimalField(max_digits=12, decimal_places=1, null=True, blank=True)
    due_on = models.DateField(null=True, blank=True)
    planned_on = models.DateField(null=True, blank=True)
    done_on = models.DateField(null=True, blank=True)
    meter_at_service = models.DecimalField(max_digits=12, decimal_places=1, null=True, blank=True)
    checklist = models.JSONField(default=list, blank=True)  # [{item, result: ok / attention / na, remark}]
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    cost = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    remarks = models.CharField(max_length=1000, blank=True)
    next_meter = models.DecimalField(max_digits=12, decimal_places=1, null=True, blank=True)  # computed on verification
    next_on = models.DateField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-created_at']


class MachineWorkOrder(Envelope):
    """MC-10 machine job: approve (books the slot) → dispatch → actual hours / charges → close = ONE cost event."""
    DOC_TYPE = 'MWO'
    RESOURCE = 'machine_work_order'
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name='work_orders')
    job_type = models.CharField(max_length=20, default='operation')
    activity = models.CharField(max_length=300)
    wbs = models.ForeignKey('projects.WbsNode', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    operator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    operator_name = models.CharField(max_length=160, blank=True)
    planned_start = models.DateTimeField()
    planned_end = models.DateTimeField()
    rate_basis = models.CharField(max_length=10, default='hour')
    rate = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    est_qty = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0'))
    exception_reason = models.CharField(max_length=500, blank=True)
    booking = models.ForeignKey(MachineBooking, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    actual_qty = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    other_charges = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    charges_note = models.CharField(max_length=500, blank=True)
    cost = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))
    approved_at = models.DateTimeField(null=True, blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    cost_event_key = models.CharField(max_length=80, blank=True)

    class Meta(Envelope.Meta):
        ordering = ['-planned_start']
        constraints = [models.CheckConstraint(condition=Q(planned_end__gt=models.F('planned_start')), name='mwo_end_after_start'),
                       models.UniqueConstraint(fields=['cost_event_key'], condition=~Q(cost_event_key=''), name='one_cost_event_per_mwo')]
