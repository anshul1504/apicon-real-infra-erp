"""HR-10 attendance · HR-11 leave · HR-13 overtime / comp-off services.

Acceptance anchors: a repeated check-in during the same open shift returns the existing punch; overlapping leave or
insufficient balance is routed by the leave type's policy (block · excess as LOP · advance with HR approval); one hour of
overtime is paid or credited as comp-off, never both unless policy explicitly allows it; a frozen month refuses changes.
"""
import math
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_FLOOR
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from core.services import DomainError, Forbidden, audit, business_date, check_version, next_document_no
from . import access as acc
from .models import Employee
from .services import EDITABLE, bad, can_edit, editable, flow, lock, stamp, transitions as base_transitions
from .time_models import (AttendanceDay, AttendancePeriod, Holiday, LeaveLedger, LeaveRequest, LeaveType, OvertimeClaim, Punch,
                          Regularization, Shift, TimePolicy, COMPENSATION, REG_KINDS, SESSIONS)

Z = Decimal('0')
HALF = Decimal('0.5')
ONE = Decimal('1')
IST = ZoneInfo(settings.DISPLAY_TIME_ZONE)
LIVE = ('active', 'notice')


def local(dt): return dt.astimezone(IST)
def at(d, t): return datetime.combine(d, t, tzinfo=IST)
def mins(a, b): return max(int((b - a).total_seconds() // 60), 0)
def floor_half(x): return (Decimal(x) * 2).to_integral_value(rounding=ROUND_FLOOR) / 2
def dates(a, b):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)
def month_bounds(d):
    start = d.replace(day=1)
    nxt = (start + timedelta(days=32)).replace(day=1)
    return start, nxt - timedelta(days=1)


# ---- defaults ------------------------------------------------------------------------------------------------------------
DEFAULT_SHIFTS = [('GEN', 'General (day)', '09:00', '18:00', True), ('NIGHT', 'Night pour', '21:00', '06:00', False)]
# code, name, paid, tracks, quota, accrual, carry, half, hourly, max_h, sandwich, evidence, max_consec, insufficient, gender, min_service, comp_off, sort
DEFAULT_LEAVES = [
    ('CL', 'Casual leave', True, True, 8, 'yearly', 0, True, False, 0, False, None, 3, 'block', '', 0, False, 10),
    ('SL', 'Sick leave', True, True, 7, 'yearly', 0, True, False, 0, False, 2, None, 'lop', '', 0, False, 20),
    ('EL', 'Earned leave', True, True, 18, 'monthly', 30, True, False, 0, True, None, None, 'hr', '', 0, False, 30),
    ('CO', 'Compensatory off', True, True, 0, 'none', 0, True, False, 0, False, None, None, 'block', '', 0, True, 40),
    ('ML', 'Maternity leave', True, True, 182, 'yearly', 0, False, False, 0, True, 1, 182, 'block', 'female', 80, False, 50),
    ('PTL', 'Paternity leave', True, True, 5, 'yearly', 0, False, False, 0, False, None, 5, 'block', 'male', 0, False, 60),
    ('LOP', 'Leave without pay', False, False, 0, 'none', 0, True, False, 0, False, None, None, 'block', '', 0, False, 70),
    ('PER', 'Short permission (hours)', True, False, 0, 'none', 0, False, True, 4, False, None, None, 'block', '', 0, False, 80),
]
NATIONAL = [(1, 26, 'Republic Day'), (8, 15, 'Independence Day'), (10, 2, 'Gandhi Jayanti')]


def ensure_defaults(entity):
    """Idempotent: a company gets a day + night shift, statutory leave types, policy and national holidays."""
    from datetime import time as T
    if not Shift.objects.filter(entity=entity).exists():
        for code, name, a, b, default in DEFAULT_SHIFTS:
            try:
                with transaction.atomic():
                    Shift.objects.create(org=entity.org, entity=entity, code=code, name=name, start_time=T.fromisoformat(a), end_time=T.fromisoformat(b),
                                         weekly_off=[6], is_default=default)
            except IntegrityError: pass
    if not LeaveType.objects.filter(entity=entity).exists():
        for (code, name, paid, tracks, quota, accrual, carry, half, hourly, max_h, sandwich, evidence, consec, insuff, gender, service, co,
             sort) in DEFAULT_LEAVES:
            try:
                with transaction.atomic():
                    LeaveType.objects.create(org=entity.org, entity=entity, code=code, name=name, paid=paid, tracks_balance=tracks, annual_quota=quota,
                                             accrual=accrual, carry_forward_max=carry, half_day_allowed=half, hourly=hourly, max_hours_per_month=max_h,
                                             count_holidays=sandwich, evidence_after_days=evidence, max_consecutive_days=consec, insufficient=insuff,
                                             gender=gender, min_service_days=service, is_comp_off=co, sort=sort)
            except IntegrityError: pass
    TimePolicy.objects.get_or_create(entity=entity)
    y = business_date().year
    for year in (y, y + 1):
        for m, d, name in NATIONAL:
            if not Holiday.objects.filter(entity=entity, project__isnull=True, date=date(year, m, d)).exists():
                try:
                    with transaction.atomic(): Holiday.objects.create(org=entity.org, entity=entity, date=date(year, m, d), name=name, kind='national')
                except IntegrityError: pass


def policy(entity_id):
    return TimePolicy.objects.get_or_create(entity_id=entity_id)[0]


def has_role(authz, *codes): return any(g.role in codes for g in authz.grantables)


# ---- calendar ------------------------------------------------------------------------------------------------------------
def _on(rows, d):
    hit = None
    for r in rows:
        if r.valid_from <= d and (r.valid_to is None or r.valid_to >= d): hit = r
    return hit


def assignment_on(emp, d): return _on(list(emp.assignments.all()), d)


def shift_for(emp, d):
    r = _on(list(emp.shifts.select_related('shift')), d)
    return r.shift if r else Shift.objects.filter(entity_id=emp.entity_id, is_default=True).first()


def holiday_name(entity_id, d, project_id):
    for h in Holiday.objects.filter(entity_id=entity_id, date=d):
        if h.project_id is None or h.project_id == project_id: return h.name
    return ''


def employed(emp, d):
    return emp.date_of_joining <= d and (emp.exit_date is None or d <= emp.exit_date) and emp.status in ('active', 'notice', 'separated')


def is_off(emp, d, project_id=None, shift=None):
    sh = shift or shift_for(emp, d)
    if sh and d.weekday() in (sh.weekly_off or []): return 'Weekly off'
    return holiday_name(emp.entity_id, d, project_id if project_id is not None else emp.project_id)


def locked(entity_id, d):
    return AttendancePeriod.objects.filter(entity_id=entity_id, status__in=['in_review', 'approved'], period_start__lte=d, period_end__gte=d).first()


def not_locked(entity_id, *ds):
    for d in ds:
        p = locked(entity_id, d)
        if p:
            word = 'frozen' if p.status == 'approved' else 'under freeze review'
            raise DomainError(f'Attendance for {d:%b %Y} is {word} ({p.document_no}) — changes are not allowed', code='PERIOD_LOCKED', status=409)


# ---- attendance days -----------------------------------------------------------------------------------------------------
def day_row(emp, d):
    row = AttendanceDay.objects.filter(employee=emp, date=d).first()
    if row: return row
    a = assignment_on(emp, d)
    row = AttendanceDay(org_id=emp.org_id, entity_id=emp.entity_id, employee=emp, date=d, project_id=a.project_id if a else emp.project_id,
                        site_id=a.site_id if a else emp.site_id, shift=shift_for(emp, d))
    try:
        with transaction.atomic(): row.save()
    except IntegrityError:
        row = AttendanceDay.objects.get(employee=emp, date=d)
    return row


def recompute(row, today=None, save=True):
    today = today or business_date()
    emp = row.employee
    sh = row.shift or shift_for(emp, row.date)
    row.shift = sh
    pol = policy(row.entity_id)
    punches = list(row.punches.all())
    exc = set()
    row.holiday = holiday_name(row.entity_id, row.date, row.project_id)
    off = bool(sh and row.date.weekday() in (sh.weekly_off or []))
    closed = [p for p in punches if p.out_at and p.out_location != 'missing']
    missing = [p for p in punches if p.out_location == 'missing']
    open_ = [p for p in punches if not p.out_at]
    stale = [p for p in open_ if timezone.now() - p.in_at > timedelta(hours=pol.stale_open_hours)]
    worked = sum(mins(p.in_at, p.out_at) for p in closed)
    row.worked_minutes = worked
    row.first_in = min((p.in_at for p in punches), default=None)
    row.last_out = max((p.out_at for p in closed), default=None)
    row.late_minutes = row.early_minutes = row.extra_minutes = 0
    full, half = (sh.full_day_minutes, sh.half_day_minutes) if sh else (480, 240)
    if sh and row.first_in and not (row.holiday or off):
        late = mins(at(row.date, sh.start_time), row.first_in)
        if late > sh.grace_minutes: row.late_minutes = late; exc.add('late')
        if row.last_out and not open_ and worked < full:
            end = at(row.date + timedelta(days=1 if sh.overnight else 0), sh.end_time)
            if row.last_out < end: row.early_minutes = mins(row.last_out, end); exc.add('early_out')
    for p in punches:
        for loc in (p.in_location, p.out_location):
            if loc == 'outside': exc.add('outside_geofence')
            if loc == 'denied': exc.add('location_denied')
        if p.source == 'supervisor': exc.add('supervisor_marked')
    if missing or stale: exc.add('missing_out')
    work_units = ONE if worked >= full else HALF if worked >= half else Z
    if worked and work_units == Z and not (row.holiday or off): exc.add('short_hours')
    leave = row.leave_units or Z
    if row.holiday or off:
        row.extra_minutes = worked if worked >= (sh.ot_after_minutes if sh else 30) else 0
    elif worked > full and worked - full >= (sh.ot_after_minutes if sh else 30):
        row.extra_minutes = worked - full
    if not employed(emp, row.date):
        row.status, row.present_units = 'not_employed', Z
    elif leave >= ONE:
        row.status, row.present_units = 'leave', Z
    elif missing or stale:
        row.status, row.present_units = 'missing_punch', min(work_units, ONE - leave)
    elif row.holiday or off:
        row.status, row.present_units = ('holiday' if row.holiday else 'weekly_off'), Z
    elif open_:
        row.status, row.present_units = 'pending', min(work_units, ONE - leave)
    else:
        row.present_units = min(work_units, ONE - leave)
        total = row.present_units + leave
        if total >= ONE: row.status = 'present' if row.present_units else 'leave'
        elif total == HALF: row.status = 'half_day'
        elif row.date < today: row.status = 'absent'
        else: row.status = 'pending'
    row.exceptions = sorted(exc)
    if save:
        row.version += 1
        row.save()
    return row


def day_code(row):
    if row.status == 'leave': return row.leave_code or 'L'
    if row.leave_units == HALF: return f'{row.leave_code or "L"}/2'
    return {'present': 'P', 'half_day': 'HD', 'absent': 'A', 'holiday': 'H', 'weekly_off': 'WO', 'missing_punch': 'MP', 'pending': '·',
            'not_employed': ''}.get(row.status, '?')


# ---- punches -------------------------------------------------------------------------------------------------------------
def distance_m(lat1, lng1, lat2, lng2):
    r = 6371000
    p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
    dp, dl = p2 - p1, math.radians(float(lng2) - float(lng1))
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(2 * r * math.asin(math.sqrt(a)))


def check_location(site, lat, lng):
    if site is None or site.latitude is None or site.longitude is None: return 'not_checked', None
    if lat is None or lng is None: return 'denied', None
    dist = distance_m(lat, lng, site.latitude, site.longitude)
    return ('ok' if dist <= site.geofence_m else 'outside'), dist


def _loc_guard(pol, loc, dist, site):
    if pol.geofence_mode != 'block': return
    if loc == 'denied': raise DomainError('Allow location access to mark attendance at this site', code='LOCATION_REQUIRED', status=409)
    if loc == 'outside': raise DomainError(f'You are {dist} m from {site.code} — outside the {site.geofence_m} m site boundary', code='OUTSIDE_GEOFENCE', status=409)


def my_employee(user):
    return Employee.objects.filter(user=user, status__in=LIVE).select_related('entity', 'project', 'site').first()


@transaction.atomic
def punch(user, emp, kind, *, site=None, qr=None, lat=None, lng=None, client_ref='', now=None):
    """Self punch. In while already in → the existing punch (acceptance: repeated check-in returns the same result)."""
    from qr.models import QrAlias
    now = now or timezone.now()
    today = local(now).date()
    if not emp or emp.user_id != user.pk: raise Forbidden('Only your own attendance can be punched here')
    emp = Employee.objects.select_for_update().get(pk=emp.pk)  # serialises taps from two devices
    if emp.status not in LIVE: raise DomainError('Only an active employee can mark attendance', code='NOT_ACTIVE', status=409)
    pol = policy(emp.entity_id)
    alias = None
    if qr:
        alias = QrAlias.objects.filter(code=qr, org_id=emp.org_id, active=True, revoked_at__isnull=True).select_related('site').first()
        if not alias: raise DomainError('This QR code is not active', code='QR_INVALID', status=409)
        if alias.site_id:
            if site and site.pk != alias.site_id: raise DomainError(f'This QR belongs to site {alias.site.code}', code='SITE_MISMATCH', status=409)
            site = alias.site
    elif not pol.web_punch_allowed:
        raise DomainError('Scan the site QR to mark attendance', code='QR_REQUIRED', status=409)
    source = 'qr' if alias else 'web'
    open_p = Punch.objects.filter(employee=emp, out_at__isnull=True).select_related('day', 'site').first()
    if kind == 'in':
        if open_p:
            if now - open_p.in_at <= timedelta(hours=pol.stale_open_hours): return open_p, True
            open_p.out_at, open_p.out_location = open_p.in_at, 'missing'  # forgotten out-punch → exception for regularisation
            open_p.save(update_fields=['out_at', 'out_location'])
            recompute(open_p.day)
        if client_ref:
            dup = Punch.objects.filter(employee=emp, client_ref=client_ref).first()
            if dup: return dup, True
        a = assignment_on(emp, today)
        if site is None: site = (a.site if a and a.site_id else None) or emp.site
        if site and a and a.project_id and site.project_id != a.project_id:
            raise DomainError(f'You are assigned to {a.project.code} — {site.code} is not your current site', code='SITE_NOT_ASSIGNED', status=409)
        if site and site.project.entity_id != emp.entity_id: raise DomainError('This site belongs to another company', code='SITE_NOT_ASSIGNED', status=409)
        not_locked(emp.entity_id, today)
        loc, dist = check_location(site, lat, lng)
        _loc_guard(pol, loc, dist, site)
        day = day_row(emp, today)
        p = Punch.objects.create(org_id=emp.org_id, entity_id=emp.entity_id, project_id=site.project_id if site else (a.project_id if a else None),
                                 site=site, employee=emp, day=day, source=source, qr_alias=alias, in_at=now, in_location=loc, in_lat=lat, in_lng=lng,
                                 in_distance_m=dist, client_ref=client_ref or '')
        recompute(day)
        audit('attendance.punch_in', emp, actor=user, data={'site': site.code if site else '', 'location': loc, 'source': source})
        return p, False
    # out
    if not open_p:
        last = Punch.objects.filter(employee=emp, out_at__isnull=False).exclude(out_location='missing').order_by('-out_at').first()
        if last and now - last.out_at <= timedelta(minutes=5): return last, True
        raise DomainError('You have not checked in', code='NOT_CHECKED_IN', status=409)
    if now - open_p.in_at > timedelta(hours=pol.stale_open_hours):
        raise DomainError(f'Your check-in of {local(open_p.in_at):%d %b %H:%M} is too old — raise a missing-punch regularisation', code='MISSING_OUT_PUNCH',
                          status=409)
    not_locked(emp.entity_id, open_p.day.date)
    loc, dist = check_location(open_p.site, lat, lng)
    _loc_guard(pol, loc, dist, open_p.site)
    open_p.out_at, open_p.out_location, open_p.out_lat, open_p.out_lng, open_p.out_distance_m = now, loc, lat, lng, dist
    open_p.save()
    recompute(open_p.day)
    audit('attendance.punch_out', emp, actor=user, data={'location': loc})
    return open_p, False


@transaction.atomic
def mark(user, authz, emp, d, in_time, out_time, out_next_day, reason, site=None):
    """Approved fallback: site supervisor marks staff without a phone. Recorded as an exception for review."""
    if emp.user_id == user.pk: raise Forbidden('Mark your own attendance with check-in')
    if not acc.can(authz, 'attendance', 'mark', emp): raise Forbidden('Not permitted for this employee')
    if not (reason or '').strip(): raise bad('Record why attendance is marked by the supervisor', 'reason')
    today = business_date()
    if d > today: raise bad('Cannot mark a future date', 'date')
    if not employed(emp, d): raise bad('Employee was not on rolls on this date', 'date')
    not_locked(emp.entity_id, d)
    day = day_row(emp, d)
    if day.punches.exists(): raise DomainError('This day already has punches — use a regularisation', code='ALREADY_PUNCHED', status=409)
    in_at = at(d, in_time)
    out_at = at(d + timedelta(days=1 if out_next_day else 0), out_time) if out_time else None
    if out_at and out_at <= in_at: raise bad('Out time must be after in time', 'outTime')
    if not out_at and Punch.objects.filter(employee=emp, out_at__isnull=True).exists(): raise DomainError('Employee already has an open punch', code='OPEN_PUNCH', status=409)
    site = site or day.site
    Punch.objects.create(org_id=emp.org_id, entity_id=emp.entity_id, project_id=day.project_id, site=site, employee=emp, day=day, source='supervisor',
                         in_at=in_at, out_at=out_at, in_location='not_checked', out_location='not_checked' if out_at else '', marked_by=user, reason=reason.strip())
    recompute(day)
    audit('attendance.marked', emp, actor=user, reason=reason, data={'date': str(d)})
    return day


def close_stale(now=None):
    """Auto-close forgotten open punches as missing out-punches (exception until regularised)."""
    now = now or timezone.now()
    n = 0
    for p in Punch.objects.filter(out_at__isnull=True).select_related('day', 'entity'):
        if now - p.in_at > timedelta(hours=policy(p.entity_id).stale_open_hours):
            with transaction.atomic():
                p.out_at, p.out_location = p.in_at, 'missing'
                p.save(update_fields=['out_at', 'out_location'])
                recompute(p.day)
                n += 1
    return n


# ---- guarded approvals ---------------------------------------------------------------------------------------------------
def manager_guard(obj, user, authz):
    e = obj.employee
    if e.user_id == user.pk: raise Forbidden('You cannot approve your own request')
    if obj.project_id: return
    if e.supervisor_id and e.supervisor.user_id == user.pk: return
    if has_role(authz, 'HR_ADMIN', 'SUPER_ADMIN'): return
    raise Forbidden('Head-office requests are approved by the reporting manager or HR')


def guarded_transitions(obj, authz, user, extra=()):
    out = base_transitions(obj, authz, user)
    if 'approve' in out:
        try: manager_guard(obj, user, authz)
        except Forbidden: out = [a for a in out if a not in ('approve', 'return', 'reject')]
    return out + [a for a in extra if a not in out]


# ---- regularisation ------------------------------------------------------------------------------------------------------
def _reg_validate(r):
    today = business_date()
    if r.kind not in REG_KINDS: raise bad('Choose what needs correcting', 'kind')
    if not r.date or r.date > today: raise bad('Choose a past or current date', 'date')
    if not employed(r.employee, r.date): raise bad('Employee was not on rolls on this date', 'date')
    need = {'missing_punch': ('out_time',), 'forgot_in': ('in_time', 'out_time'), 'on_duty': ('in_time', 'out_time'), 'location': (),
            'correction': ()}[r.kind]
    for f in need:
        if not getattr(r, f): raise bad('Enter the time', 'inTime' if f == 'in_time' else 'outTime')
    if r.kind == 'correction' and not (r.in_time or r.out_time): raise bad('Enter the corrected in or out time', 'inTime')
    if r.in_time and r.out_time and not r.out_next_day and r.out_time <= r.in_time: raise bad('Out time must be after in time (tick next day for night shift)', 'outTime')
    if not (r.reason or '').strip(): raise bad('Record the reason', 'reason')
    not_locked(r.entity_id, r.date)
    day = AttendanceDay.objects.filter(employee=r.employee, date=r.date).first()
    if r.kind == 'missing_punch' and not (day and day.punches.filter(Q(out_at__isnull=True) | Q(out_location='missing')).exists()) and not r.in_time:
        raise bad('No open check-in on this date — enter the in time too', 'inTime')
    if r.kind == 'location' and not (day and day.punches.filter(Q(in_location__in=['outside', 'denied']) | Q(out_location__in=['outside', 'denied'])).exists()):
        raise bad('This date has no location exception', 'kind')


def _apply_reg(r, user):
    emp, d = r.employee, r.date
    day = day_row(emp, d)
    in_at = at(d, r.in_time) if r.in_time else None
    out_at = at(d + timedelta(days=1 if r.out_next_day else 0), r.out_time) if r.out_time else None
    ps = list(day.punches.order_by('in_at'))
    mk = dict(org_id=emp.org_id, entity_id=emp.entity_id, project_id=day.project_id, site_id=day.site_id, employee=emp, day=day, marked_by=user,
              reason=f'{r.document_no}: {r.reason}'[:500], in_location='approved', out_location='approved')
    if r.kind == 'missing_punch':
        p = next((x for x in ps if x.out_at is None or x.out_location == 'missing'), None)
        if p:
            if out_at <= p.in_at: raise bad('Out time must be after the check-in', 'outTime')
            p.out_at, p.out_location = out_at, 'approved'
            p.save()
        else:
            Punch.objects.create(source='regularization', in_at=in_at, out_at=out_at, **mk)
    elif r.kind in ('forgot_in', 'on_duty'):
        for x in ps:
            if x.out_at and x.out_location != 'missing' and x.in_at < out_at and in_at < x.out_at:
                raise DomainError('The times overlap an existing punch', code='OVERLAPPING_PUNCH', status=409)
        Punch.objects.create(source='on_duty' if r.kind == 'on_duty' else 'regularization', in_at=in_at, out_at=out_at, **mk)
    elif r.kind == 'location':
        for x in ps:
            if x.in_location in ('outside', 'denied'): x.in_location = 'approved'
            if x.out_location in ('outside', 'denied'): x.out_location = 'approved'
            x.save()
    else:  # correction of first in / last out
        if not ps: raise DomainError('No punches to correct on this date', code='INVALID_TRANSITION', status=409)
        if in_at:
            ps[0].in_at = in_at
            ps[0].save()
        if out_at:
            ps[-1].out_at, ps[-1].out_location = out_at, 'approved'
            ps[-1].save()
    recompute(day)
    audit('attendance.regularized', emp, actor=user, data={'regularization': r.document_no, 'date': str(d), 'kind': r.kind})


REG_FIELDS = ['date', 'kind', 'in_time', 'out_time', 'out_next_day', 'reason']


@transaction.atomic
def regularization_create(user, authz, emp, d):
    r = Regularization(org_id=emp.org_id, entity_id=emp.entity_id, employee=emp, created_by=user, updated_by=user)
    for k in REG_FIELDS:
        if k in d: setattr(r, k, d[k])
    day = AttendanceDay.objects.filter(employee=emp, date=r.date).first() if r.date else None
    a = assignment_on(emp, r.date) if r.date else None
    r.project_id = day.project_id if day else (a.project_id if a else emp.project_id)
    r.site_id = day.site_id if day else (a.site_id if a else emp.site_id)
    r.effective_date = r.date
    acc.need(authz, r, 'create_draft')
    _reg_validate(r)
    if Regularization.objects.filter(employee=emp, date=r.date, status__in=['draft', 'returned', 'in_review']).exists():
        raise DomainError('An open regularisation already exists for this date', code='DUPLICATE', status=409)
    r.document_no = next_document_no(emp.entity, r.DOC_TYPE)
    r.save()
    return stamp(r, user, 'create', data={'employee': str(emp.pk), 'date': str(r.date)})


@transaction.atomic
def regularization_update(user, authz, r, version, d):
    r = lock(r)
    editable(user, authz, r, version)
    for k in REG_FIELDS:
        if k in d and k != 'date': setattr(r, k, d[k])
    _reg_validate(r)
    return stamp(r, user, 'update')


@transaction.atomic
def regularization_transition(user, authz, r, version, action, note):
    r = lock(r)
    check_version(r, version)

    def approve(o):
        _apply_reg(o, user)
        o.approved_at = timezone.now()
    flow(user, authz, r, action, note, on_submit=_reg_validate, on_approve=approve,
         pre_approve=lambda o: (manager_guard(o, user, authz), _reg_validate(o)))
    return r


# ---- monthly freeze ------------------------------------------------------------------------------------------------------
def period_employees(entity_id, start, end):
    return (Employee.objects.filter(entity_id=entity_id, status__in=['active', 'notice', 'separated'], date_of_joining__lte=end)
            .filter(Q(exit_date__isnull=True) | Q(exit_date__gte=start)).select_related('project', 'site').order_by('code'))


def materialize(emp, start, end, today=None):
    today = today or business_date()
    out = []
    for d in dates(max(start, emp.date_of_joining), min(end, emp.exit_date or end, today)):
        out.append(recompute(day_row(emp, d), today))
    return out


def period_blockers(p):
    s, e = p.period_start, p.period_end
    out = []
    mp = AttendanceDay.objects.filter(entity_id=p.entity_id, date__range=(s, e), status__in=['missing_punch', 'pending']).select_related('employee')
    out += [f'{x.employee.code} {x.date:%d %b}: missing out-punch' for x in mp if x.status == 'missing_punch' or x.date < e]
    for model, label, field in ((Regularization, 'regularisation', 'date'),):
        out += [f'{x.employee.code}: {label} {x.document_no} pending' for x in
                model.objects.filter(entity_id=p.entity_id, status__in=['in_review'], **{f'{field}__range': (s, e)}).select_related('employee')]
    out += [f'{x.employee.code}: leave {x.document_no} pending' for x in
            LeaveRequest.objects.filter(entity_id=p.entity_id, status='in_review', from_date__lte=e, to_date__gte=s).select_related('employee')]
    out += [f'{x.employee.code}: overtime {x.document_no} pending' for x in
            OvertimeClaim.objects.filter(entity_id=p.entity_id, status='in_review', work_date__range=(s, e)).select_related('employee')]
    return out


def period_lines(p):
    """Per-employee monthly summary (frozen once approved). Project split keeps cost-centre attribution across transfers."""
    s, e = p.period_start, p.period_end
    days = AttendanceDay.objects.filter(entity_id=p.entity_id, date__range=(s, e)).select_related('employee', 'project').order_by('employee__code', 'date')
    ot = {}
    for c in OvertimeClaim.objects.filter(entity_id=p.entity_id, status='approved', work_date__range=(s, e)):
        x = ot.setdefault(c.employee_id, [0, Z])
        x[0] += c.pay_minutes
        x[1] += c.credit_units
    lines = {}
    for d in days:
        emp = d.employee
        L = lines.setdefault(emp.pk, {'employeeId': str(emp.pk), 'code': emp.code, 'name': emp.name, 'designation': emp.designation, 'present': Z,
                                      'halfDays': 0, 'absent': Z, 'paidLeave': Z, 'unpaidLeave': Z, 'holidays': 0, 'weeklyOffs': 0, 'late': 0,
                                      'exceptions': 0, 'calendarDays': 0, 'paidDays': Z, 'lopDays': Z, 'otPayMinutes': 0, 'compOffCredited': Z,
                                      'leaveByType': {}, 'projects': {}})
        if d.status == 'not_employed': continue
        L['calendarDays'] += 1
        L['present'] += d.present_units
        if d.status == 'half_day': L['halfDays'] += 1
        if d.leave_units:
            L['paidLeave' if d.leave_paid else 'unpaidLeave'] += d.leave_units
            L['leaveByType'][d.leave_code] = str(Decimal(L['leaveByType'].get(d.leave_code, '0')) + d.leave_units)
        off = d.status in ('holiday', 'weekly_off')
        if d.status == 'holiday': L['holidays'] += 1
        if d.status == 'weekly_off': L['weeklyOffs'] += 1
        absent = Z if off else max(ONE - d.present_units - d.leave_units, Z)
        L['absent'] += absent
        if d.late_minutes: L['late'] += 1
        if d.exceptions: L['exceptions'] += 1
        paid = ONE if off else d.present_units + (d.leave_units if d.leave_paid else Z)
        L['paidDays'] += paid
        key = d.project.code if d.project_id else 'HO'
        L['projects'][key] = str(Decimal(L['projects'].get(key, '0')) + paid)
    for pk, L in lines.items():
        L['lopDays'] = L['absent'] + L['unpaidLeave']
        L['otPayMinutes'], L['compOffCredited'] = ot.get(pk, [0, Z])
        for k in ('present', 'absent', 'paidLeave', 'unpaidLeave', 'paidDays', 'lopDays', 'compOffCredited'): L[k] = str(L[k])
    return list(lines.values())


def _period_totals(lines):
    t = {'employees': len(lines), 'paidDays': Z, 'lopDays': Z, 'otPayHours': Z, 'exceptions': 0}
    for L in lines:
        t['paidDays'] += Decimal(L['paidDays'])
        t['lopDays'] += Decimal(L['lopDays'])
        t['otPayHours'] += Decimal(L['otPayMinutes']) / 60
        t['exceptions'] += L['exceptions']
    return {k: (str(v.quantize(Decimal('0.01'))) if isinstance(v, Decimal) else v) for k, v in t.items()}


def _period_prepare(p):
    if p.period_end >= business_date(): raise DomainError(f'{p.period_start:%b %Y} is not over yet', code='PERIOD_NOT_OVER', status=409)
    for emp in period_employees(p.entity_id, p.period_start, p.period_end): materialize(emp, p.period_start, p.period_end)
    close_stale()
    blockers = period_blockers(p)
    if blockers:
        more = f' (+{len(blockers) - 5} more)' if len(blockers) > 5 else ''
        raise DomainError(f'{len(blockers)} item(s) need resolution before freeze: ' + '; '.join(blockers[:5]) + more, code='UNRESOLVED_EXCEPTIONS', status=409)
    p.totals = _period_totals(period_lines(p))


@transaction.atomic
def period_create(user, authz, entity, month):
    start, end = month_bounds(month)
    p = AttendancePeriod(org_id=entity.org_id, entity=entity, period_start=start, period_end=end, effective_date=start, created_by=user, updated_by=user)
    acc.need(authz, p, 'create_draft')
    if end >= business_date(): raise DomainError(f'{start:%b %Y} is not over yet', code='PERIOD_NOT_OVER', status=409)
    if AttendancePeriod.objects.filter(entity=entity, period_start=start).exclude(status__in=['cancelled', 'rejected']).exists():
        raise DomainError(f'{start:%b %Y} already has a freeze record', code='DUPLICATE', status=409)
    for emp in period_employees(entity.pk, start, end): materialize(emp, start, end)
    p.totals = _period_totals(period_lines(p))
    p.document_no = next_document_no(entity, p.DOC_TYPE)
    p.save()
    return stamp(p, user, 'create', data={'month': f'{start:%Y-%m}'})


@transaction.atomic
def period_refresh(user, authz, p, version):
    p = lock(p)
    editable(user, authz, p, version)
    for emp in period_employees(p.entity_id, p.period_start, p.period_end): materialize(emp, p.period_start, p.period_end)
    p.totals = _period_totals(period_lines(p))
    return stamp(p, user, 'refresh')


@transaction.atomic
def period_transition(user, authz, p, version, action, note):
    p = lock(p)
    check_version(p, version)

    def approve(o):
        o.locked_at = o.approved_at = timezone.now()
        AttendanceDay.objects.filter(entity_id=o.entity_id, date__range=(o.period_start, o.period_end)).update(period=o)
        o.totals = _period_totals(period_lines(o))
    flow(user, authz, p, action, note, on_submit=_period_prepare, on_approve=approve, pre_approve=lambda o: None)
    return p


# ---- leave ledger --------------------------------------------------------------------------------------------------------
def _credit(emp, lt, kind, units, on, key, note='', expires=None, source='', user=None):
    try:
        with transaction.atomic():
            return LeaveLedger.objects.create(org_id=emp.org_id, entity_id=emp.entity_id, employee=emp, leave_type=lt, kind=kind, units=units, on_date=on,
                                              period_key=key, note=note, expires_on=expires, source=source, created_by=user)
    except IntegrityError:
        return None


def ensure_accruals(emp, lt, today=None):
    """Lazy, idempotent entitlement: yearly (pro-rata from joining) or monthly credits; year-end carry forward / lapse."""
    today = today or business_date()
    if not lt.tracks_balance or lt.accrual == 'none' or lt.is_comp_off or emp.date_of_joining > today: return
    first = emp.date_of_joining.year
    for year in range(max(first, today.year - 1), today.year + 1):
        if year > first and not LeaveLedger.objects.filter(employee=emp, leave_type=lt, period_key=f'ye-{year - 1}').exists():
            end = date(year - 1, 12, 31)
            bal = LeaveLedger.objects.filter(employee=emp, leave_type=lt, on_date__lte=end).aggregate(s=Sum('units'))['s'] or Z
            carry = min(max(bal, Z), lt.carry_forward_max)
            _credit(emp, lt, 'lapse', -max(bal, Z), end, f'ye-{year - 1}', 'Year-end balance closed')
            if carry: _credit(emp, lt, 'carry', carry, date(year, 1, 1), f'cf-{year}', f'Carried forward from {year - 1}')
        start_m = emp.date_of_joining.month if year == first else 1
        if lt.accrual == 'yearly':
            units = floor_half(lt.annual_quota * (13 - start_m) / 12) if year == first else lt.annual_quota
            if units: _credit(emp, lt, 'accrual', units, max(date(year, 1, 1), emp.date_of_joining), str(year), f'{lt.code} entitlement {year}')
        else:
            last_m = today.month if year == today.year else 12
            per = (lt.annual_quota / 12).quantize(Decimal('0.01'))
            for m in range(start_m, last_m + 1):
                _credit(emp, lt, 'accrual', per, max(date(year, m, 1), emp.date_of_joining), f'{year}-{m:02d}', f'{lt.code} accrual {year}-{m:02d}')


def lapse_comp_off(emp, lt, today=None):
    """Expire unused comp-off credits FIFO (oldest credit consumed first)."""
    today = today or business_date()
    credits = list(LeaveLedger.objects.filter(employee=emp, leave_type=lt, kind='credit').order_by('expires_on', 'id'))
    if not credits: return
    total = sum((c.units for c in credits), Z)
    bal = LeaveLedger.objects.filter(employee=emp, leave_type=lt).aggregate(s=Sum('units'))['s'] or Z
    used = max(total - bal, Z)  # consumed, reserved or already lapsed
    for c in credits:
        take = min(used, c.units)
        used -= take
        left = c.units - take
        if c.expires_on and c.expires_on < today and left > 0:
            _credit(emp, lt, 'lapse', -left, c.expires_on, f'lapse:{c.pk}', f'Comp-off from {c.source} expired')


def balance(emp, lt, today=None):
    if not lt.tracks_balance: return None
    ensure_accruals(emp, lt, today)
    if lt.is_comp_off: lapse_comp_off(emp, lt, today)
    return LeaveLedger.objects.filter(employee=emp, leave_type=lt).aggregate(s=Sum('units'))['s'] or Z


def balances(emp, today=None):
    out = []
    for lt in LeaveType.objects.filter(entity_id=emp.entity_id, is_active=True):
        if lt.gender and emp.gender and lt.gender != emp.gender: continue
        b = balance(emp, lt, today)
        rows = LeaveLedger.objects.filter(employee=emp, leave_type=lt)
        agg = lambda kinds: rows.filter(kind__in=kinds).aggregate(s=Sum('units'))['s'] or Z
        expiring = None
        if lt.is_comp_off:
            nxt = rows.filter(kind='credit', expires_on__gte=today or business_date()).order_by('expires_on').first()
            expiring = nxt.expires_on if nxt and b and b > 0 else None
        out.append({'leaveTypeId': str(lt.pk), 'code': lt.code, 'name': lt.name, 'paid': lt.paid, 'tracksBalance': lt.tracks_balance, 'hourly': lt.hourly,
                    'credited': str(agg(['opening', 'accrual', 'carry', 'credit', 'adjust'])), 'used': str(-agg(['consume', 'reverse'])),
                    'reserved': str(-agg(['reserve', 'release'])), 'lapsed': str(-agg(['lapse'])), 'available': str(b) if b is not None else None,
                    'nextExpiry': expiring})
    return out


@transaction.atomic
def adjust_balance(user, authz, emp, lt, units, reason, kind='adjust'):
    if not acc.can(authz, 'leave_request', 'manage', emp): raise Forbidden('Only HR can adjust leave balances')
    if not lt.tracks_balance: raise bad('This leave type has no balance', 'leaveTypeId')
    units = Decimal(units)
    if not units: raise bad('Enter the units to add or deduct', 'units')
    if not (reason or '').strip(): raise bad('Record the reason / authority', 'reason')
    e = LeaveLedger.objects.create(org_id=emp.org_id, entity_id=emp.entity_id, employee=emp, leave_type=lt, kind=kind, units=units, on_date=business_date(),
                                   note=reason.strip()[:300], created_by=user, source='HR adjustment')
    audit('leave.balance_adjusted', emp, actor=user, reason=reason, data={'type': lt.code, 'units': str(units), 'kind': kind})
    return e


# ---- leave requests ------------------------------------------------------------------------------------------------------
def _halves(d, f, t, fs, ts):
    if f == t:
        return {'full': {'AM', 'PM'}, 'first_half': {'AM'}, 'second_half': {'PM'}}[fs]
    if d == f: return {'PM'} if fs == 'second_half' else {'AM', 'PM'}
    if d == t: return {'AM'} if ts == 'first_half' else {'AM', 'PM'}
    return {'AM', 'PM'}


def leave_days(emp, lt, f, t, fs='full', ts='full'):
    days, total = [], Z
    for d in dates(f, t):
        if not employed(emp, d) and emp.status != 'draft': raise bad(f'Not on rolls on {d:%d %b %Y}', 'fromDate')
        a = assignment_on(emp, d)
        off = is_off(emp, d, a.project_id if a else None)
        units = Decimal(len(_halves(d, f, t, fs, ts))) / 2
        if off and not lt.count_holidays:
            days.append({'date': str(d), 'units': '0', 'note': off})
            continue
        days.append({'date': str(d), 'units': str(units), 'note': off or ''})
        total += units
    return days, total


def overlaps(emp, f, t, fs, ts, exclude=None):
    out = []
    for r in LeaveRequest.objects.filter(employee=emp, status__in=['in_review', 'approved'], from_date__lte=t, to_date__gte=f).exclude(pk=exclude):
        for d in dates(max(f, r.from_date), min(t, r.to_date)):
            if _halves(d, f, t, fs, ts) & _halves(d, r.from_date, r.to_date, r.from_session, r.to_session):
                out.append(r)
                break
    return out


def leave_plan(emp, lt, f, t, fs='full', ts='full', hours=None, exclude=None, today=None):
    """Calendar preview + balance outcome. outcome: ok · lop · hr · blocked."""
    today = today or business_date()
    if not f or not t: raise bad('Choose the dates', 'fromDate')
    if t < f: raise bad('To date is before from date', 'toDate')
    if fs not in SESSIONS or ts not in SESSIONS: raise bad('Choose full day or half', 'fromSession')
    if f != t and (fs == 'first_half' or ts == 'second_half'):
        raise bad('A multi-day leave can start in the second half and end in the first half only', 'fromSession')
    if (fs != 'full' or ts != 'full') and not lt.half_day_allowed: raise bad(f'{lt.name} cannot be taken as a half day', 'fromSession')
    if lt.gender and emp.gender and lt.gender != emp.gender: raise bad(f'{lt.name} is not applicable', 'leaveTypeId')
    if lt.min_service_days and (f - emp.date_of_joining).days < lt.min_service_days:
        raise bad(f'{lt.name} needs {lt.min_service_days} days of service', 'leaveTypeId')
    if f > today + timedelta(days=365): raise bad('Leave can be planned up to a year ahead', 'fromDate')
    res = {'units': '0', 'lopUnits': '0', 'shortfall': '0', 'available': None, 'outcome': 'ok', 'days': [], 'conflicts': [], 'hours': None,
           'evidenceRequired': False}
    if lt.hourly:
        if f != t: raise bad('Permission is for a single day', 'toDate')
        h = Decimal(hours or 0)
        if h <= 0 or h > 4: raise bad('Permission is 0.5 to 4 hours', 'hours')
        s, e = month_bounds(f)
        used = LeaveRequest.objects.filter(employee=emp, leave_type=lt, status__in=['in_review', 'approved'], from_date__range=(s, e)).exclude(
            pk=exclude).aggregate(s=Sum('hours'))['s'] or Z
        if lt.max_hours_per_month and used + h > lt.max_hours_per_month:
            raise DomainError(f'Permission limit {lt.max_hours_per_month} h / month — {used} h already used in {f:%b}', code='INSUFFICIENT_BALANCE', status=409)
        res.update(hours=str(h), days=[{'date': str(f), 'units': '0', 'note': f'{h} h permission'}])
    else:
        days, units = leave_days(emp, lt, f, t, fs, ts)
        if not units: raise DomainError('The chosen dates are all holidays / weekly offs', code='NOTHING_TO_APPLY', status=409)
        if lt.max_consecutive_days and units > lt.max_consecutive_days:
            raise bad(f'{lt.name} allows at most {lt.max_consecutive_days} days at a time', 'toDate')
        res.update(days=days, units=str(units))
        res['evidenceRequired'] = bool(lt.evidence_after_days is not None and units > lt.evidence_after_days)
        if lt.tracks_balance:
            avail = balance(emp, lt, today)
            res['available'] = str(avail)
            if units > avail:
                short = units - max(avail, Z)
                if lt.insufficient == 'lop': res.update(outcome='lop', lopUnits=str(short), units=str(units - short))
                elif lt.insufficient == 'hr': res.update(outcome='hr', shortfall=str(short))
                else: res['outcome'] = 'blocked'
    res['conflicts'] = [{'id': str(r.pk), 'documentNo': r.document_no, 'from': str(r.from_date), 'to': str(r.to_date), 'status': r.status}
                        for r in overlaps(emp, f, t, fs, ts, exclude)]
    return res


def _leave_fill(r, plan):
    r.units, r.lop_units, r.shortfall = Decimal(plan['units']), Decimal(plan['lopUnits']), Decimal(plan['shortfall'])
    r.hours = Decimal(plan['hours']) if plan['hours'] else None
    days, paid_left = plan['days'], r.units
    for x in days:  # earliest days are paid; any LOP excess falls on the last days
        u = Decimal(x['units'])
        x['paid'] = str(min(u, max(paid_left, Z)))
        paid_left -= u
    r.days = days


def _leave_validate(r, final=False):
    plan = leave_plan(r.employee, r.leave_type, r.from_date, r.to_date, r.from_session, r.to_session, r.hours, exclude=r.pk)
    _leave_fill(r, plan)
    if not (r.reason or '').strip(): raise bad('Record the reason', 'reason')
    if final:
        if plan['conflicts']:
            c = plan['conflicts'][0]
            raise DomainError(f'Overlaps {c["documentNo"]} ({c["from"]} – {c["to"]}, {c["status"].replace("_", " ")})', code='LEAVE_OVERLAP', status=409)
        if plan['outcome'] == 'blocked':
            raise DomainError(f'Insufficient {r.leave_type.code} balance: {plan["available"]} available, {plan["units"]} applied', code='INSUFFICIENT_BALANCE',
                              status=409)
        not_locked(r.entity_id, *[x for x in dates(r.from_date, r.to_date)])
    return plan


def _reserved(r): return LeaveLedger.objects.filter(source=r.document_no, employee=r.employee, kind__in=['reserve', 'release']).aggregate(s=Sum('units'))['s'] or Z


def _ledger(r, kind, units, note=''):
    return LeaveLedger.objects.create(org_id=r.org_id, entity_id=r.entity_id, employee=r.employee, leave_type=r.leave_type, kind=kind, units=units,
                                      on_date=r.from_date, source=r.document_no, note=note, created_by=r.updated_by)


def _sync_attendance(r, on):
    """Approved leave writes leave units into attendance days; withdrawal clears them."""
    if r.leave_type.hourly: return
    lop = LeaveType.objects.filter(entity_id=r.entity_id, code='LOP').first()
    for x in r.days:
        u = Decimal(x['units'])
        if not u: continue
        d = date.fromisoformat(x['date'])
        day = day_row(r.employee, d)
        if on:
            paid = Decimal(x.get('paid', x['units']))
            day.leave_units = min(u, ONE)
            day.leave_code = r.leave_type.code if paid >= u else (lop.code if lop else 'LOP')
            day.leave_paid = r.leave_type.paid and paid >= u
        else:
            day.leave_units, day.leave_code, day.leave_paid = Z, '', True
        recompute(day)


LEAVE_FIELDS = ['leave_type', 'from_date', 'to_date', 'from_session', 'to_session', 'hours', 'reason', 'contact']


@transaction.atomic
def leave_create(user, authz, emp, d):
    if emp.status not in LIVE: raise DomainError('Only an active employee can apply for leave', code='NOT_ACTIVE', status=409)
    r = LeaveRequest(org_id=emp.org_id, entity_id=emp.entity_id, project_id=emp.project_id, site_id=emp.site_id, employee=emp, created_by=user, updated_by=user)
    for k in LEAVE_FIELDS:
        if k in d: setattr(r, k, d[k])
    if not r.leave_type_id or r.leave_type.entity_id != emp.entity_id: raise bad('Choose the leave type', 'leaveTypeId')
    r.effective_date = r.from_date
    acc.need(authz, r, 'create_draft')
    _leave_validate(r)
    r.document_no = next_document_no(emp.entity, r.DOC_TYPE)
    r.save()
    return stamp(r, user, 'create', data={'employee': str(emp.pk), 'type': r.leave_type.code})


@transaction.atomic
def leave_update(user, authz, r, version, d):
    r = lock(r)
    editable(user, authz, r, version)
    for k in LEAVE_FIELDS:
        if k in d: setattr(r, k, d[k])
    if r.leave_type.entity_id != r.entity_id: raise bad('Choose the leave type', 'leaveTypeId')
    r.effective_date = r.from_date
    _leave_validate(r)
    return stamp(r, user, 'update')


def leave_transitions(r, authz, user):
    extra = []
    if r.status == 'approved' and not r.withdrawn_at and (r.created_by_id == user.pk or r.employee.user_id == user.pk
                                                          or acc.can(authz, 'leave_request', 'withdraw', r)) and not locked(r.entity_id, r.from_date):
        extra.append('withdraw')
    return guarded_transitions(r, authz, user, extra)


@transaction.atomic
def leave_transition(user, authz, r, version, action, note):
    r = lock(r)
    check_version(r, version)
    if action == 'withdraw':
        if 'withdraw' not in leave_transitions(r, authz, user): raise DomainError('This leave cannot be withdrawn', code='INVALID_TRANSITION', status=409)
        if not (note or '').strip(): raise DomainError('Record the reason', field_errors={'note': ['Required']})
        not_locked(r.entity_id, *list(dates(r.from_date, r.to_date)))
        if r.leave_type.tracks_balance and r.units: _ledger(r, 'reverse', r.units, 'Leave withdrawn')
        _sync_attendance(r, False)
        r.status, r.withdrawn_at = 'withdrawn', timezone.now()
        return stamp(r, user, 'withdraw', note)

    def submit(o):
        o.updated_by = user
        if o.created_by_id != user.pk and o.employee.user_id != user.pk and not acc.can(authz, 'leave_request', 'approve', o): raise Forbidden('Not permitted')
        _leave_validate(o, final=True)
        from files.models import FileObject
        lt = o.leave_type
        if lt.evidence_after_days is not None and o.units + o.lop_units > lt.evidence_after_days and not FileObject.objects.filter(
                owner_type='hr.leaverequest', owner_id=o.pk, status='complete', is_removed=False, is_current=True).exists():
            raise DomainError(f'Attach supporting evidence (e.g. medical certificate) for more than {lt.evidence_after_days} day(s) of {lt.name}',
                              code='EVIDENCE_REQUIRED', status=422)
        if lt.tracks_balance and o.units: _ledger(o, 'reserve', -o.units, 'Reserved on submission')

    def release(o, outcome):
        held = _reserved(o)
        if held < 0: _ledger(o, 'release', -held, f'Released ({outcome})')

    def approve(o):
        held = _reserved(o)
        if held < 0: _ledger(o, 'release', -held, 'Reservation converted')
        if o.leave_type.tracks_balance and o.units: _ledger(o, 'consume', -o.units, 'Approved leave')
        _sync_attendance(o, True)

    flow(user, authz, r, action, note, on_submit=submit, on_approve=approve, on_close=release,
         pre_approve=lambda o: (manager_guard(o, user, authz), not_locked(o.entity_id, *list(dates(o.from_date, o.to_date)))),
         amount=lambda o: o.shortfall)
    return r


# ---- overtime / comp-off -------------------------------------------------------------------------------------------------
def comp_off_type(entity_id): return LeaveType.objects.filter(entity_id=entity_id, is_comp_off=True, is_active=True).first()


def _ot_validate(c):
    today = business_date()
    pol = policy(c.entity_id)
    if c.work_date > today: raise bad('Overtime can be claimed only after the work is done', 'workDate')
    not_locked(c.entity_id, c.work_date)
    day = recompute(c.day)
    if day.punches.filter(Q(out_at__isnull=True) | Q(out_location='missing')).exists():
        raise DomainError('Close the attendance for this day first (missing out-punch)', code='ATTENDANCE_OPEN', status=409)
    c.eligible_minutes = day.extra_minutes
    if not c.eligible_minutes:
        raise DomainError(f'Attendance shows no time beyond the shift on {c.work_date:%d %b %Y}', code='NO_OVERTIME', status=409)
    if c.compensation not in COMPENSATION: raise bad('Choose pay, comp-off or split', 'compensation')
    if c.compensation == 'pay': c.credit_minutes = 0
    if c.compensation == 'comp_off': c.pay_minutes = 0
    if c.compensation in ('pay', 'split') and not c.pay_minutes: raise bad('Enter the minutes to pay', 'payMinutes')
    if c.compensation in ('comp_off', 'split') and not c.credit_minutes: raise bad('Enter the minutes to credit', 'creditMinutes')
    if pol.allow_pay_and_credit:
        if max(c.pay_minutes, c.credit_minutes) > c.eligible_minutes:
            raise bad(f'Only {c.eligible_minutes} min beyond the shift in attendance', 'payMinutes')
    elif c.pay_minutes + c.credit_minutes > c.eligible_minutes:
        raise DomainError(f'A single hour cannot be both paid and credited — {c.eligible_minutes} min eligible, {c.pay_minutes + c.credit_minutes} min claimed',
                          code='DOUBLE_COMPENSATION', status=409, field_errors={'payMinutes': ['Exceeds eligible minutes']})
    if c.pay_minutes > pol.ot_daily_cap_minutes:
        raise DomainError(f'Paid overtime is capped at {pol.ot_daily_cap_minutes // 60} h a day', code='OT_CAP_EXCEEDED', status=409)
    s, e = month_bounds(c.work_date)
    month = OvertimeClaim.objects.filter(employee=c.employee, status__in=['in_review', 'approved'], work_date__range=(s, e)).exclude(pk=c.pk).aggregate(
        s=Sum('pay_minutes'))['s'] or 0
    if month + c.pay_minutes > pol.ot_monthly_cap_minutes:
        raise DomainError(f'Monthly paid-overtime cap {pol.ot_monthly_cap_minutes // 60} h reached ({month // 60} h {month % 60} min already)',
                          code='OT_CAP_EXCEEDED', status=409)
    c.credit_units = Z
    c.credit_expires = None
    if c.credit_minutes:
        if not comp_off_type(c.entity_id): raise DomainError('Comp-off leave type is not configured', code='NOT_CONFIGURED', status=409)
        c.credit_units = ONE if c.credit_minutes >= pol.comp_off_full_day_minutes else HALF if c.credit_minutes >= pol.comp_off_half_day_minutes else Z
        if not c.credit_units:
            raise bad(f'Comp-off needs at least {pol.comp_off_half_day_minutes // 60} h for a half day', 'creditMinutes')
        c.credit_expires = c.work_date + timedelta(days=pol.comp_off_expiry_days)
        if c.credit_expires < today: raise DomainError('Comp-off for this date has already expired', code='EXPIRED', status=409)
    c.rate_multiplier = pol.ot_rate_multiplier
    if not (c.work_done or '').strip(): raise bad('Describe the work done (e.g. deck slab pour P4–P5)', 'workDone')


OT_FIELDS = ['compensation', 'pay_minutes', 'credit_minutes', 'work_done']


@transaction.atomic
def ot_create(user, authz, emp, d):
    wd = d.get('work_date')
    if not wd: raise bad('Choose the date', 'workDate')
    if not employed(emp, wd): raise bad('Employee was not on rolls on this date', 'workDate')
    day = day_row(emp, wd)
    c = OvertimeClaim(org_id=emp.org_id, entity_id=emp.entity_id, project_id=day.project_id, site_id=day.site_id, employee=emp, day=day, work_date=wd,
                      effective_date=wd, created_by=user, updated_by=user)
    for k in OT_FIELDS:
        if k in d: setattr(c, k, d[k])
    acc.need(authz, c, 'create_draft')
    if OvertimeClaim.objects.filter(employee=emp, work_date=wd).exclude(status__in=['cancelled', 'rejected']).exists():
        raise DomainError(f'Overtime for {wd:%d %b %Y} is already claimed', code='DUPLICATE', status=409)
    _ot_validate(c)
    c.document_no = next_document_no(emp.entity, c.DOC_TYPE)
    try:
        with transaction.atomic(): c.save()
    except IntegrityError:
        raise DomainError(f'Overtime for {wd:%d %b %Y} is already claimed', code='DUPLICATE', status=409)
    return stamp(c, user, 'create', data={'employee': str(emp.pk), 'date': str(wd)})


@transaction.atomic
def ot_update(user, authz, c, version, d):
    c = lock(c)
    editable(user, authz, c, version)
    for k in OT_FIELDS:
        if k in d: setattr(c, k, d[k])
    _ot_validate(c)
    return stamp(c, user, 'update')


@transaction.atomic
def ot_transition(user, authz, c, version, action, note):
    c = lock(c)
    check_version(c, version)

    def approve(o):
        if o.credit_units:
            lt = comp_off_type(o.entity_id)
            made = _credit(o.employee, lt, 'credit', o.credit_units, o.work_date, f'OTC:{o.pk}', f'Comp-off for {o.work_date:%d %b %Y}',
                           expires=o.credit_expires, source=o.document_no, user=user)
            if made is None: raise DomainError('Comp-off already credited for this claim', code='DUPLICATE', status=409)
        audit('overtime.approved', o.employee, actor=user, data={'claim': o.document_no, 'payMinutes': o.pay_minutes, 'credit': str(o.credit_units)})
    flow(user, authz, c, action, note, on_submit=_ot_validate, on_approve=approve, pre_approve=lambda o: (manager_guard(o, user, authz), _ot_validate(o)))
    return c


# ---- scheduled -----------------------------------------------------------------------------------------------------------
def apply_time_due(today=None):
    today = today or business_date()
    n = close_stale()
    for emp_id, lt_id in LeaveLedger.objects.filter(kind='credit', expires_on__lt=today).values_list('employee_id', 'leave_type_id').distinct():
        emp, lt = Employee.objects.get(pk=emp_id), LeaveType.objects.get(pk=lt_id)
        with transaction.atomic(): lapse_comp_off(emp, lt, today)
    return n
