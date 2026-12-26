"""⭐ HR-20 End-of-day work reports.

Who: every employee with a login writes their own report (one per day; today or up to 7 days back — older days are closed).
The reporting manager is Employee.supervisor; a manager sees and rates reports of everyone below them in the chain. HR (holders
of the review-cycle approve right — HR admin) sees all reports of their companies and the year summary used in appraisals.
Nobody else sees them (records outside your view are 404). An employee can edit a report until it is rated."""
import datetime as dt
from collections import defaultdict
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.models import LegalEntity
from core.services import DomainError, Forbidden, audit, business_date, check_version
from iam.authz import Authz
from .models import Employee
from .workreport_models import WorkReport

LIVE = ('active', 'notice')
BACK_DAYS = 7


def my_employee(user):
    return Employee.objects.filter(user=user, org=user.org, status__in=LIVE).select_related('project', 'supervisor').order_by('-created_at').first()


def team_ids(user):
    """Employees below the user in the reporting chain (direct and indirect, up to 6 levels)."""
    mine = list(Employee.objects.filter(user=user, org=user.org, status__in=LIVE).values_list('pk', flat=True))
    out, level = set(), set(mine)
    for _ in range(6):
        level = set(Employee.objects.filter(supervisor_id__in=level).exclude(status__in=['cancelled', 'rejected']).exclude(pk__in=out | set(mine)).values_list('pk', flat=True))
        if not level: break
        out |= level
    return out


def hr_entities(authz):
    return {g.entity_id for g in authz.grantables if authz.check('review_cycle', 'approve', entity_id=g.entity_id).allowed}


VIEW_ALL_ROLES = {'MANAGEMENT_VIEWER', 'AUDITOR', 'SUPER_ADMIN'}


def view_entities(authz):
    """Management / auditor / super admin see every report and summary of their companies (read only)."""
    return {g.entity_id for g in authz.grantables if g.role in VIEW_ALL_ROLES} | hr_entities(authz)


def working_days(entity_id, d0, d1):
    """Mon–Sat minus company holidays in [d0, d1]."""
    from .time_models import Holiday
    if d1 < d0: return set()
    hol = set(Holiday.objects.filter(entity_id=entity_id, date__range=(d0, d1)).values_list('date', flat=True))
    return {d0 + dt.timedelta(days=i) for i in range((d1 - d0).days + 1) if (d0 + dt.timedelta(days=i)).weekday() < 6 and d0 + dt.timedelta(days=i) not in hol}


def summary(employees, d0, d1, months=False):
    """Per employee: working days, reports written, on time, rated, average rating, hours (+ month-wise for one person)."""
    today = business_date()
    reps = defaultdict(list)
    for r in WorkReport.objects.filter(employee__in=[e.pk for e in employees], date__range=(d0, d1)).only('employee_id', 'date', 'late', 'rating', 'hours', 'manager_remark', 'status'):
        reps[r.employee_id].append(r)
    out = []
    for e in employees:
        lo, hi = max(d0, e.date_of_joining or d0), min(d1, e.exit_date or d1, today)
        days = working_days(e.entity_id, lo, hi)
        rs = reps.get(e.pk, [])
        rated = [r.rating for r in rs if r.rating]
        row = {'employee': {'id': str(e.pk), 'code': e.code, 'name': e.name, 'designation': e.designation, 'department': e.department},
               'manager': e.supervisor.name if e.supervisor_id else '', 'workingDays': len(days), 'submitted': len(rs),
               'onTime': sum(1 for r in rs if not r.late), 'missed': len(days - {r.date for r in rs}), 'rated': len(rated),
               'avgRating': round(sum(rated) / len(rated), 2) if rated else None,
               'ratings': {str(k): rated.count(k) for k in range(1, 6)},
               'hours': str(sum((r.hours or Decimal(0)) for r in rs)),
               'submittedPct': round(100 * len({r.date for r in rs} & days) / len(days)) if days else None}
        if months:
            by = defaultdict(list)
            for r in rs: by[r.date.strftime('%Y-%m')].append(r)
            row['months'] = [{'month': m, 'submitted': len(v), 'avgRating': round(sum(x.rating for x in v if x.rating) / max(1, sum(1 for x in v if x.rating)), 2) if any(x.rating for x in v) else None}
                             for m, v in sorted(by.items())]
            row['remarks'] = [{'date': r.date, 'rating': r.rating, 'remark': r.manager_remark} for r in sorted(rs, key=lambda x: x.date, reverse=True) if r.manager_remark][:30]
        out.append(row)
    return out


