"""⭐ FAC-01..06 Facility O&M (client request 2026-12-26): FOB / skywalk / subway / building facilities that Apicon runs.

Lift logbook (operator shift start → close with checklist and trips), lift breakdowns (operator reports → maintenance
attends → fixed, downtime), ticket counter shifts (opening / closing ticket no., cash + UPI, shortage, verified by the
facility manager), ticket checks (checker: checked, without ticket, fine) and the mess / kitchen register (chef)."""
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models

from core.models import LegalEntity, Organisation, Project, Site

KINDS = ['fob', 'skywalk', 'subway', 'building', 'parking', 'camp', 'other']
SHIFTS = ['morning', 'evening', 'night', 'general']
CHECKS = ['doors', 'emergency_bell', 'intercom', 'lights_fan', 'ard_battery', 'cleanliness']
MEALS = ['breakfast', 'lunch', 'snacks', 'dinner']
Z = Decimal('0')


class Rec(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organisation, on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey(LegalEntity, on_delete=models.PROTECT, related_name='+')
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Facility(Rec):
    RESOURCE = 'facility'
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=20, default='fob')
    project = models.ForeignKey(Project, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    site = models.ForeignKey(Site, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    location = models.CharField(max_length=200, blank=True)
    ticket_rate = models.DecimalField(max_digits=8, decimal_places=2, default=Z)
    has_tickets = models.BooleanField(default=True)
    active = models.BooleanField(default=True)


class Lift(Rec):
    RESOURCE = 'facility'
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name='lifts')
    code = models.CharField(max_length=30)
    make = models.CharField(max_length=80, blank=True)
    capacity = models.PositiveSmallIntegerField(default=0)  # persons
    active = models.BooleanField(default=True)


class LiftLog(Rec):
    RESOURCE = 'lift_log'
    lift = models.ForeignKey(Lift, on_delete=models.PROTECT, related_name='logs')
    date = models.DateField()
    shift = models.CharField(max_length=10, default='morning')
    operator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    started_at = models.DateTimeField()
    closed_at = models.DateTimeField(null=True, blank=True)
    checklist = models.JSONField(default=dict)  # check → ok / not_ok
    trips = models.PositiveIntegerField(default=0)
    remarks = models.CharField(max_length=500, blank=True)


class Breakdown(Rec):
    RESOURCE = 'lift_breakdown'
    lift = models.ForeignKey(Lift, on_delete=models.PROTECT, related_name='breakdowns')
    issue = models.CharField(max_length=500)
    people_stuck = models.BooleanField(default=False)
    reported_at = models.DateTimeField()
    status = models.CharField(max_length=12, default='open')  # open → attending → fixed
    attended_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    attended_at = models.DateTimeField(null=True, blank=True)
    fixed_at = models.DateTimeField(null=True, blank=True)
    action_taken = models.CharField(max_length=500, blank=True)


class TicketShift(Rec):
    RESOURCE = 'ticket_shift'
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name='ticket_shifts')
    collector = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    date = models.DateField()
    shift = models.CharField(max_length=10, default='morning')
    rate = models.DecimalField(max_digits=8, decimal_places=2)
    opening_no = models.PositiveIntegerField()  # first ticket number of the shift
    closing_no = models.PositiveIntegerField(null=True, blank=True)  # next unused ticket number at close
    cash = models.DecimalField(max_digits=12, decimal_places=2, default=Z)
    upi = models.DecimalField(max_digits=12, decimal_places=2, default=Z)
    status = models.CharField(max_length=10, default='open')  # open → closed → verified
    closed_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    verified_at = models.DateTimeField(null=True, blank=True)
    remarks = models.CharField(max_length=500, blank=True)

    @property
    def tickets(self): return max((self.closing_no or self.opening_no) - self.opening_no, 0)
    @property
    def expected(self): return self.rate * self.tickets
    @property
    def short(self): return self.expected - self.cash - self.upi


class TicketCheck(Rec):
    RESOURCE = 'ticket_check'
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name='ticket_checks')
    checked_at = models.DateTimeField()
    checked = models.PositiveIntegerField(default=0)
    without_ticket = models.PositiveIntegerField(default=0)
    fine = models.DecimalField(max_digits=10, decimal_places=2, default=Z)
    remarks = models.CharField(max_length=500, blank=True)


class MessEntry(Rec):
    RESOURCE = 'mess_entry'
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    project = models.ForeignKey(Project, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    date = models.DateField()
    meal = models.CharField(max_length=10, default='lunch')
    menu = models.CharField(max_length=300)
    headcount = models.PositiveIntegerField(default=0)
    cost = models.DecimalField(max_digits=10, decimal_places=2, default=Z)
    remarks = models.CharField(max_length=500, blank=True)
