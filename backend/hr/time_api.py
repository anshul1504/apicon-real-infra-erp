"""HR-10 / 11 / 13 scoped API: punches, team day view, monthly register + freeze, regularisation, leave, balances, OT / comp-off."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.scoped import ScopedViewSetMixin
from core.models import LegalEntity, Site
from core.services import DomainError, Forbidden, business_date, check_version
from iam.models import RoleGrant
from sales.api import csv_response
from . import access as acc
from . import time_services as ts
from .api import Base, emp_ref, plain_fn, proj_ref, site_ref, user_ref
from .models import Employee
from .time_models import (AttendanceDay, AttendancePeriod, Holiday, LeaveLedger, LeaveRequest, LeaveType, OvertimeClaim, Punch, Regularization, Shift,
                          TimePolicy, COMPENSATION, HOLIDAY_KINDS, INSUFFICIENT, ACCRUALS, REG_KINDS, SESSIONS)

EXC = {'late': 'Late', 'early_out': 'Early out', 'outside_geofence': 'Outside site boundary', 'location_denied': 'Location denied',
       'supervisor_marked': 'Marked by supervisor', 'missing_out': 'Missing out-punch', 'short_hours': 'Short hours'}


def hm(t): return t.strftime('%H:%M') if t else None
def month_of(q):
    try: return datetime.strptime(q, '%Y-%m').date() if q else business_date().replace(day=1)
    except ValueError: raise DomainError('Month must be YYYY-MM', field_errors={'month': ['Invalid']})
def day_of(q):
    try: return date.fromisoformat(q) if q else business_date()
    except ValueError: raise DomainError('Date must be YYYY-MM-DD', field_errors={'date': ['Invalid']})


def punch_out(p):
    return {'id': str(p.id), 'source': p.source, 'inAt': p.in_at, 'outAt': p.out_at if p.out_location != 'missing' else None, 'missingOut': p.out_location == 'missing',
            'inLocation': p.in_location, 'outLocation': p.out_location, 'inDistanceM': p.in_distance_m, 'outDistanceM': p.out_distance_m,
            'inLat': p.in_lat, 'inLng': p.in_lng, 'outLat': p.out_lat, 'outLng': p.out_lng,
            'site': site_ref(p.site), 'markedBy': user_ref(p.marked_by), 'reason': p.reason}


def day_out(d, punches=False):
    o = {'id': str(d.id), 'date': d.date, 'status': d.status, 'code': ts.day_code(d), 'employee': emp_ref(d.employee), 'project': proj_ref(d.project),
         'site': site_ref(d.site), 'shift': {'code': d.shift.code, 'name': d.shift.name, 'start': hm(d.shift.start_time), 'end': hm(d.shift.end_time)} if d.shift_id else None,
         'firstIn': d.first_in, 'lastOut': d.last_out, 'workedMinutes': d.worked_minutes, 'lateMinutes': d.late_minutes, 'earlyMinutes': d.early_minutes,
         'extraMinutes': d.extra_minutes, 'presentUnits': str(d.present_units), 'leaveUnits': str(d.leave_units), 'leaveCode': d.leave_code,
         'holiday': d.holiday, 'exceptions': [{'code': e, 'label': EXC.get(e, e)} for e in d.exceptions], 'frozen': bool(d.period_id), 'version': d.version}
    if punches: o['punches'] = [punch_out(p) for p in d.punches.select_related('site', 'marked_by')]
    return o


def shift_out(s):
    return {'id': str(s.id), 'entityId': str(s.entity_id), 'code': s.code, 'name': s.name, 'start': hm(s.start_time), 'end': hm(s.end_time),
            'graceMinutes': s.grace_minutes, 'halfDayMinutes': s.half_day_minutes, 'fullDayMinutes': s.full_day_minutes, 'otAfterMinutes': s.ot_after_minutes,
            'weeklyOff': s.weekly_off, 'isDefault': s.is_default, 'isActive': s.is_active, 'overnight': s.overnight, 'version': s.version}


def lt_out(t):
    return {'id': str(t.id), 'entityId': str(t.entity_id), 'code': t.code, 'name': t.name, 'paid': t.paid, 'tracksBalance': t.tracks_balance,
            'annualQuota': str(t.annual_quota), 'accrual': t.accrual, 'carryForwardMax': str(t.carry_forward_max), 'halfDayAllowed': t.half_day_allowed,
            'hourly': t.hourly, 'maxHoursPerMonth': str(t.max_hours_per_month), 'countHolidays': t.count_holidays,
            'evidenceAfterDays': str(t.evidence_after_days) if t.evidence_after_days is not None else None,
            'maxConsecutiveDays': str(t.max_consecutive_days) if t.max_consecutive_days is not None else None, 'insufficient': t.insufficient,
            'gender': t.gender, 'minServiceDays': t.min_service_days, 'isCompOff': t.is_comp_off, 'isActive': t.is_active, 'version': t.version}


def policy_out(p):
    return {'geofenceMode': p.geofence_mode, 'webPunchAllowed': p.web_punch_allowed, 'staleOpenHours': p.stale_open_hours,
            'otDailyCapMinutes': p.ot_daily_cap_minutes, 'otMonthlyCapMinutes': p.ot_monthly_cap_minutes, 'otRateMultiplier': str(p.ot_rate_multiplier),
            'compOffExpiryDays': p.comp_off_expiry_days, 'compOffHalfDayMinutes': p.comp_off_half_day_minutes,
            'compOffFullDayMinutes': p.comp_off_full_day_minutes, 'allowPayAndCredit': p.allow_pay_and_credit, 'version': p.version}


def self_granted(authz, resource, action):
    return any(getattr(authz.grants.get((g.role, resource, action)), 'scope', None) == RoleGrant.Scope.SELF for g in authz.grantables)


class Guarded:
    """Swap in the guarded transition list (no self-approval; HO requests to reporting manager / HR)."""
    def tx(self, o): return ts.guarded_transitions(o, self.authz, self.request.user)

    def common(self, o):
        d = super().common(o)
        d['permittedTransitions'] = self.tx(o)
        return d

    def target(self, pk, act='view'):
        """Employee for a new request: yourself by default, or someone in your scope."""
        if pk: return self.employee(pk, act)
        me = ts.my_employee(self.request.user)
        if not me: raise DomainError('Your login is not linked to an active employee record', code='NO_EMPLOYEE', status=409)
        return me


# ---- HR-10 punches, team, register -----------------------------------------------------------------------------------------
class PunchIn(serializers.Serializer):
    kind = serializers.ChoiceField(choices=['in', 'out'])
    qr = serializers.CharField(max_length=40, required=False, allow_blank=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    lat = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True, min_value=Decimal('-90'), max_value=Decimal('90'))
    lng = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True, min_value=Decimal('-180'), max_value=Decimal('180'))
    clientRef = serializers.CharField(max_length=80, required=False, allow_blank=True)


class MarkIn(serializers.Serializer):
    employeeId = serializers.UUIDField()
    date = serializers.DateField()
    inTime = serializers.TimeField()
    outTime = serializers.TimeField(required=False, allow_null=True)
    outNextDay = serializers.BooleanField(required=False, default=False)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    reason = serializers.CharField(max_length=500)


class AttendanceViewSet(ScopedViewSetMixin, viewsets.ViewSet):
    resource = 'attendance'

    def scope_filter(self, qs, action='view'): return qs.filter(acc.visible_q(self.authz, 'attendance', action)).distinct()

    def staff(self, act='list'):
        """Employees whose attendance the caller may see (current assignment scope, plus self)."""
        q = self.authz.scope_q('attendance', act)
        if self_granted(self.authz, 'attendance', act): q |= Q(user=self.request.user)
        p = self.request.query_params
        qs = Employee.objects.filter(org=self.request.user.org, status__in=['active', 'notice', 'separated']).filter(q).distinct()
        if p.get('entity'): qs = qs.filter(entity_id=p['entity'])
        if p.get('project'): qs = qs.filter(project_id=p['project'])
        if p.get('site'): qs = qs.filter(site_id=p['site'])
        if p.get('department'): qs = qs.filter(department=p['department'])
        if p.get('search'):
            t = p['search'].strip()
            qs = qs.filter(Q(code__icontains=t) | Q(first_name__icontains=t) | Q(last_name__icontains=t))
        return qs.select_related('project', 'site', 'entity').order_by('code')

    def retrieve(self, request, pk=None):
        try: d = self.scope_filter(AttendanceDay.objects.filter(org=request.user.org, pk=pk)).select_related('employee', 'project', 'site', 'shift').first()
        except (ValueError, TypeError): raise Http404
        if not d: raise Http404
        if not d.period_id: d = ts.recompute(d)
        o = day_out(d, True)
        o['regularizations'] = [{'id': str(r.pk), 'documentNo': r.document_no, 'kind': r.kind, 'status': r.status} for r in d.employee.regularizations.filter(date=d.date)]
        o['overtime'] = [{'id': str(c.pk), 'documentNo': c.document_no, 'status': c.status, 'payMinutes': c.pay_minutes, 'creditUnits': str(c.credit_units)}
                         for c in d.overtime_claims.all()]
        o['canMark'] = not d.punches.exists() and d.employee.user_id != request.user.pk and acc.can(self.authz, 'attendance', 'mark', d.employee)
        return Response(o)

    @action(detail=False, methods=['get'])
    def me(self, request):
        ts.close_stale()
        emp = ts.my_employee(request.user)
        if not emp: return Response({'employee': None})
        ts.ensure_defaults(emp.entity)
        today = business_date()
        start, end = ts.month_bounds(month_of(request.query_params.get('month')))
        days = [day_out(ts.recompute(ts.day_row(emp, d))) for d in ts.dates(max(start, emp.date_of_joining), min(end, today))]
        open_p = Punch.objects.filter(employee=emp, out_at__isnull=True).select_related('site').first()
        a = ts.assignment_on(emp, today)
        site = (a.site if a and a.site_id else None) or emp.site
        sh = ts.shift_for(emp, today)
        pol = ts.policy(emp.entity_id)
        tday = AttendanceDay.objects.filter(employee=emp, date=today).first()
        return Response({'employee': emp_ref(emp), 'today': today, 'shift': shift_out(sh) if sh else None, 'policy': {'webPunchAllowed': pol.web_punch_allowed,
                         'geofenceMode': pol.geofence_mode}, 'site': {**site_ref(site), 'project': site.project.code, 'latitude': str(site.latitude) if site.latitude else None,
                                                                    'longitude': str(site.longitude) if site.longitude else None, 'geofenceM': site.geofence_m} if site else None,
                         'openPunch': punch_out(open_p) if open_p else None, 'todayDay': day_out(tday, True) if tday else None, 'days': days,
                         'month': f'{start:%Y-%m}'})

    @action(detail=False, methods=['post'])
    def punch(self, request):
        ser = PunchIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        emp = ts.my_employee(request.user)
        if not emp: raise DomainError('Your login is not linked to an active employee record', code='NO_EMPLOYEE', status=409)
        if not self_granted(self.authz, 'attendance', 'punch') and not self.authz.check('attendance', 'punch', entity_id=emp.entity_id).allowed:
            raise Forbidden('Self-service attendance is not enabled for your login')
        site = None
        if d.get('siteId'):
            site = Site.objects.filter(pk=d['siteId'], project__org=request.user.org).select_related('project').first()
            if not site: raise DomainError('Unknown site', field_errors={'siteId': ['Invalid']})
        p, repeated = ts.punch(request.user, emp, d['kind'], site=site, qr=d.get('qr') or None, lat=d.get('lat'), lng=d.get('lng'), client_ref=d.get('clientRef', ''))
        p = Punch.objects.select_related('site', 'day', 'marked_by').get(pk=p.pk)
        return Response({'punch': punch_out(p), 'day': day_out(p.day, True), 'repeated': repeated}, status=200 if repeated else 201)

    @action(detail=False, methods=['get'])
    def team(self, request):
        """Supervisor day view: everyone in scope with today's (or the chosen day's) status and exceptions."""
        ts.close_stale()
        d = day_of(request.query_params.get('date'))
        out = []
        for emp in self.staff()[:1500]:
            if not ts.employed(emp, d): continue
            row = AttendanceDay.objects.filter(employee=emp, date=d).select_related('project', 'site', 'shift', 'employee').first()
            if row and not row.period_id: row = ts.recompute(row)
            if not row:
                off = ts.is_off(emp, d)
                out.append({'id': None, 'date': d, 'employee': emp_ref(emp), 'project': proj_ref(emp.project), 'site': site_ref(emp.site),
                            'status': ('holiday' if off != 'Weekly off' else 'weekly_off') if off else ('absent' if d < business_date() else 'not_marked'),
                            'code': '', 'holiday': off, 'exceptions': [], 'firstIn': None, 'lastOut': None, 'workedMinutes': 0,
                            'canMark': emp.user_id != request.user.pk and acc.can(self.authz, 'attendance', 'mark', emp)})
            else:
                out.append({**day_out(row), 'canMark': not row.punches.exists() and emp.user_id != request.user.pk and acc.can(self.authz, 'attendance', 'mark', emp)})
        return Response({'date': d, 'items': out})

    @action(detail=False, methods=['post'])
    def mark(self, request):
        ser = MarkIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        emp = Employee.objects.filter(pk=d['employeeId'], org=request.user.org).first()
        if not emp or not acc.can(self.authz, 'attendance', 'view', emp): raise DomainError('Unknown employee', field_errors={'employeeId': ['Invalid']})
        site = Site.objects.filter(pk=d['siteId'], project__org=request.user.org).first() if d.get('siteId') else None
        with transaction.atomic():
            day = ts.mark(request.user, self.authz, emp, d['date'], d['inTime'], d.get('outTime'), d.get('outNextDay'), d['reason'], site)
        return Response(day_out(AttendanceDay.objects.get(pk=day.pk), True), status=201)

    def _register(self, request):
        start, end = ts.month_bounds(month_of(request.query_params.get('month')))
        today = business_date()
        rows = []
        for emp in self.staff()[:1000]:
            if emp.date_of_joining > end or (emp.exit_date and emp.exit_date < start): continue
            have = {d.date: d for d in AttendanceDay.objects.filter(employee=emp, date__range=(start, end))}
            codes, tot = [], {'P': Decimal(0), 'A': Decimal(0), 'L': Decimal(0), 'LOP': Decimal(0), 'H': 0, 'WO': 0, 'OT': 0, 'EX': 0}
            for d in ts.dates(start, end):
                if not ts.employed(emp, d) or d > today:
                    codes.append({'date': d, 'code': '' if d <= today else ('H' if ts.is_off(emp, d) and ts.is_off(emp, d) != 'Weekly off' else 'WO' if ts.is_off(emp, d) else ''), 'id': None})
                    continue
                row = have.get(d) or ts.day_row(emp, d)
                if not row.period_id and (d not in have or row.status == 'pending'): row = ts.recompute(row)
                c = ts.day_code(row)
                codes.append({'date': d, 'code': c, 'id': str(row.id), 'exceptions': len(row.exceptions)})
                tot['P'] += row.present_units
                if row.status in ('holiday', 'weekly_off'): tot['H' if row.status == 'holiday' else 'WO'] += 1
                elif row.status not in ('pending', 'not_employed'): tot['A'] += max(Decimal(1) - row.present_units - row.leave_units, Decimal(0))
                if row.leave_units: tot['L' if row.leave_paid else 'LOP'] += row.leave_units
                tot['OT'] += row.extra_minutes
                tot['EX'] += 1 if row.exceptions else 0
            rows.append({'employee': emp_ref(emp), 'project': emp.project.code if emp.project_id else 'HO', 'codes': codes,
                         'totals': {k: str(v) if isinstance(v, Decimal) else v for k, v in tot.items()}})
        period = AttendancePeriod.objects.filter(entity_id=request.query_params.get('entity') or None, period_start=start).exclude(
            status__in=['cancelled', 'rejected']).first() if request.query_params.get('entity') else None
        return start, end, rows, period

    @action(detail=False, methods=['get'])
    def register(self, request):
        start, end, rows, period = self._register(request)
        return Response({'month': f'{start:%Y-%m}', 'dates': list(ts.dates(start, end)), 'rows': rows,
                         'period': {'id': str(period.pk), 'documentNo': period.document_no, 'status': period.status} if period else None})

    @action(detail=False, methods=['get'])
    def export(self, request):
        start, end, rows, _ = self._register(request)
        head = ['Employee ID', 'Name', 'Project'] + [f'{d:%d}' for d in ts.dates(start, end)] + ['Present', 'Absent', 'Paid leave', 'LOP', 'Holidays', 'Weekly offs',
                                                                                             'Extra hours']
        body = [[r['employee']['code'], r['employee']['name'], r['project']] + [c['code'] for c in r['codes']] +
                [r['totals'][k] for k in ('P', 'A', 'L', 'LOP', 'H', 'WO')] + [round(r['totals']['OT'] / 60, 2)] for r in rows]
        return csv_response(f'attendance-{start:%Y-%m}', head, body)


# ---- HR-10 regularisation --------------------------------------------------------------------------------------------------
class RegIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    employeeId = serializers.UUIDField(required=False, allow_null=True)
    date = serializers.DateField(required=False)
    kind = serializers.ChoiceField(choices=REG_KINDS, required=False)
    inTime = serializers.TimeField(source='in_time', required=False, allow_null=True)
    outTime = serializers.TimeField(source='out_time', required=False, allow_null=True)
    outNextDay = serializers.BooleanField(source='out_next_day', required=False)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class RegularizationViewSet(Guarded, Base):
    resource = 'attendance_regularization'
    model = Regularization
    related = ('entity', 'project', 'site', 'created_by', 'employee')
    serializer = RegIn
    update_fn = plain_fn(ts.regularization_update)
    transition_fn = plain_fn(ts.regularization_transition)

    def do_create(self, request, d): return ts.regularization_create(request.user, self.authz, self.target(d.pop('employeeId', None)), d)

    def row(self, r):
        return {**super().row(r), 'date': r.date, 'kind': r.kind, 'inTime': hm(r.in_time), 'outTime': hm(r.out_time), 'outNextDay': r.out_next_day,
                'reason': r.reason, 'approvedAt': r.approved_at}

    def detail_extra(self, r):
        d = super().detail_extra(r)
        day = AttendanceDay.objects.filter(employee=r.employee, date=r.date).select_related('employee', 'project', 'site', 'shift').first()
        d['day'] = day_out(day, True) if day else None
        return d

    @action(detail=False, methods=['get'])
    def choices(self, request):
        return Response({'kinds': REG_KINDS, 'me': emp_ref(ts.my_employee(request.user)), 'staff': self.employees()})


# ---- HR-10 monthly freeze ----------------------------------------------------------------------------------------------------
class PeriodIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    month = serializers.RegexField(r'^\d{4}-\d{2}$', required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)


class PeriodViewSet(Base):
    resource = 'attendance_period'
    model = AttendancePeriod
    serializer = PeriodIn
    transition_fn = plain_fn(ts.period_transition)

    def search_q(self, term): return Q(document_no__icontains=term)

    def do_create(self, request, d): return ts.period_create(request.user, self.authz, self.entity(d.get('entityId')), month_of(d.get('month')))

    def partial_update(self, request, pk=None): raise DomainError('Use refresh to recompute a draft freeze', code='INVALID_TRANSITION', status=409)

    def row(self, p):
        return {**self.common(p), 'periodStart': p.period_start, 'periodEnd': p.period_end, 'month': f'{p.period_start:%b %Y}', 'totals': p.totals,
                'lockedAt': p.locked_at}

    def detail_extra(self, p):
        d = super().detail_extra(p)
        d['lines'] = ts.period_lines(p)
        d['blockers'] = ts.period_blockers(p) if p.status in ('draft', 'returned') else []
        return d

    @action(detail=True, methods=['post'])
    def refresh(self, request, pk=None):
        p = ts.period_refresh(request.user, self.authz, self._get(pk), request.data.get('expectedVersion'))
        return Response(self.out(self._get(p.pk), True))

    @action(detail=True, methods=['get'], url_path='lines-export')
    def lines_export(self, request, pk=None):
        p = self._get(pk)
        head = ['Employee ID', 'Name', 'Days', 'Present', 'Half days', 'Absent', 'Paid leave', 'Unpaid leave', 'Holidays', 'Weekly offs', 'Paid days', 'LOP days',
                'OT paid (h)', 'Comp-off credited', 'Late days', 'Project split']
        rows = [[L['code'], L['name'], L['calendarDays'], L['present'], L['halfDays'], L['absent'], L['paidLeave'], L['unpaidLeave'], L['holidays'], L['weeklyOffs'],
                 L['paidDays'], L['lopDays'], round(L['otPayMinutes'] / 60, 2), L['compOffCredited'], L['late'],
                 '; '.join(f'{k}: {v}' for k, v in L['projects'].items())] for L in ts.period_lines(p)]
        return csv_response(f'attendance-freeze-{p.period_start:%Y-%m}', head, rows)

    @action(detail=False, methods=['get'])
    def choices(self, request): return Response({'entities': self.entities()})


# ---- HR-11 leave ---------------------------------------------------------------------------------------------------------
class LeaveIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    employeeId = serializers.UUIDField(required=False, allow_null=True)
    leaveTypeId = serializers.UUIDField(required=False)
    fromDate = serializers.DateField(source='from_date', required=False)
    toDate = serializers.DateField(source='to_date', required=False)
    fromSession = serializers.ChoiceField(choices=SESSIONS, source='from_session', required=False)
    toSession = serializers.ChoiceField(choices=SESSIONS, source='to_session', required=False)
    hours = serializers.DecimalField(max_digits=4, decimal_places=1, required=False, allow_null=True)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)
    contact = serializers.CharField(max_length=120, required=False, allow_blank=True)


class LeaveViewSet(Guarded, Base):
    resource = 'leave_request'
    model = LeaveRequest
    related = ('entity', 'project', 'site', 'created_by', 'employee', 'leave_type')
    serializer = LeaveIn
    update_fn = plain_fn(ts.leave_update)
    transition_fn = plain_fn(ts.leave_transition)

    def tx(self, o): return ts.leave_transitions(o, self.authz, self.request.user)

    def filtered(self, act='view'):
        qs = super().filtered(act)
        q = self.request.query_params
        if q.get('mine'): qs = qs.filter(employee__user=self.request.user)
        if q.get('type'): qs = qs.filter(leave_type__code=q['type'])
        if q.get('on'): qs = qs.filter(from_date__lte=q['on'], to_date__gte=q['on'])
        return qs

    def resolve(self, d):
        d = self.place(d)
        if 'leaveTypeId' in d:
            d['leave_type'] = LeaveType.objects.filter(pk=d.pop('leaveTypeId'), org=self.request.user.org, is_active=True).first()
            if not d['leave_type']: raise DomainError('Choose the leave type', field_errors={'leaveTypeId': ['Invalid']})
        return d

    def own_only(self, emp):
        """Leave is applied by the employee for themself; only HR (leave_request manage) applies for someone else."""
        me = ts.my_employee(self.request.user)
        if (not me or emp.pk != me.pk) and not self.authz.check('leave_request', 'manage', entity_id=emp.entity_id).allowed:
            raise Forbidden('You can apply leave only for yourself')
        return emp

    def do_create(self, request, d): return ts.leave_create(request.user, self.authz, self.own_only(self.target(d.pop('employeeId', None))), d)

    def row(self, r):
        return {**super().row(r), 'leaveType': {'id': str(r.leave_type_id), 'code': r.leave_type.code, 'name': r.leave_type.name, 'hourly': r.leave_type.hourly},
                'fromDate': r.from_date, 'toDate': r.to_date, 'fromSession': r.from_session, 'toSession': r.to_session, 'hours': str(r.hours) if r.hours else None,
                'units': str(r.units), 'lopUnits': str(r.lop_units), 'shortfall': str(r.shortfall), 'reason': r.reason, 'contact': r.contact,
                'approvedAt': r.approved_at, 'withdrawnAt': r.withdrawn_at}

    def detail_extra(self, r):
        d = super().detail_extra(r)
        d['days'] = r.days
        if acc.can(self.authz, 'leave_request', 'view', r):
            b = ts.balance(r.employee, r.leave_type)
            d['balance'] = str(b) if b is not None else None
        return d

    @action(detail=False, methods=['post'])
    def preview(self, request):
        ser = LeaveIn(data=request.data); ser.is_valid(raise_exception=True)
        d = self.resolve(dict(ser.validated_data))
        emp = self.own_only(self.target(d.get('employeeId')))
        if not d.get('leave_type') or d['leave_type'].entity_id != emp.entity_id: raise DomainError('Choose the leave type', field_errors={'leaveTypeId': ['Required']})
        return Response(ts.leave_plan(emp, d['leave_type'], d.get('from_date'), d.get('to_date'), d.get('from_session', 'full'), d.get('to_session', 'full'),
                                      d.get('hours'), exclude=request.data.get('excludeId') or None))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        me = ts.my_employee(request.user)
        ents = {e['id'] for e in self.entities()} | ({str(me.entity_id)} if me else set())
        for e in LegalEntity.objects.filter(pk__in=ents): ts.ensure_defaults(e)
        types = LeaveType.objects.filter(entity_id__in=ents, is_active=True)
        manage = any(self.authz.check('leave_request', 'manage', entity_id=e).allowed for e in ents)
        return Response({'me': emp_ref(me), 'meEntityId': str(me.entity_id) if me else None, 'sessions': SESSIONS, 'types': [lt_out(t) for t in types],
                         'staff': self.employees(), 'canManage': manage, 'canApplyForOthers': manage})


class AdjustIn(serializers.Serializer):
    employeeId = serializers.UUIDField()
    leaveTypeId = serializers.UUIDField()
    units = serializers.DecimalField(max_digits=6, decimal_places=2)
    reason = serializers.CharField(max_length=300)
    kind = serializers.ChoiceField(choices=['adjust', 'opening'], required=False, default='adjust')


class LeaveBalanceViewSet(ScopedViewSetMixin, viewsets.ViewSet):
    resource = 'leave_request'

    def who(self, pk):
        if not pk:
            emp = ts.my_employee(self.request.user)
            if not emp: raise DomainError('Your login is not linked to an active employee record', code='NO_EMPLOYEE', status=409)
            return emp
        emp = Employee.objects.filter(pk=pk, org=self.request.user.org).first()
        if not emp or not (emp.user_id == self.request.user.pk or self.authz.check('leave_request', 'list', entity_id=emp.entity_id, project_id=emp.project_id,
                                                                                    site_id=emp.site_id).allowed):
            raise Http404
        return emp

    def list(self, request):
        emp = self.who(request.query_params.get('employee'))
        ts.ensure_defaults(emp.entity)
        ledger = LeaveLedger.objects.filter(employee=emp).select_related('leave_type').order_by('-on_date', '-id')[:300]
        return Response({'employee': emp_ref(emp), 'balances': ts.balances(emp),
                         'ledger': [{'id': x.pk, 'type': x.leave_type.code, 'kind': x.kind, 'units': str(x.units), 'onDate': x.on_date, 'expiresOn': x.expires_on,
                                     'source': x.source, 'note': x.note} for x in ledger],
                         'canAdjust': acc.can(self.authz, 'leave_request', 'manage', emp)})

    @action(detail=False, methods=['post'])
    def adjust(self, request):
        ser = AdjustIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        emp = self.who(d['employeeId'])
        lt = LeaveType.objects.filter(pk=d['leaveTypeId'], entity_id=emp.entity_id).first()
        if not lt: raise DomainError('Choose the leave type', field_errors={'leaveTypeId': ['Invalid']})
        with transaction.atomic(): ts.adjust_balance(request.user, self.authz, emp, lt, d['units'], d['reason'], d['kind'])
        return Response({'balances': ts.balances(emp)}, status=201)


# ---- HR-13 overtime / comp-off -----------------------------------------------------------------------------------------------
class OtIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    employeeId = serializers.UUIDField(required=False, allow_null=True)
    workDate = serializers.DateField(source='work_date', required=False)
    compensation = serializers.ChoiceField(choices=COMPENSATION, required=False)
    payMinutes = serializers.IntegerField(source='pay_minutes', min_value=0, max_value=1440, required=False)
    creditMinutes = serializers.IntegerField(source='credit_minutes', min_value=0, max_value=1440, required=False)
    workDone = serializers.CharField(source='work_done', max_length=500, required=False, allow_blank=True)


class OvertimeViewSet(Guarded, Base):
    resource = 'overtime'
    model = OvertimeClaim
    related = ('entity', 'project', 'site', 'created_by', 'employee', 'day')
    serializer = OtIn
    update_fn = plain_fn(ts.ot_update)
    transition_fn = plain_fn(ts.ot_transition)

    def do_create(self, request, d): return ts.ot_create(request.user, self.authz, self.target(d.pop('employeeId', None)), d)

    def filtered(self, act='view'):
        qs = super().filtered(act)
        q = self.request.query_params
        if q.get('compensation'): qs = qs.filter(compensation=q['compensation'])
        if q.get('mine'): qs = qs.filter(employee__user=self.request.user)
        return qs

    def row(self, c):
        return {**super().row(c), 'workDate': c.work_date, 'dayId': str(c.day_id), 'eligibleMinutes': c.eligible_minutes, 'compensation': c.compensation,
                'payMinutes': c.pay_minutes, 'creditMinutes': c.credit_minutes, 'creditUnits': str(c.credit_units), 'creditExpires': c.credit_expires,
                'rateMultiplier': str(c.rate_multiplier), 'workDone': c.work_done, 'approvedAt': c.approved_at}

    def detail_extra(self, c):
        d = super().detail_extra(c)
        d['day'] = day_out(AttendanceDay.objects.select_related('employee', 'project', 'site', 'shift').get(pk=c.day_id), True)
        return d

    @action(detail=False, methods=['get'])
    def eligible(self, request):
        emp = self.target(request.query_params.get('employee'))
        d = day_of(request.query_params.get('date'))
        if not ts.employed(emp, d) or d > business_date(): return Response({'eligibleMinutes': 0, 'day': None})
        row = AttendanceDay.objects.filter(employee=emp, date=d).first()
        if row and not row.period_id: row = ts.recompute(row)
        pol = ts.policy(emp.entity_id)
        return Response({'eligibleMinutes': row.extra_minutes if row else 0, 'day': day_out(row) if row else None, 'policy': policy_out(pol),
                         'claimed': OvertimeClaim.objects.filter(employee=emp, work_date=d).exclude(status__in=['cancelled', 'rejected']).values_list('document_no', flat=True).first()})

    @action(detail=False, methods=['get'])
    def choices(self, request): return Response({'me': emp_ref(ts.my_employee(request.user)), 'staff': self.employees(), 'compensation': COMPENSATION})


# ---- setup: shifts, holidays, policy, leave types ------------------------------------------------------------------------------
class ShiftIn(serializers.Serializer):
    id = serializers.UUIDField(required=False, allow_null=True)
    entityId = serializers.UUIDField()
    code = serializers.RegexField(r'^[A-Za-z0-9_-]{1,20}$')
    name = serializers.CharField(max_length=80)
    start = serializers.TimeField()
    end = serializers.TimeField()
    graceMinutes = serializers.IntegerField(min_value=0, max_value=120, default=10)
    halfDayMinutes = serializers.IntegerField(min_value=60, max_value=720, default=240)
    fullDayMinutes = serializers.IntegerField(min_value=120, max_value=960, default=480)
    otAfterMinutes = serializers.IntegerField(min_value=0, max_value=240, default=30)
    weeklyOff = serializers.ListField(child=serializers.IntegerField(min_value=0, max_value=6), max_length=3, default=list)
    isDefault = serializers.BooleanField(default=False)
    isActive = serializers.BooleanField(default=True)


class HolidayIn(serializers.Serializer):
    entityId = serializers.UUIDField()
    projectId = serializers.UUIDField(required=False, allow_null=True)
    date = serializers.DateField()
    name = serializers.CharField(max_length=120)
    kind = serializers.ChoiceField(choices=HOLIDAY_KINDS, default='festival')


class PolicyIn(serializers.Serializer):
    entityId = serializers.UUIDField()
    expectedVersion = serializers.IntegerField(min_value=1)
    geofenceMode = serializers.ChoiceField(choices=['flag', 'block'], required=False)
    webPunchAllowed = serializers.BooleanField(required=False)
    staleOpenHours = serializers.IntegerField(min_value=8, max_value=36, required=False)
    otDailyCapMinutes = serializers.IntegerField(min_value=0, max_value=720, required=False)
    otMonthlyCapMinutes = serializers.IntegerField(min_value=0, max_value=9000, required=False)
    otRateMultiplier = serializers.DecimalField(max_digits=4, decimal_places=2, min_value=Decimal('1'), max_value=Decimal('3'), required=False)
    compOffExpiryDays = serializers.IntegerField(min_value=7, max_value=365, required=False)
    compOffHalfDayMinutes = serializers.IntegerField(min_value=60, max_value=720, required=False)
    compOffFullDayMinutes = serializers.IntegerField(min_value=120, max_value=960, required=False)
    allowPayAndCredit = serializers.BooleanField(required=False)


class LeaveTypeIn(serializers.Serializer):
    id = serializers.UUIDField(required=False, allow_null=True)
    entityId = serializers.UUIDField()
    code = serializers.RegexField(r'^[A-Za-z0-9]{1,10}$')
    name = serializers.CharField(max_length=80)
    paid = serializers.BooleanField(default=True)
    tracksBalance = serializers.BooleanField(default=True)
    annualQuota = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=Decimal('0'), default=0)
    accrual = serializers.ChoiceField(choices=ACCRUALS, default='yearly')
    carryForwardMax = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=Decimal('0'), default=0)
    halfDayAllowed = serializers.BooleanField(default=True)
    countHolidays = serializers.BooleanField(default=False)
    evidenceAfterDays = serializers.DecimalField(max_digits=5, decimal_places=1, min_value=Decimal('0'), required=False, allow_null=True)
    maxConsecutiveDays = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=Decimal('0.5'), required=False, allow_null=True)
    insufficient = serializers.ChoiceField(choices=INSUFFICIENT, default='block')
    gender = serializers.ChoiceField(choices=['', 'male', 'female'], default='', allow_blank=True)
    minServiceDays = serializers.IntegerField(min_value=0, max_value=3650, default=0)
    isActive = serializers.BooleanField(default=True)


class AssignShiftIn(serializers.Serializer):
    employeeIds = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=500)
    shiftId = serializers.UUIDField()
    validFrom = serializers.DateField()


SHIFT_MAP = {'code': 'code', 'name': 'name', 'start': 'start_time', 'end': 'end_time', 'graceMinutes': 'grace_minutes', 'halfDayMinutes': 'half_day_minutes',
             'fullDayMinutes': 'full_day_minutes', 'otAfterMinutes': 'ot_after_minutes', 'weeklyOff': 'weekly_off', 'isDefault': 'is_default', 'isActive': 'is_active'}
POLICY_MAP = {'geofenceMode': 'geofence_mode', 'webPunchAllowed': 'web_punch_allowed', 'staleOpenHours': 'stale_open_hours',
              'otDailyCapMinutes': 'ot_daily_cap_minutes', 'otMonthlyCapMinutes': 'ot_monthly_cap_minutes', 'otRateMultiplier': 'ot_rate_multiplier',
              'compOffExpiryDays': 'comp_off_expiry_days', 'compOffHalfDayMinutes': 'comp_off_half_day_minutes',
              'compOffFullDayMinutes': 'comp_off_full_day_minutes', 'allowPayAndCredit': 'allow_pay_and_credit'}
LT_MAP = {'code': 'code', 'name': 'name', 'paid': 'paid', 'tracksBalance': 'tracks_balance', 'annualQuota': 'annual_quota', 'accrual': 'accrual',
          'carryForwardMax': 'carry_forward_max', 'halfDayAllowed': 'half_day_allowed', 'countHolidays': 'count_holidays',
          'evidenceAfterDays': 'evidence_after_days', 'maxConsecutiveDays': 'max_consecutive_days', 'insufficient': 'insufficient', 'gender': 'gender',
          'minServiceDays': 'min_service_days', 'isActive': 'is_active'}


class TimeSetupViewSet(ScopedViewSetMixin, viewsets.ViewSet):
    resource = 'attendance'

    def ent(self, pk, write=True):
        e = LegalEntity.objects.filter(pk=pk, org=self.request.user.org).first() if pk else None
        if not e: raise DomainError('Choose the company', field_errors={'entityId': ['Required']})
        if write and not self.authz.check('attendance', 'manage', entity_id=e.pk).allowed: raise Forbidden('Only HR can change time settings')
        return e

    def list(self, request):
        ents = [e for e in LegalEntity.objects.filter(org=request.user.org, is_active=True)
                if self.authz.check('attendance', 'list', entity_id=e.pk).allowed or self.authz.check('leave_request', 'list', entity_id=e.pk).allowed
                or (ts.my_employee(request.user) and ts.my_employee(request.user).entity_id == e.pk)]
        if not ents: raise Forbidden('Not permitted')
        e = next((x for x in ents if str(x.pk) == request.query_params.get('entity')), ents[0])
        ts.ensure_defaults(e)
        y = int(request.query_params.get('year') or business_date().year)
        return Response({'entities': [{'id': str(x.pk), 'name': x.name} for x in ents], 'entityId': str(e.pk),
                         'canManage': self.authz.check('attendance', 'manage', entity_id=e.pk).allowed,
                         'shifts': [shift_out(s) for s in Shift.objects.filter(entity=e)], 'policy': policy_out(ts.policy(e.pk)),
                         'holidays': [{'id': str(h.pk), 'date': h.date, 'name': h.name, 'kind': h.kind, 'project': proj_ref(h.project)}
                                      for h in Holiday.objects.filter(entity=e, date__year=y).select_related('project')],
                         'leaveTypes': [lt_out(t) for t in LeaveType.objects.filter(entity=e)],
                         'projects': [proj_ref(p) for p in e.projects.exclude(status='closed').order_by('code')] if hasattr(e, 'projects') else [], 'year': y})

    @action(detail=False, methods=['post'])
    def shift(self, request):
        ser = ShiftIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        e = self.ent(d['entityId'])
        s = Shift.objects.filter(pk=d['id'], entity=e).first() if d.get('id') else Shift(org_id=e.org_id, entity=e)
        if d.get('id') and not s: raise Http404
        if d['halfDayMinutes'] >= d['fullDayMinutes']: raise DomainError('Half-day minutes must be below full-day minutes', field_errors={'halfDayMinutes': ['Too high']})
        if d['start'] == d['end']: raise DomainError('Start and end cannot be equal', field_errors={'end': ['Invalid']})
        with transaction.atomic():
            if d['isDefault']: Shift.objects.filter(entity=e, is_default=True).exclude(pk=s.pk).update(is_default=False)
            for k, f in SHIFT_MAP.items(): setattr(s, f, d[k] if k != 'code' else d[k].upper())
            if s.pk and Shift.objects.filter(entity=e, code=s.code).exclude(pk=s.pk).exists() or not d.get('id') and Shift.objects.filter(entity=e, code=s.code).exists():
                raise DomainError('Shift code already used', code='DUPLICATE', status=409, field_errors={'code': ['Duplicate']})
            s.version += 1 if d.get('id') else 0
            s.save()
        return Response(shift_out(s), status=200 if d.get('id') else 201)

    @action(detail=False, methods=['post'], url_path='assign-shift')
    def assign_shift(self, request):
        ser = AssignShiftIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        s = Shift.objects.filter(pk=d['shiftId'], org=request.user.org, is_active=True).first()
        if not s: raise DomainError('Choose an active shift', field_errors={'shiftId': ['Invalid']})
        self.ent(s.entity_id)
        n = 0
        with transaction.atomic():
            for emp in Employee.objects.filter(pk__in=d['employeeIds'], entity_id=s.entity_id, status__in=['active', 'notice']):
                ts.not_locked(emp.entity_id, d['validFrom'])
                cur = emp.shifts.filter(valid_to__isnull=True).first()
                if cur and cur.shift_id == s.pk: continue
                if cur:
                    if cur.valid_from >= d['validFrom']: raise DomainError(f'{emp.code}: shift history from {cur.valid_from} cannot be rewritten', code='INVALID_DATE', status=409)
                    cur.valid_to = d['validFrom'] - timedelta(days=1)
                    cur.save(update_fields=['valid_to'])
                emp.shifts.create(shift=s, valid_from=d['validFrom'], created_by=request.user)
                AttendanceDay.objects.filter(employee=emp, date__gte=d['validFrom'], period__isnull=True).update(shift=s)
                n += 1
        return Response({'assigned': n})

    @action(detail=False, methods=['post'])
    def holiday(self, request):
        ser = HolidayIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        e = self.ent(d['entityId'])
        ts.not_locked(e.pk, d['date'])
        proj = e.projects.filter(pk=d['projectId']).first() if d.get('projectId') else None
        if d.get('projectId') and not proj: raise DomainError('Unknown project', field_errors={'projectId': ['Invalid']})
        if Holiday.objects.filter(entity=e, date=d['date'], project=proj).exists():
            raise DomainError('A holiday already exists on this date', code='DUPLICATE', status=409, field_errors={'date': ['Duplicate']})
        h = Holiday.objects.create(org_id=e.org_id, entity=e, project=proj, date=d['date'], name=d['name'].strip(), kind=d['kind'])
        for day in AttendanceDay.objects.filter(entity=e, date=h.date, period__isnull=True).select_related('employee'): ts.recompute(day)
        return Response({'id': str(h.pk)}, status=201)

    @action(detail=False, methods=['post'], url_path='holiday-delete')
    def holiday_delete(self, request):
        h = Holiday.objects.filter(pk=request.data.get('id'), org=request.user.org).first()
        if not h: raise Http404
        self.ent(h.entity_id)
        ts.not_locked(h.entity_id, h.date)
        if h.kind == 'national': raise DomainError('National holidays cannot be removed', code='INVALID_TRANSITION', status=409)
        d, e = h.date, h.entity_id
        h.delete()
        for day in AttendanceDay.objects.filter(entity_id=e, date=d, period__isnull=True).select_related('employee'): ts.recompute(day)
        return Response({'deleted': True})

    @action(detail=False, methods=['post'])
    def policy(self, request):
        ser = PolicyIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        e = self.ent(d['entityId'])
        with transaction.atomic():
            p = TimePolicy.objects.select_for_update().get_or_create(entity=e)[0]
            check_version(p, d['expectedVersion'])
            for k, f in POLICY_MAP.items():
                if k in d: setattr(p, f, d[k])
            if p.comp_off_half_day_minutes >= p.comp_off_full_day_minutes:
                raise DomainError('Comp-off half-day minutes must be below full-day', field_errors={'compOffHalfDayMinutes': ['Too high']})
            p.version += 1
            p.updated_by = request.user
            p.save()
        return Response(policy_out(p))

    @action(detail=False, methods=['post'], url_path='leave-type')
    def leave_type(self, request):
        ser = LeaveTypeIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        e = self.ent(d['entityId'])
        if not self.authz.check('leave_request', 'manage', entity_id=e.pk).allowed: raise Forbidden('Only HR can change leave types')
        t = LeaveType.objects.filter(pk=d['id'], entity=e).first() if d.get('id') else LeaveType(org_id=e.org_id, entity=e)
        if d.get('id') and not t: raise Http404
        code = d['code'].upper()
        if LeaveType.objects.filter(entity=e, code=code).exclude(pk=t.pk if d.get('id') else None).exists():
            raise DomainError('Leave code already used', code='DUPLICATE', status=409, field_errors={'code': ['Duplicate']})
        for k, f in LT_MAP.items():
            if k in d: setattr(t, f, d[k] if k != 'code' else code)
        if d.get('id'): t.version += 1
        t.save()
        return Response(lt_out(t), status=200 if d.get('id') else 201)