class LineIn(serializers.Serializer):
    activity = serializers.CharField(max_length=500, allow_blank=True)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    hours = serializers.DecimalField(max_digits=4, decimal_places=1, min_value=Decimal('0'), max_value=Decimal('24'), required=False, allow_null=True)
    qty = serializers.DecimalField(max_digits=14, decimal_places=3, required=False, allow_null=True)
    unit = serializers.CharField(max_length=20, required=False, allow_blank=True)
    taskId = serializers.UUIDField(required=False, allow_null=True)


def clean_lines(user, raw):
    """Keep only lines with an activity; projects / sites / tasks must be the company's own (tasks: ones the person can see)."""
    from core.models import Project, Site
    from worktasks.models import WorkTask
    from worktasks.services import visible_q
    rows = [x for x in (raw or []) if str(x.get('activity') or '').strip()][:20]
    pids = {str(x['projectId']) for x in rows if x.get('projectId')}
    sids = {str(x['siteId']) for x in rows if x.get('siteId')}
    tids = {str(x['taskId']) for x in rows if x.get('taskId')}
    projects = {str(p.pk): p for p in Project.objects.filter(pk__in=pids, org=user.org)}
    sites = {str(x.pk): x for x in Site.objects.filter(pk__in=sids, project__org=user.org)}
    tasks = {str(t.pk): t for t in WorkTask.objects.filter(visible_q(user)).filter(pk__in=tids)}
    if len(projects) != len(pids) or len(sites) != len(sids) or len(tasks) != len(tids): raise DomainError('A project, site or task in the lines is not valid', field_errors={'lines': ['invalid']})
    out = []
    for x in rows:
        p, st, t = projects.get(str(x.get('projectId'))), sites.get(str(x.get('siteId'))), tasks.get(str(x.get('taskId')))
        if st and p and st.project_id != p.pk: raise DomainError('Each site must be inside its project', field_errors={'lines': ['site']})
        if st and not p: p = st.project
        out.append({'activity': str(x['activity']).strip()[:500], 'projectId': str(p.pk) if p else None, 'project': p.code if p else '', 'siteId': str(st.pk) if st else None,
                    'site': st.name if st else '', 'hours': str(x['hours']) if x.get('hours') is not None else None, 'qty': str(x['qty']) if x.get('qty') is not None else None,
                    'unit': str(x.get('unit') or '')[:20], 'taskId': str(t.pk) if t else None, 'task': t.document_no if t else ''})
    return out


def _from_lines(lines):
    text = '\n'.join(f"• {l['activity']}" + (f" ({l['project']}{' / ' + l['site'] if l['site'] else ''})" if l['project'] else '') + (f" — {l['qty']} {l['unit']}".rstrip() if l['qty'] else '') for l in lines)
    hrs = [Decimal(l['hours']) for l in lines if l['hours'] is not None]
    return text[:4000], (min(sum(hrs), Decimal('24')) if hrs else None), (lines[0]['projectId'] if lines and lines[0]['projectId'] else None)


def attendance(employee_ids, d0, d1):
    """(employee, date) → (status, worked hours) from the attendance register."""
    from .time_models import AttendanceDay
    return {(a.employee_id, a.date): (a.status, round(a.worked_minutes / 60, 1)) for a in AttendanceDay.objects.filter(employee_id__in=employee_ids, date__range=(d0, d1)).only('employee_id', 'date', 'status', 'worked_minutes')}


def on_leave(employee_ids, d):
    from .time_models import LeaveRequest
    return set(LeaveRequest.objects.filter(employee_id__in=employee_ids, status='approved', from_date__lte=d, to_date__gte=d).values_list('employee_id', flat=True))


class ReportIn(serializers.Serializer):
    lines = LineIn(many=True, required=False)
    date = serializers.DateField(required=False)
    workDone = serializers.CharField(max_length=4000, required=False)
    hours = serializers.DecimalField(max_digits=4, decimal_places=1, min_value=Decimal('0'), max_value=Decimal('24'), required=False, allow_null=True)
    blockers = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    planNext = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)


