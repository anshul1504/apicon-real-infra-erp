"""HR-15 MIS and HR-16 role dashboard.

MIS: headcount (opening / closing / joiners / leavers), attrition with its denominator, attendance and leave utilisation,
overtime and — only for roles holding `hr_mis.view_payroll` — payroll totals from posted runs. Every figure carries the
snapshot time and its denominator; breakdown rows with fewer than MIN_GROUP people never show payroll (restricted
aggregation, so an individual salary cannot be derived from a small group). Employees hold no MIS grant at all.
Dashboard: always the signed-in user's own records (attendance, leave balances, requests, slips, cover, review); HR / managers
additionally get their approval queue and exception widgets in their scope.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.http import Http404
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.scoped import ScopedViewSetMixin
from core.models import LegalEntity
from core.services import DomainError, Forbidden, business_date
from . import access as acc
from .models import Employee, DEPARTMENTS

Z = Decimal('0')
MIN_GROUP = 3
HEAD_STATUSES = ('active', 'notice', 'separated')


def _month(s):
    try: y, m = (int(x) for x in str(s).split('-')[:2]); return date(y, m, 1)
    except (TypeError, ValueError): raise DomainError('Use month YYYY-MM', field_errors={'month': ['Invalid']})


def _end(m): return (m.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def months(a, b):
    out, cur = [], a
    while cur <= b and len(out) < 24:
        out.append(cur); cur = _end(cur) + timedelta(days=1)
    return out


def pct(n, d): return f'{(Decimal(n) * 100 / Decimal(d)).quantize(Decimal("0.1"))}' if d else None


def staff_q(authz, entity_id):
    return Q(entity_id=entity_id) & authz.scope_q('hr_mis', 'view', owner_field='id')


def _head(qs, on):
    return qs.filter(date_of_joining__lte=on).exclude(exit_date__lt=on).exclude(status__in=['draft', 'in_review', 'returned', 'rejected', 'cancelled'])


def mis(user, authz, entity, start, end, project=None, department=None, by='department'):
    if not authz.check('hr_mis', 'view', entity_id=entity.pk).allowed: raise Forbidden('HR MIS is for HR managers and management')
    pay_ok = authz.check('hr_mis', 'view_payroll', entity_id=entity.pk).allowed
    base = Employee.objects.filter(org=user.org).filter(staff_q(authz, entity.pk))
    if project == 'HO': base = base.filter(project__isnull=True)
    elif project: base = base.filter(project_id=project)
    if department: base = base.filter(department=department)
    ids = list(base.values_list('pk', flat=True))
    from .time_models import AttendanceDay, LeaveRequest, OvertimeClaim
    from .payroll_models import PayrollLine
    rows = []
    for m in months(start, end):
        e = _end(m)
        opening, closing = _head(base, m - timedelta(days=1)).count(), _head(base, e).count()
        joiners = base.filter(date_of_joining__range=(m, e)).count()
        leavers = base.filter(exit_date__range=(m, e)).count()
        avg = Decimal(opening + closing) / 2
        days = AttendanceDay.objects.filter(employee_id__in=ids, date__range=(m, min(e, business_date())))
        agg = days.exclude(status__in=['not_employed', 'holiday', 'weekly_off']).aggregate(p=Sum('present_units'), l=Sum('leave_units'), n=Count('id'))
        present, leave, workdays = agg['p'] or Z, agg['l'] or Z, agg['n'] or 0
        absent = Decimal(workdays) - present - leave
        ot = OvertimeClaim.objects.filter(employee_id__in=ids, status='approved', work_date__range=(m, e)).aggregate(s=Sum('pay_minutes'))['s'] or 0
        leaves = {}
        for code, units in LeaveRequest.objects.filter(employee_id__in=ids, status='approved', from_date__lte=e, to_date__gte=m).values_list('leave_type__code', 'units'):
            leaves[code] = leaves.get(code, Z) + (units or Z)
        row = {'month': f'{m:%Y-%m}', 'label': f'{m:%b %Y}', 'opening': opening, 'closing': closing, 'joiners': joiners, 'leavers': leavers,
               'attritionPct': pct(leavers, avg), 'attritionDenominator': f'{avg:.1f}', 'employeeDays': workdays, 'presentDays': f'{present}', 'leaveDays': f'{leave}',
               'absentDays': f'{max(absent, Z)}', 'attendancePct': pct(present, workdays), 'otHours': f'{Decimal(ot) / 60:.1f}',
               'leaveByType': {k: f'{v}' for k, v in sorted(leaves.items())}}
        if pay_ok:
            lines = PayrollLine.objects.filter(employee_id__in=ids, run__entity=entity, run__period_start=m, run__status__in=['posted', 'published']).exclude(status='hold')
            p = lines.aggregate(g=Sum('gross'), n=Sum('net'), c=Sum('employer_cost'), k=Count('employee', distinct=True))
            if (p['k'] or 0) and p['k'] < MIN_GROUP: row['payroll'] = {'suppressed': True, 'reason': f'Fewer than {MIN_GROUP} people in this selection'}
            elif p['k']: row['payroll'] = {'employees': p['k'], 'gross': f'{p["g"]:.2f}', 'net': f'{p["n"]:.2f}', 'employerCost': f'{p["c"]:.2f}',
                                           'avgGross': f'{(p["g"] / p["k"]):.2f}'}
            else: row['payroll'] = None
        rows.append(row)
    # breakdown for the last month in scope
    e = _end(end)
    key = {'department': 'department', 'project': 'project__code', 'grade': 'grade', 'type': 'employment_type'}.get(by, 'department')
    groups = {}
    for k, eid in _head(base, e).values_list(key, 'pk'): groups.setdefault(k or 'HO', []).append(eid)
    left = dict(base.filter(exit_date__range=(end, e)).values(key).annotate(n=Count('id')).values_list(key, 'n'))
    breakdown = []
    for k, members in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        r = {'key': k, 'headcount': len(members), 'leavers': left.get(k if k != 'HO' else None, 0)}
        if pay_ok:
            if len(members) < MIN_GROUP: r['payroll'] = {'suppressed': True}
            else:
                g = PayrollLine.objects.filter(employee_id__in=members, run__entity=entity, run__period_start=end, run__status__in=['posted', 'published']).exclude(status='hold').aggregate(g=Sum('gross'), k=Count('employee', distinct=True))
                r['payroll'] = {'gross': f'{g["g"]:.2f}', 'employees': g['k']} if g['k'] and g['k'] >= MIN_GROUP else {'suppressed': True} if g['k'] else None
        breakdown.append(r)
    return {'asOf': timezone.now().isoformat(), 'entity': {'id': str(entity.pk), 'name': entity.name}, 'from': f'{start:%Y-%m}', 'to': f'{end:%Y-%m}',
            'filters': {'project': project, 'department': department}, 'population': len(ids), 'payrollVisible': pay_ok, 'minGroup': MIN_GROUP,
            'notes': ['Headcount counts employees joined on or before the date and not exited before it.',
                      'Attrition % = leavers in the month ÷ average of opening and closing headcount.',
                      'Attendance % = present days ÷ working employee-days (holidays, weekly offs and pre-joining days excluded).',
                      'Payroll totals come only from posted / published runs; groups below the minimum size are suppressed.' if pay_ok else 'Payroll figures are restricted to payroll / HR management roles.'],
            'months': rows, 'by': by, 'breakdown': breakdown}


# ---- HR-16 dashboard ---------------------------------------------------------------------------------------------------
def dashboard(user, authz):
    from .time_services import my_employee, balances
    from .time_models import AttendanceDay, LeaveRequest, OvertimeClaim, Regularization, Punch
    from .payroll_models import PayrollLine, EmployeeLoan
    from .benefits_models import ExpenseClaim, InsuranceEnrollment, Evaluation
    from .property_models import ParkingAllocation
    today = business_date()
    me = my_employee(user)
    out = {'asOf': timezone.now().isoformat(), 'self': None, 'queue': [], 'exceptions': [], 'widgets': []}
    if me:
        m = today.replace(day=1)
        days = AttendanceDay.objects.filter(employee=me, date__range=(m, today))
        a = days.exclude(status__in=['holiday', 'weekly_off', 'not_employed']).aggregate(p=Sum('present_units'), l=Sum('leave_units'), n=Count('id'))
        td = days.filter(date=today).first()
        open_p = Punch.objects.filter(employee=me, out_at__isnull=True).order_by('-in_at').first()
        bal = [{'code': b['code'], 'name': b['name'], 'available': b['available']} for b in balances(me, today) if b['tracksBalance']]
        mine = lambda M, path, extra=Q(): [{'documentNo': x.document_no, 'status': x.status, 'link': path.format(x.pk)} for x in
                                            M.objects.filter(employee=me).filter(extra).filter(status__in=['draft', 'returned', 'in_review']).order_by('-created_at')[:5]]
        slips = PayrollLine.objects.filter(employee=me, run__status='published').exclude(status='hold').select_related('run').order_by('-run__period_start')[:3]
        out['self'] = {'employee': {'id': str(me.pk), 'code': me.code, 'name': me.name, 'designation': me.designation, 'project': me.project.code if me.project_id else 'HO'},
                       'attendance': {'month': f'{m:%b %Y}', 'workingDays': a['n'] or 0, 'present': f'{a["p"] or Z}', 'leave': f'{a["l"] or Z}',
                                      'today': td.status if td else None, 'checkedIn': bool(open_p)},
                       'leaveBalances': bal,
                       'requests': {'leave': mine(LeaveRequest, '/hr/leaves/{}'), 'regularisation': mine(Regularization, '/hr/regularizations/{}'),
                                    'overtime': mine(OvertimeClaim, '/hr/overtime/{}'), 'claims': mine(ExpenseClaim, '/hr/claims/{}'), 'loans': mine(EmployeeLoan, '/hr/loans/{}')},
                       'payslips': [{'month': f'{L.run.period_start:%b %Y}', 'net': f'{L.net:.2f}', 'link': f'/hr/payslips/{L.pk}'} for L in slips],
                       'claimsToBePaid': f'{ExpenseClaim.objects.filter(employee=me, status="approved").aggregate(s=Sum("approved_total"))["s"] or Z:.2f}',
                       'cover': InsuranceEnrollment.objects.filter(employee=me, status='enrolled', policy__status='approved', policy__coverage_end__gte=today).count(),
                       'evaluation': [{'cycle': e.cycle.name, 'status': e.status, 'link': f'/hr/evaluations/{e.pk}', 'acknowledge': e.status == 'published' and not e.acknowledged_at}
                                      for e in Evaluation.objects.filter(employee=me).exclude(cycle__status='cancelled').select_related('cycle').order_by('-cycle__period_end')[:2]],
                       'parking': [{'bay': p.bay.code, 'building': p.bay.building, 'until': str(p.end_date), 'vehicle': p.vehicle_no}
                                   for p in ParkingAllocation.objects.filter(employee=me, status='approved', end_date__gte=today).select_related('bay')]}
    # approval queue: HR documents the user can decide now
    from workflow import engine
    for t, doc in engine.inbox(user):
        if not t.instance.object_type.startswith('hr.'): continue
        out['queue'].append({'documentNo': doc.document_no, 'stage': t.stage_name, 'resource': t.instance.resource, 'dueAt': t.due_at.isoformat() if t.due_at else None,
                             'overdue': bool(t.due_at and t.due_at < timezone.now()), 'link': engine.record_link(t.instance.resource, doc.pk),
                             'employee': getattr(getattr(doc, 'employee', None), 'name', None)})
    # exceptions (HR / managers, in scope)
    ents = [g.entity_id for g in authz.grantables if authz.check('hr_mis', 'view', entity_id=g.entity_id).allowed]
    if ents:
        from .models import EmployeeDocument, Separation
        from .benefits_models import InsurancePolicy
        from .payroll_models import PayrollRun
        from .property_models import TenantCase
        staff = Employee.objects.filter(org=user.org, status__in=['active', 'notice']).filter(authz.scope_q('hr_mis', 'view', owner_field='id'))
        soon = today + timedelta(days=30)
        def ex(code, label, n, link, tone='amber'):
            if n: out['exceptions'].append({'code': code, 'label': label, 'count': n, 'link': link, 'tone': tone})
        ex('missing_punch', 'Attendance exceptions today', AttendanceDay.objects.filter(employee__in=staff, date=today).exclude(exceptions=[]).count(), '/hr/attendance')
        ex('probation', 'Probation ending in 30 days', staff.filter(probation_end__range=(today, soon)).count(), '/hr/employees')
        ex('contract', 'Fixed-term contracts ending in 30 days', staff.filter(contract_end__range=(today, soon)).count(), '/hr/employees')
        if authz.check('employee_document', 'view', entity_id=ents[0]).allowed:
            ex('docs', 'Licences / documents expiring in 30 days', EmployeeDocument.objects.filter(employee__in=staff, status='approved', valid_to__range=(today, soon)).count(), '/hr/documents')
        ex('exits', 'Exits in progress', Separation.objects.filter(employee__in=staff, status__in=['in_review', 'approved']).count(), '/hr/exits')
        if authz.check('insurance_policy', 'view', entity_id=ents[0]).allowed:
            ex('insurance', 'Insurance members to review', InsuranceEnrollment.objects.filter(policy__entity_id__in=ents, status='enrolled').exclude(review_flag='').count(), '/hr/insurance', 'red')
            ex('policy_expiry', 'Policies expiring in 30 days', InsurancePolicy.objects.filter(entity_id__in=ents, status='approved', coverage_end__range=(today, soon)).count(), '/hr/insurance')
        if authz.check('payroll_run', 'view', entity_id=ents[0]).allowed:
            ex('payroll', 'Payroll runs awaiting action', PayrollRun.objects.filter(entity_id__in=ents, status__in=['draft', 'in_review', 'approved']).count(), '/hr/payroll')
        ex('claims', 'Approved claims awaiting payment', ExpenseClaim.objects.filter(employee__in=staff, status='approved', channel='bank').count(), '/hr/claims')
        ex('parking', 'Parking allocations ending in 7 days', ParkingAllocation.objects.filter(entity_id__in=ents, status='approved', end_date__range=(today, today + timedelta(days=7))).count(), '/hr/parking')
        if authz.check('tenant_case', 'view', entity_id=ents[0]).allowed:
            ex('tenants', 'R&R cases pending verification', TenantCase.objects.filter(entity_id__in=ents, status='in_review').count(), '/hr/tenants')
        out['widgets'] = ['mis'] + (['payroll'] if authz.check('hr_mis', 'view_payroll', entity_id=ents[0]).allowed else [])
    return out


class HrMisViewSet(ScopedViewSetMixin, viewsets.ViewSet):
    resource = 'hr_mis'

    def _entity(self, request):
        pk = request.query_params.get('entity')
        qs = LegalEntity.objects.filter(org=request.user.org, is_active=True)
        e = qs.filter(pk=pk).first() if pk else next((x for x in qs if self.authz.check('hr_mis', 'view', entity_id=x.pk).allowed), None)
        if not e: raise Forbidden('HR MIS is for HR managers and management')
        return e

    def list(self, request):
        q = request.query_params
        t = business_date().replace(day=1)
        start = _month(q['from']) if q.get('from') else (t - timedelta(days=150)).replace(day=1)
        end = _month(q['to']) if q.get('to') else t
        if end < start: raise DomainError('“To” month is before “from”', field_errors={'to': ['Invalid']})
        return Response(mis(request.user, self.authz, self._entity(request), start, end, q.get('project') or None, q.get('department') or None, q.get('by') or 'department'))

    @action(detail=False, methods=['get'])
    def export(self, request):
        d = self.list(request).data
        from sales.api import csv_response
        head = ['Month', 'Opening', 'Closing', 'Joiners', 'Leavers', 'Attrition %', 'Avg headcount', 'Employee-days', 'Present', 'Leave', 'Absent', 'Attendance %', 'OT hours']
        if d['payrollVisible']: head += ['Payroll employees', 'Gross', 'Net', 'Employer cost']
        rows = []
        for r in d['months']:
            row = [r['label'], r['opening'], r['closing'], r['joiners'], r['leavers'], r['attritionPct'] or '', r['attritionDenominator'], r['employeeDays'], r['presentDays'],
                   r['leaveDays'], r['absentDays'], r['attendancePct'] or '', r['otHours']]
            if d['payrollVisible']:
                p = r.get('payroll') or {}
                row += ['suppressed'] * 4 if p.get('suppressed') else [p.get('employees', ''), p.get('gross', ''), p.get('net', ''), p.get('employerCost', '')]
            rows.append(row)
        rows.append([f'Snapshot {d["asOf"][:19]} · population {d["population"]}'])
        return csv_response('hr-mis', head, rows)

    @action(detail=False, methods=['get'])
    def choices(self, request):
        ents = [{'id': str(e.pk), 'name': e.name} for e in LegalEntity.objects.filter(org=request.user.org, is_active=True) if self.authz.check('hr_mis', 'view', entity_id=e.pk).allowed]
        if not ents: raise Forbidden('HR MIS is for HR managers and management')
        from core.models import Project
        eids = [x['id'] for x in ents]
        return Response({'entities': ents, 'departments': DEPARTMENTS, 'projects': [{'id': str(p.pk), 'code': p.code, 'name': p.name, 'entityId': str(p.entity_id)}
                                                                                    for p in Project.objects.filter(org=request.user.org, entity_id__in=eids).order_by('code')]})


class HrDashboardViewSet(ScopedViewSetMixin, viewsets.ViewSet):
    resource = 'hr_dashboard'

    def list(self, request): return Response(dashboard(request.user, self.authz))
