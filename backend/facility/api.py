"""⭐ FAC-01..06 Facility O&M API (company-wide records; out-of-scope records are concealed as 404).

GET  /facility/overview                       today at a glance + what this login may do
POST /facility/facilities, /facility/lifts    setup (facility manager / admin)
GET/POST /facility/lift-logs                  operator starts a shift with the safety checklist
POST /facility/lift-logs/<id>/close           trips + remarks
GET/POST /facility/breakdowns                 report; POST /facility/breakdowns/<id>/attend | /fix
GET/POST /facility/ticket-shifts              opening ticket no.; POST <id>/close (closing no., cash, UPI), <id>/verify
GET/POST /facility/ticket-checks              checker's round
GET/POST /facility/mess                       chef's meal register"""
import datetime as dt
from decimal import Decimal

from django.db.models import Sum
from django.http import Http404
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.scoped import ScopedViewSetMixin
from core.models import Project, Site
from core.services import DomainError, Forbidden, audit, check_version
from .models import CHECKS, KINDS, MEALS, SHIFTS, Breakdown, Facility, Lift, LiftLog, MessEntry, TicketCheck, TicketShift


def who(u): return (u.get_full_name() or u.username) if u else None
def label(v): return (v or '').replace('_', ' ').capitalize()
def opts(xs): return [{'value': x, 'label': label(x)} for x in xs]
def money(v): return f"{(v or Decimal('0')).quantize(Decimal('0.01'))}"


def default_shift(now=None):
    h = (now or timezone.localtime()).hour
    return 'morning' if 6 <= h < 14 else 'evening' if 14 <= h < 22 else 'night'


class FacilityIn(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    kind = serializers.ChoiceField(choices=KINDS, default='fob')
    location = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')
    ticketRate = serializers.DecimalField(max_digits=8, decimal_places=2, default=Decimal('0'), min_value=Decimal('0'))
    hasTickets = serializers.BooleanField(default=True)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    active = serializers.BooleanField(default=True)
    id = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(required=False, min_value=1)


class LiftIn(serializers.Serializer):
    facilityId = serializers.UUIDField()
    code = serializers.CharField(max_length=30)
    make = serializers.CharField(max_length=80, required=False, allow_blank=True, default='')
    capacity = serializers.IntegerField(min_value=0, max_value=100, default=0)


class LogIn(serializers.Serializer):
    liftId = serializers.UUIDField()
    shift = serializers.ChoiceField(choices=SHIFTS, required=False)
    checklist = serializers.DictField(child=serializers.ChoiceField(choices=['ok', 'not_ok']), required=False, default=dict)
    remarks = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')


class CloseLogIn(serializers.Serializer):
    trips = serializers.IntegerField(min_value=0, max_value=100000)
    remarks = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')
    expectedVersion = serializers.IntegerField(min_value=1)


class BreakdownIn(serializers.Serializer):
    liftId = serializers.UUIDField()
    issue = serializers.CharField(max_length=500)
    peopleStuck = serializers.BooleanField(default=False)


class FixIn(serializers.Serializer):
    actionTaken = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')
    expectedVersion = serializers.IntegerField(min_value=1)


class ShiftIn(serializers.Serializer):
    facilityId = serializers.UUIDField()
    shift = serializers.ChoiceField(choices=SHIFTS, required=False)
    openingNo = serializers.IntegerField(min_value=0)


class CloseShiftIn(serializers.Serializer):
    closingNo = serializers.IntegerField(min_value=0)
    cash = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0'), default=Decimal('0'))
    upi = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0'), default=Decimal('0'))
    remarks = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')
    expectedVersion = serializers.IntegerField(min_value=1)


class CheckIn(serializers.Serializer):
    facilityId = serializers.UUIDField()
    checked = serializers.IntegerField(min_value=0, max_value=100000)
    withoutTicket = serializers.IntegerField(min_value=0, max_value=100000, default=0)
    fine = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal('0'), default=Decimal('0'))
    remarks = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')


class MessIn(serializers.Serializer):
    date = serializers.DateField(required=False)
    meal = serializers.ChoiceField(choices=MEALS, default='lunch')
    menu = serializers.CharField(max_length=300)
    headcount = serializers.IntegerField(min_value=0, max_value=10000, default=0)
    cost = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal('0'), default=Decimal('0'))
    facilityId = serializers.UUIDField(required=False, allow_null=True)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    remarks = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')