class WorkReportViewSet(viewsets.ViewSet):
    def initial(self, request, *a, **kw):
        super().initial(request, *a, **kw)
        if getattr(request.user, 'party_id', None): raise Http404
        self.authz = Authz(request.user)
        self.me = my_employee(request.user)
        self.team = team_ids(request.user)
        self.hr = hr_entities(self.authz)
        self.viewall = view_entities(self.authz)

    def visible(self):
        u = self.request.user
        q = Q(employee__user=u)
        if self.team: q |= Q(employee_id__in=self.team)
        if self.viewall: q |= Q(entity_id__in=self.viewall)
        return WorkReport.objects.filter(org=u.org).filter(q).select_related('employee', 'employee__supervisor', 'project', 'reviewed_by')

    def may_review(self, r):
        if r.employee.user_id == self.request.user.pk: return False
        return r.employee_id in self.team or r.entity_id in self.hr

    def out(self, r):
        own = r.employee.user_id == self.request.user.pk
        att = getattr(r, '_att', None)
        if att is None: att = attendance([r.employee_id], r.date, r.date).get((r.employee_id, r.date))
        leave = getattr(r, '_leave', None)
        if leave is None: leave = r.employee_id in on_leave([r.employee_id], r.date)
        flags = []
        if leave: flags.append('on_leave')
        if att and att[0] == 'absent': flags.append('absent')
        if att and r.hours is not None and att[1] and float(r.hours) > att[1] + 1: flags.append('hours_over_attendance')
        return {'lines': r.lines, 'returnNote': r.return_note, 'attendance': {'status': att[0], 'hours': att[1]} if att else None, 'flags': flags,
                'id': str(r.pk), 'date': r.date, 'employee': {'id': str(r.employee_id), 'code': r.employee.code, 'name': r.employee.name, 'designation': r.employee.designation},
                'manager': r.employee.supervisor.name if r.employee.supervisor_id else '', 'project': f'{r.project.code} · {r.project.name}' if r.project_id else '',
                'projectId': str(r.project_id) if r.project_id else None, 'workDone': r.work_done, 'hours': str(r.hours) if r.hours is not None else None,
                'blockers': r.blockers, 'planNext': r.plan_next, 'status': r.status, 'late': r.late, 'submittedAt': r.submitted_at,
                'rating': r.rating, 'managerRemark': r.manager_remark, 'reviewedBy': r.reviewed_by.get_full_name() or r.reviewed_by.username if r.reviewed_by_id else '',
                'reviewedAt': r.reviewed_at, 'version': r.version, 'mine': own,
                'entityId': str(r.entity_id),
                'can': {'edit': own and r.status in ('submitted', 'returned'), 'review': self.may_review(r) and r.status == 'submitted',
                        'rerate': self.may_review(r) and r.status == 'reviewed', 'return': self.may_review(r) and r.status == 'submitted'}}

    def _get(self, pk):
        try: r = self.visible().filter(pk=pk).first()
        except (ValueError, TypeError): r = None
        if not r: raise Http404
        return r

    def _date(self, d):
        today = business_date()
        d = d or today
        if d > today: raise DomainError('A work report cannot be for a future day', field_errors={'date': ['Future date']})
        if (today - d).days > BACK_DAYS: raise DomainError(f'Reports older than {BACK_DAYS} days are closed', field_errors={'date': ['Too old']})
        return d

    def list(self, request):
        q = request.query_params
        qs = self.visible()
        scope = q.get('scope') or ('team' if (self.team or self.viewall) and not self.me else 'mine')
        if scope == 'mine': qs = qs.filter(employee__user=request.user)
        elif scope == 'team': qs = qs.filter(employee_id__in=self.team) if not self.viewall or q.get('direct') else qs.exclude(employee__user=request.user)
        if q.get('employee'): qs = qs.filter(employee_id=q['employee'])
        if q.get('from'): qs = qs.filter(date__gte=q['from'])
        if q.get('to'): qs = qs.filter(date__lte=q['to'])
        if q.get('status') == 'pending': qs = qs.filter(status='submitted')
        elif q.get('status') == 'returned': qs = qs.filter(status='returned')
        elif q.get('status') == 'reviewed': qs = qs.filter(status='reviewed')
        if q.get('search'): qs = qs.filter(Q(work_done__icontains=q['search']) | Q(employee__first_name__icontains=q['search']) | Q(employee__code__icontains=q['search']))
        today = business_date()
        others = self.visible().exclude(employee__user=request.user)
        rows = list(qs.order_by('-date', 'employee__code')[:1000])
        if rows:
            att = attendance({r.employee_id for r in rows}, min(r.date for r in rows), max(r.date for r in rows))
            from .time_models import LeaveRequest
            lv = list(LeaveRequest.objects.filter(employee_id__in={r.employee_id for r in rows}, status='approved', to_date__gte=min(r.date for r in rows), from_date__lte=max(r.date for r in rows)).values_list('employee_id', 'from_date', 'to_date'))
            for r in rows:
                r._att = att.get((r.employee_id, r.date))
                r._leave = any(e == r.employee_id and a <= r.date <= b for e, a, b in lv)
        return Response({'items': [self.out(r) for r in rows], 'scope': scope,
                         'me': {'id': str(self.me.pk), 'name': self.me.name, 'manager': self.me.supervisor.name if self.me.supervisor_id else '',
                                'projectId': str(self.me.project_id) if self.me.project_id else None} if self.me else None,
                         'today': today, 'todayDone': bool(self.me and WorkReport.objects.filter(employee=self.me, date=today).exists()),
                         'counts': {'pendingReview': others.filter(status='submitted').count(), 'teamSize': len(self.team), 'returned': qs.model.objects.filter(employee=self.me, status='returned').count() if self.me else 0,
                                    'teamToday': others.filter(date=today).count()},
                         'can': {'submit': bool(self.me), 'team': bool(self.team or self.viewall), 'hr': bool(self.hr), 'all': bool(self.viewall)}})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk)))

    @idempotent
    @transaction.atomic
    def create(self, request):
        if not self.me: raise Forbidden('Only employees with an employee record can write a work report', code='FORBIDDEN')
        s = ReportIn(data=request.data); s.is_valid(raise_exception=True); v = s.validated_data
        lines = clean_lines(request.user, v.get('lines'))
        if lines and not (v.get('workDone') or '').strip():
            v['workDone'], hrs, lp = _from_lines(lines)
            v.setdefault('hours', hrs)
            if lp and not v.get('projectId'): v['projectId'] = lp
        if not (v.get('workDone') or '').strip(): raise DomainError('Write what you did today', field_errors={'workDone': ['Required']})
        d = self._date(v.get('date'))
        project = self.me.project_id
        if v.get('projectId'): project = v['projectId']
        try:
            with transaction.atomic():
                r = WorkReport.objects.create(org=request.user.org, entity_id=self.me.entity_id, employee=self.me, date=d, project_id=project,
                                              work_done=v['workDone'].strip(), hours=v.get('hours'), blockers=v.get('blockers', '').strip(),
                                              plan_next=v.get('planNext', '').strip(), submitted_by=request.user, late=d < business_date(), lines=lines)
        except IntegrityError:
            raise DomainError('You already sent a report for this day — open it to edit', code='DUPLICATE', status=409, field_errors={'date': ['Already submitted']})
        audit('work_report.submit', r, actor=request.user, object_type='hr.workreport', object_id=str(r.pk), org_id=r.org_id, data={'date': str(d)})
        self._tell_manager(r)
        return Response(self.out(self._get(r.pk)), status=201)

    def _tell_manager(self, r):
        sup = r.employee.supervisor
        if sup and sup.user_id:
            from notify.services import _add
            _add(sup.user, f'eod-in:{r.pk}', 'system', f'Work report from {r.employee.name} · {r.date:%d %b}', r.work_done[:200], f'/work-report?open={r.pk}')

    @transaction.atomic
    def partial_update(self, request, pk=None):
        r = self._get(pk)
        if r.employee.user_id != request.user.pk: raise Forbidden('Only the employee edits their own report', code='FORBIDDEN')
        if r.status not in ('submitted', 'returned'): raise DomainError('This report is already rated by your manager', code='INVALID_TRANSITION', status=409)
        s = ReportIn(data=request.data); s.is_valid(raise_exception=True); v = s.validated_data
        r = WorkReport.objects.select_for_update().get(pk=r.pk)
        check_version(r, v.get('expectedVersion'))
        if 'lines' in v:
            r.lines = clean_lines(request.user, v['lines'])
            if r.lines and 'workDone' not in v:
                v['workDone'], hrs, lp = _from_lines(r.lines)
                v.setdefault('hours', hrs)
        resubmit = r.status == 'returned'
        if resubmit: r.status = 'submitted'
        if 'workDone' in v:
            if not v['workDone'].strip(): raise DomainError('Write what you did', field_errors={'workDone': ['Required']})
            r.work_done = v['workDone'].strip()
        for k, f in (('hours', 'hours'), ('blockers', 'blockers'), ('planNext', 'plan_next'), ('projectId', 'project_id')):
            if k in v: setattr(r, f, v[k].strip() if isinstance(v[k], str) else v[k])
        r.version += 1; r.save()
        audit('work_report.edit', r, actor=request.user, object_type='hr.workreport', object_id=str(r.pk), org_id=r.org_id, data={'resubmitted': resubmit})
        if resubmit:
            sup = r.employee.supervisor
            if sup and sup.user_id:
                from notify.services import _add
                _add(sup.user, f'eod-re:{r.pk}:{r.version}', 'system', f'Corrected work report from {r.employee.name} · {r.date:%d %b}', r.work_done[:200], f'/work-report?open={r.pk}')
        return Response(self.out(self._get(r.pk)))

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def review(self, request, pk=None):
        r = self._get(pk)
        if not self.may_review(r): raise Forbidden('Only the reporting manager or HR rates this report', code='FORBIDDEN')
        try: rating = int(request.data.get('rating'))
        except (TypeError, ValueError): rating = 0
        if not 1 <= rating <= 5: raise DomainError('Give a rating from 1 to 5', field_errors={'rating': ['1 to 5']})
        r = WorkReport.objects.select_for_update().get(pk=r.pk)
        check_version(r, request.data.get('expectedVersion'))
        if r.status == 'returned': raise DomainError('Sent back for correction — wait for the corrected report', code='INVALID_TRANSITION', status=409)
        r.rating, r.manager_remark = rating, str(request.data.get('remark') or '').strip()[:1000]
        r.status, r.reviewed_by, r.reviewed_at, r.version = 'reviewed', request.user, timezone.now(), r.version + 1
        r.save()
        audit('work_report.review', r, actor=request.user, object_type='hr.workreport', object_id=str(r.pk), org_id=r.org_id, data={'rating': rating})
        if r.employee.user_id:
            from notify.services import _add
            _add(r.employee.user, f'eod-rated:{r.pk}:{r.version}', 'system', f'Work report {r.date:%d %b} rated {rating}/5',
                 r.manager_remark[:200], f'/work-report?open={r.pk}')
        return Response(self.out(self._get(r.pk)))

    @action(detail=True, methods=['post'], url_path='return')
    @transaction.atomic
    def send_back(self, request, pk=None):
        """Manager / HR sends the report back with what is missing; the employee corrects and it comes back for review."""
        r = self._get(pk)
        if not self.may_review(r): raise Forbidden('Only the reporting manager or HR can send it back', code='FORBIDDEN')
        note = str(request.data.get('note') or '').strip()
        if not note: raise DomainError('Write what needs correcting', field_errors={'note': ['Required']})
        r = WorkReport.objects.select_for_update().get(pk=r.pk)
        check_version(r, request.data.get('expectedVersion'))
        if r.status != 'submitted': raise DomainError('Only a report waiting for review can be sent back', code='INVALID_TRANSITION', status=409)
        r.status, r.return_note, r.version = 'returned', note[:1000], r.version + 1
        r.save()
        audit('work_report.return', r, actor=request.user, reason=note[:300], object_type='hr.workreport', object_id=str(r.pk), org_id=r.org_id)
        if r.employee.user_id:
            from notify.services import _add
            _add(r.employee.user, f'eod-ret:{r.pk}:{r.version}', 'reminder', f'Correct your work report of {r.date:%d %b}', note[:200], f'/work-report?open={r.pk}', 'warning')
        return Response(self.out(self._get(r.pk)))

    @action(detail=False, methods=['post'], url_path='bulk-review')
    @transaction.atomic
    def bulk_review(self, request):
        """Rate many waiting reports at once (same rating + remark)."""
        try: rating = int(request.data.get('rating'))
        except (TypeError, ValueError): rating = 0
        if not 1 <= rating <= 5: raise DomainError('Give a rating from 1 to 5', field_errors={'rating': ['1 to 5']})
        ids = [str(x) for x in (request.data.get('ids') or [])][:200]
        if not ids: raise DomainError('Choose reports', field_errors={'ids': ['Required']})
        remark = str(request.data.get('remark') or '').strip()[:1000]
        from notify.services import _add
        done = 0
        for r in self.visible().select_for_update(of=('self',)).filter(pk__in=ids, status='submitted'):
            if not self.may_review(r): continue
            r.rating, r.manager_remark, r.status, r.reviewed_by, r.reviewed_at, r.version = rating, remark, 'reviewed', request.user, timezone.now(), r.version + 1
            r.save()
            audit('work_report.review', r, actor=request.user, object_type='hr.workreport', object_id=str(r.pk), org_id=r.org_id, data={'rating': rating, 'bulk': True})
            if r.employee.user_id:
                _add(r.employee.user, f'eod-rated:{r.pk}:{r.version}', 'system', f'Work report {r.date:%d %b} rated {rating}/5', remark[:200], f'/work-report?open={r.pk}')
            done += 1
        return Response({'reviewed': done})

    @action(detail=False, methods=['get'])
    def missing(self, request):
        """Who in my team (or company, for HR / management) has not written the day's report — with attendance and leave."""
        try: d = dt.date.fromisoformat(request.query_params.get('date')) if request.query_params.get('date') else business_date()
        except ValueError: raise DomainError('Use dates like 2026-04-01')
        from .time_models import Holiday
        vis = Q(pk__in=self.team)
        if self.viewall: vis |= Q(entity_id__in=self.viewall)
        if not (self.team or self.viewall): return Response({'date': d, 'items': []})
        emps = list(Employee.objects.filter(org=request.user.org, status__in=LIVE, user__isnull=False, date_of_joining__lte=d).filter(vis).select_related('supervisor').order_by('code')[:2000])
        done = set(WorkReport.objects.filter(date=d, employee__in=[e.pk for e in emps]).values_list('employee_id', flat=True))
        hol = set(Holiday.objects.filter(date=d, project__isnull=True).values_list('entity_id', flat=True))
        leave = on_leave([e.pk for e in emps], d)
        att = attendance([e.pk for e in emps], d, d)
        items = []
        for e in emps:
            if e.pk in done or e.pk == getattr(self.me, 'pk', None): continue
            a = att.get((e.pk, d))
            items.append({'employee': {'id': str(e.pk), 'code': e.code, 'name': e.name, 'designation': e.designation}, 'manager': e.supervisor.name if e.supervisor_id else '',
                          'onLeave': e.pk in leave, 'holiday': e.entity_id in hol or d.weekday() == 6, 'attendance': a[0] if a else None, 'workedHours': a[1] if a else None})
        items.sort(key=lambda x: (x['onLeave'] or x['holiday'], x['attendance'] != 'present', x['employee']['code']))
        return Response({'date': d, 'items': items, 'submitted': len(done), 'total': len(emps)})

    @action(detail=False, methods=['get'], url_path='today-tasks')
    def today_tasks(self, request):
        """Lines to pre-fill from the day's Work Task updates (progress, done) so nothing is typed twice."""
        try: d = dt.date.fromisoformat(request.query_params.get('date')) if request.query_params.get('date') else business_date()
        except ValueError: raise DomainError('Use dates like 2026-04-01')
        from notify.services import ist
        from worktasks.models import WorkTaskUpdate
        out, seen = [], set()
        ups = WorkTaskUpdate.objects.filter(by=request.user, kind__in=['progress', 'done', 'started', 'comment'], task__assignee=request.user).select_related('task', 'task__project').order_by('-at')[:200]
        for u in ups:
            if ist(u.at).date() != d or u.task_id in seen: continue
            seen.add(u.task_id)
            t = u.task
            act = t.title + (f' — {u.note}' if u.note else '') + (' (done)' if t.status in ('done', 'closed') else f' ({t.progress}%)' if t.progress else '')
            out.append({'activity': act[:500], 'projectId': str(t.project_id) if t.project_id else None, 'taskId': str(t.pk), 'task': t.document_no})
        return Response({'date': d, 'items': out})

    @action(detail=False, methods=['get'])
    def summary(self, request):
        """Appraisal view: per employee for a period (default this financial year). HR: everyone in their companies; managers: their team;
        employees: themselves. ?employee= gives month-wise + manager remarks. ?export=csv."""
        q, today = request.query_params, business_date()
        fy = dt.date(today.year if today.month >= 4 else today.year - 1, 4, 1)
        try:
            d0 = dt.date.fromisoformat(q['from']) if q.get('from') else fy
            d1 = dt.date.fromisoformat(q['to']) if q.get('to') else min(dt.date(fy.year + 1, 3, 31), today)
        except ValueError: raise DomainError('Use dates like 2026-04-01')
        if d1 < d0 or (d1 - d0).days > 731: raise DomainError('Choose a period up to two years')
        emps = Employee.objects.filter(org=request.user.org, status__in=LIVE + ('separated',)).select_related('supervisor')
        vis = Q(user=request.user)
        if self.team: vis |= Q(pk__in=self.team)
        if self.viewall: vis |= Q(entity_id__in=self.viewall)
        emps = emps.filter(vis)
        if q.get('employee'): emps = emps.filter(pk=q['employee'])
        else: emps = emps.filter(status__in=LIVE)
        emps = list(emps.order_by('code')[:2000])
        if q.get('employee') and not emps: raise Http404
        rows = summary(emps, d0, d1, months=bool(q.get('employee')))
        if q.get('export') == 'csv':
            from sales.api import csv_response
            return csv_response(f'work-report-summary-{d0}-{d1}', ['Code', 'Employee', 'Designation', 'Reporting manager', 'Working days', 'Reports', 'On time', 'Missed',
                                                                    'Rated', 'Average rating', 'Hours', 'Submitted %'],
                                [[x['employee']['code'], x['employee']['name'], x['employee']['designation'], x['manager'], x['workingDays'], x['submitted'], x['onTime'],
                                  x['missed'], x['rated'], x['avgRating'] if x['avgRating'] is not None else '', x['hours'], x['submittedPct'] if x['submittedPct'] is not None else ''] for x in rows])
        return Response({'from': d0, 'to': d1, 'items': rows})


