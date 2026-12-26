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


class ReportIn(serializers.Serializer):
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
        return {'id': str(r.pk), 'date': r.date, 'employee': {'id': str(r.employee_id), 'code': r.employee.code, 'name': r.employee.name, 'designation': r.employee.designation},
                'manager': r.employee.supervisor.name if r.employee.supervisor_id else '', 'project': f'{r.project.code} · {r.project.name}' if r.project_id else '',
                'projectId': str(r.project_id) if r.project_id else None, 'workDone': r.work_done, 'hours': str(r.hours) if r.hours is not None else None,
                'blockers': r.blockers, 'planNext': r.plan_next, 'status': r.status, 'late': r.late, 'submittedAt': r.submitted_at,
                'rating': r.rating, 'managerRemark': r.manager_remark, 'reviewedBy': r.reviewed_by.get_full_name() or r.reviewed_by.username if r.reviewed_by_id else '',
                'reviewedAt': r.reviewed_at, 'version': r.version, 'mine': own,
                'can': {'edit': own and r.status == 'submitted', 'review': self.may_review(r)}}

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
        elif q.get('status') == 'reviewed': qs = qs.filter(status='reviewed')
        if q.get('search'): qs = qs.filter(Q(work_done__icontains=q['search']) | Q(employee__first_name__icontains=q['search']) | Q(employee__code__icontains=q['search']))
        today = business_date()
        others = self.visible().exclude(employee__user=request.user)
        return Response({'items': [self.out(r) for r in qs.order_by('-date', 'employee__code')[:1000]], 'scope': scope,
                         'me': {'id': str(self.me.pk), 'name': self.me.name, 'manager': self.me.supervisor.name if self.me.supervisor_id else '',
                                'projectId': str(self.me.project_id) if self.me.project_id else None} if self.me else None,
                         'today': today, 'todayDone': bool(self.me and WorkReport.objects.filter(employee=self.me, date=today).exists()),
                         'counts': {'pendingReview': others.filter(status='submitted').count(), 'teamSize': len(self.team),
                                    'teamToday': others.filter(date=today).count()},
                         'can': {'submit': bool(self.me), 'team': bool(self.team or self.viewall), 'hr': bool(self.hr), 'all': bool(self.viewall)}})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk)))

    @idempotent
    @transaction.atomic
    def create(self, request):
        if not self.me: raise Forbidden('Only employees with an employee record can write a work report', code='FORBIDDEN')
        s = ReportIn(data=request.data); s.is_valid(raise_exception=True); v = s.validated_data
        if not (v.get('workDone') or '').strip(): raise DomainError('Write what you did today', field_errors={'workDone': ['Required']})
        d = self._date(v.get('date'))
        project = self.me.project_id
        if v.get('projectId'): project = v['projectId']
        try:
            with transaction.atomic():
                r = WorkReport.objects.create(org=request.user.org, entity_id=self.me.entity_id, employee=self.me, date=d, project_id=project,
                                              work_done=v['workDone'].strip(), hours=v.get('hours'), blockers=v.get('blockers', '').strip(),
                                              plan_next=v.get('planNext', '').strip(), submitted_by=request.user, late=d < business_date())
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
        if r.status != 'submitted': raise DomainError('This report is already rated by your manager', code='INVALID_TRANSITION', status=409)
        s = ReportIn(data=request.data); s.is_valid(raise_exception=True); v = s.validated_data
        r = WorkReport.objects.select_for_update().get(pk=r.pk)
        check_version(r, v.get('expectedVersion'))
        if 'workDone' in v:
            if not v['workDone'].strip(): raise DomainError('Write what you did', field_errors={'workDone': ['Required']})
            r.work_done = v['workDone'].strip()
        for k, f in (('hours', 'hours'), ('blockers', 'blockers'), ('planNext', 'plan_next'), ('projectId', 'project_id')):
            if k in v: setattr(r, f, v[k].strip() if isinstance(v[k], str) else v[k])
        r.version += 1; r.save()
        audit('work_report.edit', r, actor=request.user, object_type='hr.workreport', object_id=str(r.pk), org_id=r.org_id)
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
        r.rating, r.manager_remark = rating, str(request.data.get('remark') or '').strip()[:1000]
        r.status, r.reviewed_by, r.reviewed_at, r.version = 'reviewed', request.user, timezone.now(), r.version + 1
        r.save()
        audit('work_report.review', r, actor=request.user, object_type='hr.workreport', object_id=str(r.pk), org_id=r.org_id, data={'rating': rating})
        if r.employee.user_id:
            from notify.services import _add
            _add(r.employee.user, f'eod-rated:{r.pk}:{r.version}', 'system', f'Work report {r.date:%d %b} rated {rating}/5',
                 r.manager_remark[:200], f'/work-report?open={r.pk}')
        return Response(self.out(self._get(r.pk)))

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