class FacilityViewSet(ScopedViewSetMixin, viewsets.ViewSet):
    resource = 'facility'

    # ---- access helpers
    def scoped(self, model, act='list'):
        return model.objects.filter(org=self.request.user.org).filter(
            self.authz.scope_q(model.RESOURCE, act, entity_field='entity_id', project_field=None, site_field=None, owner_field='created_by_id'))

    def may(self, resource, act): return any(r == resource and a == act for (_role, r, a) in self.authz.grants)

    def entity_for(self, resource, act):
        for g in self.authz.grantables:
            if self.authz.check(resource, act, entity_id=g.entity_id).allowed: return g.entity_id
        raise Forbidden('Not allowed')

    def get(self, model, pk, act='view'):
        o = self.scoped(model, act).filter(pk=pk).first()
        if not o: raise Http404
        return o

    def need(self, o, act):
        if not self.authz.check(o.RESOURCE, act, entity_id=o.entity_id, owner_id=o.created_by_id).allowed: raise Forbidden('Not allowed')

    def facility(self, pk, resource, act):
        f = Facility.objects.filter(pk=pk, org=self.request.user.org, active=True).first()
        if not f or not self.authz.check(resource, act, entity_id=f.entity_id).allowed:
            raise DomainError('Choose a facility you work on', field_errors={'facilityId': ['Not allowed']})
        return f

    def lift(self, pk, resource, act):
        lf = Lift.objects.filter(pk=pk, org=self.request.user.org, active=True).select_related('facility').first()
        if not lf or not self.authz.check(resource, act, entity_id=lf.entity_id).allowed:
            raise DomainError('Choose the lift', field_errors={'liftId': ['Not allowed']})
        return lf

    def stamp(self, o, entity_id):
        u = self.request.user
        o.org_id, o.entity_id, o.created_by = u.org_id, entity_id, u
        return o

    def data(self, cls):
        s = cls(data=self.request.data); s.is_valid(raise_exception=True); return s.validated_data

    # ---- output
    def fac_out(self, f):
        return {'id': str(f.pk), 'version': f.version, 'name': f.name, 'kind': f.kind, 'kindLabel': label(f.kind), 'location': f.location,
                'ticketRate': money(f.ticket_rate), 'hasTickets': f.has_tickets, 'active': f.active,
                'project': f.project.code if f.project_id else None, 'site': f.site.name if f.site_id else None,
                'lifts': [{'id': str(lf.pk), 'code': lf.code, 'make': lf.make, 'capacity': lf.capacity} for lf in f.lifts.filter(active=True).order_by('code')]}

    def log_out(self, o):
        bad = [k for k, v in (o.checklist or {}).items() if v == 'not_ok']
        return {'id': str(o.pk), 'version': o.version, 'lift': o.lift.code, 'liftId': str(o.lift_id), 'facility': o.lift.facility.name, 'date': o.date,
                'shift': o.shift, 'operator': who(o.operator), 'startedAt': o.started_at, 'closedAt': o.closed_at, 'trips': o.trips,
                'checklist': o.checklist, 'notOk': [label(k) for k in bad], 'remarks': o.remarks, 'open': o.closed_at is None,
                'canClose': o.closed_at is None and (o.operator_id == self.request.user.pk or self.may('facility', 'edit'))}

    def bd_out(self, o):
        end = o.fixed_at or timezone.now()
        return {'id': str(o.pk), 'version': o.version, 'lift': o.lift.code, 'liftId': str(o.lift_id), 'facility': o.lift.facility.name, 'issue': o.issue,
                'peopleStuck': o.people_stuck, 'status': o.status, 'reportedAt': o.reported_at, 'reportedBy': who(o.created_by),
                'attendedBy': who(o.attended_by), 'attendedAt': o.attended_at, 'fixedAt': o.fixed_at, 'actionTaken': o.action_taken,
                'downtimeMin': int((end - o.reported_at).total_seconds() // 60),
                'canAttend': o.status == 'open' and self.authz.check('lift_breakdown', 'attend', entity_id=o.entity_id).allowed,
                'canFix': o.status != 'fixed' and self.authz.check('lift_breakdown', 'fix', entity_id=o.entity_id).allowed}

    def shift_out(self, o):
        return {'id': str(o.pk), 'version': o.version, 'facility': o.facility.name, 'facilityId': str(o.facility_id), 'collector': who(o.collector),
                'date': o.date, 'shift': o.shift, 'rate': money(o.rate), 'openingNo': o.opening_no, 'closingNo': o.closing_no,
                'tickets': o.tickets, 'expected': money(o.expected), 'cash': money(o.cash), 'upi': money(o.upi),
                'short': money(o.short) if o.closing_no is not None else None, 'status': o.status, 'closedAt': o.closed_at,
                'verifiedBy': who(o.verified_by), 'verifiedAt': o.verified_at, 'remarks': o.remarks,
                'canClose': o.status == 'open' and o.collector_id == self.request.user.pk,
                'canVerify': o.status == 'closed' and o.collector_id != self.request.user.pk and self.authz.check('ticket_shift', 'verify', entity_id=o.entity_id).allowed}

    def check_out(self, o):
        return {'id': str(o.pk), 'facility': o.facility.name, 'checkedAt': o.checked_at, 'checked': o.checked, 'withoutTicket': o.without_ticket,
                'fine': money(o.fine), 'remarks': o.remarks, 'by': who(o.created_by)}

    def mess_out(self, o):
        per = (o.cost / o.headcount) if o.headcount else None
        return {'id': str(o.pk), 'version': o.version, 'date': o.date, 'meal': o.meal, 'mealLabel': label(o.meal), 'menu': o.menu,
                'headcount': o.headcount, 'cost': money(o.cost), 'perHead': money(per) if per is not None else None,
                'facility': o.facility.name if o.facility_id else None, 'project': o.project.code if o.project_id else None,
                'remarks': o.remarks, 'by': who(o.created_by)}

    def day(self):
        d = self.request.query_params.get('date')
        try: return dt.date.fromisoformat(d) if d else timezone.localdate()
        except ValueError: raise DomainError('Invalid date', field_errors={'date': ['YYYY-MM-DD']})

    # ---- overview
    @action(detail=False, methods=['get'])
    def overview(self, request):
        today, u = timezone.localdate(), request.user
        can = {k: self.may(r, a) for k, (r, a) in {
            'setup': ('facility', 'create'), 'liftLog': ('lift_log', 'create'), 'liftLogs': ('lift_log', 'list'),
            'report': ('lift_breakdown', 'create'), 'breakdowns': ('lift_breakdown', 'list'), 'fix': ('lift_breakdown', 'fix'),
            'counter': ('ticket_shift', 'create'), 'shifts': ('ticket_shift', 'list'), 'verify': ('ticket_shift', 'verify'),
            'check': ('ticket_check', 'create'), 'checks': ('ticket_check', 'list'), 'mess': ('mess_entry', 'create'), 'messList': ('mess_entry', 'list')}.items()}
        facs = self.scoped(Facility).filter(active=True).select_related('project', 'site').order_by('name') if self.may('facility', 'list') else Facility.objects.none()
        out = {'today': today, 'shift': default_shift(), 'can': can, 'facilities': [self.fac_out(f) for f in facs],
               'kinds': opts(KINDS), 'shifts': opts(SHIFTS), 'checks': opts(CHECKS), 'meals': opts(MEALS)}
        if can['liftLogs']:
            logs = self.scoped(LiftLog).select_related('lift__facility', 'operator')
            mine = logs.filter(operator=u, closed_at__isnull=True).first()
            out['myLog'] = self.log_out(mine) if mine else None
            out['liftsRunning'] = logs.filter(closed_at__isnull=True).count()
            out['tripsToday'] = logs.filter(date=today).aggregate(s=Sum('trips'))['s'] or 0
        if can['breakdowns']:
            out['openBreakdowns'] = [self.bd_out(b) for b in self.scoped(Breakdown).exclude(status='fixed').select_related('lift__facility', 'created_by', 'attended_by').order_by('-people_stuck', 'reported_at')]
        if can['shifts']:
            sh = self.scoped(TicketShift).select_related('facility', 'collector')
            mine = sh.filter(collector=u, status='open').first()
            out['myShift'] = self.shift_out(mine) if mine else None
            closed = [s for s in sh.filter(date=today).exclude(status='open')]
            out['ticketsToday'] = sum(s.tickets for s in closed)
            out['collectedToday'] = money(sum((s.cash + s.upi for s in closed), Decimal('0')))
            out['toVerify'] = sh.filter(status='closed').count()
        if can['checks']:
            ck = self.scoped(TicketCheck).filter(checked_at__date=today)
            out['checksToday'] = ck.aggregate(c=Sum('checked'), w=Sum('without_ticket'), f=Sum('fine'))
            out['checksToday']['f'] = money(out['checksToday']['f'])
        if can['messList']:
            out['mealsToday'] = [self.mess_out(m) for m in self.scoped(MessEntry).filter(date=today).select_related('facility', 'project', 'created_by').order_by('meal')]
        return Response(out)

    # ---- setup
    @action(detail=False, methods=['post'])
    def facilities(self, request):
        v = self.data(FacilityIn)
        p = Project.objects.filter(pk=v.get('projectId'), org=request.user.org).first() if v.get('projectId') else None
        s = Site.objects.filter(pk=v.get('siteId'), project=p).first() if p and v.get('siteId') else None
        if v.get('id'):
            f = self.get(Facility, v['id']); self.need(f, 'edit'); check_version(f, v.get('expectedVersion'))
            f.version += 1
        else:
            f = self.stamp(Facility(), p.entity_id if p else self.entity_for('facility', 'create'))
            if not self.authz.check('facility', 'create', entity_id=f.entity_id).allowed: raise Forbidden('Not allowed')
        f.name, f.kind, f.location, f.ticket_rate, f.has_tickets, f.active, f.project, f.site = (
            v['name'].strip(), v['kind'], v['location'], v['ticketRate'], v['hasTickets'], v['active'], p, s)
        f.save()
        audit('facility.saved', f, actor=request.user, data={'name': f.name})
        return Response(self.fac_out(f), status=201)

    @action(detail=False, methods=['post'])
    def lifts(self, request):
        v = self.data(LiftIn)
        f = self.facility(v['facilityId'], 'facility', 'edit')
        if Lift.objects.filter(facility=f, code__iexact=v['code'].strip(), active=True).exists():
            raise DomainError('This lift is already added', field_errors={'code': ['Duplicate']})
        lf = self.stamp(Lift(facility=f, code=v['code'].strip(), make=v['make'], capacity=v['capacity']), f.entity_id); lf.save()
        return Response(self.fac_out(f), status=201)

    # ---- lift logbook
    @action(detail=False, methods=['get', 'post'], url_path='lift-logs')
    def lift_logs(self, request):
        if request.method == 'GET':
            qs = self.scoped(LiftLog).select_related('lift__facility', 'operator').filter(date=self.day())
            return Response({'items': [self.log_out(o) for o in qs.order_by('-started_at')]})
        v = self.data(LogIn)
        lf = self.lift(v['liftId'], 'lift_log', 'create')
        if LiftLog.objects.filter(operator=request.user, closed_at__isnull=True).exists():
            raise DomainError('Close your running lift shift first')
        if LiftLog.objects.filter(lift=lf, closed_at__isnull=True).exists():
            raise DomainError(f'Lift {lf.code} already has a running shift')
        now = timezone.now()
        o = self.stamp(LiftLog(lift=lf, date=timezone.localdate(), shift=v.get('shift') or default_shift(), operator=request.user, started_at=now,
                               checklist={k: v['checklist'].get(k, 'ok') for k in CHECKS}, remarks=v['remarks']), lf.entity_id)
        o.save()
        bad = [k for k, x in o.checklist.items() if x == 'not_ok']
        if bad:  # a failed safety check is a breakdown for maintenance
            Breakdown.objects.create(org_id=o.org_id, entity_id=o.entity_id, created_by=request.user, lift=lf, reported_at=now,
                                     issue='Shift check failed: ' + ', '.join(label(k) for k in bad))
        return Response(self.log_out(o), status=201)

    @action(detail=False, methods=['post'], url_path=r'lift-logs/(?P<pk>[^/.]+)/close')
    def close_log(self, request, pk=None):
        o = self.get(LiftLog, pk)
        if o.closed_at: raise DomainError('Shift already closed')
        if o.operator_id != request.user.pk and not self.may('facility', 'edit'): raise Forbidden('Only the operator closes the shift')
        v = self.data(CloseLogIn); check_version(o, v['expectedVersion'])
        o.trips, o.closed_at, o.version = v['trips'], timezone.now(), o.version + 1
        if v['remarks']: o.remarks = v['remarks']
        o.save()
        return Response(self.log_out(o))

    # ---- breakdowns
    @action(detail=False, methods=['get', 'post'])
    def breakdowns(self, request):
        if request.method == 'GET':
            qs = self.scoped(Breakdown).select_related('lift__facility', 'created_by', 'attended_by')
            if request.query_params.get('open') == '1': qs = qs.exclude(status='fixed')
            return Response({'items': [self.bd_out(o) for o in qs.order_by('-reported_at')[:200]]})
        v = self.data(BreakdownIn)
        lf = self.lift(v['liftId'], 'lift_breakdown', 'create')
        o = self.stamp(Breakdown(lift=lf, issue=v['issue'].strip(), people_stuck=v['peopleStuck'], reported_at=timezone.now()), lf.entity_id); o.save()
        try:  # best effort: maintenance and facility managers get an alert
            from notify.services import _add
            from iam.models import RoleAssignment, User
            ids = set(RoleAssignment.objects.filter(RoleAssignment.active_q(), entity_id=o.entity_id, role_id__in=['MAINTENANCE_TECH', 'FACILITY_MANAGER']).values_list('user_id', flat=True))
            for user in User.objects.filter(pk__in=ids, is_active=True):
                _add(user, f'lift-bd:{o.pk}:{user.pk}', 'facility', ('People stuck — ' if o.people_stuck else 'Lift breakdown — ') + lf.code, o.issue,
                     '/facility?tab=breakdowns', 'danger' if o.people_stuck else 'warning')
        except Exception:
            pass
        audit('facility.breakdown_reported', o, actor=request.user, data={'lift': lf.code, 'peopleStuck': o.people_stuck})
        return Response(self.bd_out(o), status=201)

    @action(detail=False, methods=['post'], url_path=r'breakdowns/(?P<pk>[^/.]+)/(?P<step>attend|fix)')
    def breakdown_step(self, request, pk=None, step=None):
        o = self.get(Breakdown, pk); self.need(o, step)
        v = self.data(FixIn); check_version(o, v['expectedVersion'])
        now = timezone.now()
        if step == 'attend':
            if o.status != 'open': raise DomainError('Already being attended')
            o.status, o.attended_by, o.attended_at = 'attending', request.user, now
        else:
            if o.status == 'fixed': raise DomainError('Already fixed')
            if not v['actionTaken'].strip(): raise DomainError('Write what was done', field_errors={'actionTaken': ['Required']})
            o.status, o.fixed_at, o.action_taken = 'fixed', now, v['actionTaken'].strip()
            o.attended_by, o.attended_at = o.attended_by or request.user, o.attended_at or now
        o.version += 1; o.save()
        audit(f'facility.breakdown_{step}', o, actor=request.user)
        return Response(self.bd_out(o))

    # ---- ticket counter
    @action(detail=False, methods=['get', 'post'], url_path='ticket-shifts')
    def ticket_shifts(self, request):
        if request.method == 'GET':
            qs = self.scoped(TicketShift).select_related('facility', 'collector', 'verified_by')
            if request.query_params.get('status'): qs = qs.filter(status=request.query_params['status'])
            else: qs = qs.filter(date=self.day())
            return Response({'items': [self.shift_out(o) for o in qs.order_by('-date', '-created_at')[:200]]})
        v = self.data(ShiftIn)
        f = self.facility(v['facilityId'], 'ticket_shift', 'create')
        if TicketShift.objects.filter(collector=request.user, status='open').exists(): raise DomainError('Close your open counter shift first')
        last = TicketShift.objects.filter(facility=f, closing_no__isnull=False).order_by('-closed_at').first()
        if last and v['openingNo'] < last.closing_no:
            raise DomainError(f'Ticket no. {v["openingNo"]} is already used; last shift closed at {last.closing_no}', field_errors={'openingNo': ['Already used']})
        o = self.stamp(TicketShift(facility=f, collector=request.user, date=timezone.localdate(), shift=v.get('shift') or default_shift(),
                                   rate=f.ticket_rate, opening_no=v['openingNo']), f.entity_id); o.save()
        return Response(self.shift_out(o), status=201)

    @action(detail=False, methods=['get'], url_path='ticket-shifts/next-no')
    def next_no(self, request):
        last = self.scoped(TicketShift).filter(facility_id=request.query_params.get('facility'), closing_no__isnull=False).order_by('-closed_at').first()
        return Response({'openingNo': last.closing_no if last else None})

    @action(detail=False, methods=['post'], url_path=r'ticket-shifts/(?P<pk>[^/.]+)/(?P<step>close|verify)')
    def shift_step(self, request, pk=None, step=None):
        o = self.get(TicketShift, pk)
        if step == 'close':
            if o.status != 'open' or o.collector_id != request.user.pk: raise Forbidden('Only the collector closes an open shift')
            v = self.data(CloseShiftIn); check_version(o, v['expectedVersion'])
            if v['closingNo'] < o.opening_no: raise DomainError('Closing no. is before the opening no.', field_errors={'closingNo': ['Too low']})
            o.closing_no, o.cash, o.upi, o.status, o.closed_at = v['closingNo'], v['cash'], v['upi'], 'closed', timezone.now()
            if v['remarks']: o.remarks = v['remarks']
        else:
            self.need(o, 'verify')
            if o.status != 'closed': raise DomainError('Only a closed shift is verified')
            if o.collector_id == request.user.pk: raise Forbidden('The collector cannot verify own cash')
            check_version(o, request.data.get('expectedVersion'))
            o.status, o.verified_by, o.verified_at = 'verified', request.user, timezone.now()
        o.version += 1; o.save()
        audit(f'facility.ticket_shift_{step}', o, actor=request.user, data={'tickets': o.tickets, 'short': str(o.short)})
        return Response(self.shift_out(o))

    # ---- ticket checks
    @action(detail=False, methods=['get', 'post'], url_path='ticket-checks')
    def ticket_checks(self, request):
        if request.method == 'GET':
            qs = self.scoped(TicketCheck).select_related('facility', 'created_by').filter(checked_at__date=self.day())
            return Response({'items': [self.check_out(o) for o in qs.order_by('-checked_at')]})
        v = self.data(CheckIn)
        f = self.facility(v['facilityId'], 'ticket_check', 'create')
        o = self.stamp(TicketCheck(facility=f, checked_at=timezone.now(), checked=v['checked'], without_ticket=v['withoutTicket'], fine=v['fine'], remarks=v['remarks']), f.entity_id)
        o.save()
        return Response(self.check_out(o), status=201)

    # ---- mess / kitchen
    @action(detail=False, methods=['get', 'post'])
    def mess(self, request):
        if request.method == 'GET':
            d = self.day()
            qs = self.scoped(MessEntry).select_related('facility', 'project', 'created_by').filter(date__gte=d - dt.timedelta(days=6), date__lte=d)
            items = [self.mess_out(o) for o in qs.order_by('-date', 'meal')]
            return Response({'items': items, 'week': {'meals': len(items), 'plates': sum(i['headcount'] for i in items),
                                                       'cost': money(sum((Decimal(i['cost']) for i in items), Decimal('0')))}})
        v = self.data(MessIn)
        f = Facility.objects.filter(pk=v.get('facilityId'), org=request.user.org).first() if v.get('facilityId') else None
        p = Project.objects.filter(pk=v.get('projectId'), org=request.user.org).first() if v.get('projectId') else None
        ent = f.entity_id if f else p.entity_id if p else self.entity_for('mess_entry', 'create')
        if not self.authz.check('mess_entry', 'create', entity_id=ent).allowed: raise Forbidden('Not allowed')
        o = self.stamp(MessEntry(date=v.get('date') or timezone.localdate(), meal=v['meal'], menu=v['menu'].strip(), headcount=v['headcount'],
                                 cost=v['cost'], facility=f, project=p, remarks=v['remarks']), ent)
        o.save()
        return Response(self.mess_out(o), status=201)