def manager_reminders(now=None):
    """From 10 am IST, Mon–Sat: reporting managers with reports waiting more than a day get one nudge a day."""
    from notify.services import _add, ist
    local = ist(now or timezone.now())
    if local.hour < 10 or local.weekday() == 6: return 0
    today, sent = local.date(), 0
    waiting = defaultdict(int)
    for sup_user in WorkReport.objects.filter(status='submitted', date__lt=today - dt.timedelta(days=0), submitted_at__lt=timezone.now() - dt.timedelta(hours=24),
                                              employee__supervisor__user__isnull=False).values_list('employee__supervisor__user', flat=True):
        waiting[sup_user] += 1
    from iam.models import User
    for u in User.objects.filter(pk__in=list(waiting), is_active=True):
        if _add(u, f'eod-review:{u.pk}:{today}', 'reminder', f'{waiting[u.pk]} work report{"s" if waiting[u.pk] > 1 else ""} waiting for your rating',
                'Rate them or send back with a note — open My team.', '/work-report?scope=team&status=pending', 'warning'): sent += 1
    return sent


def send_reminders(now=None):
    """From 6 pm IST, Mon–Sat: employees with a login who have not written today's report get one reminder (not on a holiday or approved leave)."""
    from notify.services import _add, ist
    from .time_models import Holiday, LeaveRequest
    local = ist(now or timezone.now())
    if local.hour < 18 or local.weekday() == 6: return 0
    today, sent = local.date(), 0
    done = set(WorkReport.objects.filter(date=today).values_list('employee_id', flat=True))
    hol = set(Holiday.objects.filter(date=today).values_list('entity_id', flat=True))
    leave = set(LeaveRequest.objects.filter(status='approved', from_date__lte=today, to_date__gte=today).values_list('employee_id', flat=True))
    for e in Employee.objects.filter(status__in=LIVE, user__isnull=False, user__is_active=True, date_of_joining__lte=today).select_related('user'):
        if e.pk in done or e.pk in leave or e.entity_id in hol: continue
        if _add(e.user, f'eod-remind:{e.pk}:{today}', 'reminder', "Submit today's work report", 'Two lines on what you did today — your manager reviews it.', '/work-report'): sent += 1
    return sent
