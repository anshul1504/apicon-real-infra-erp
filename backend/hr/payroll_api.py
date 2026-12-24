"""HR-05 / 08 / 12 scoped API: statutory rules, loans & advances (+ revisions), payroll runs, payslips, statutory exports."""
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.api.scoped import ScopedViewSetMixin
from core.services import DomainError
from sales.api import csv_response
from . import payroll_services as ps
from .api import Base, emp_ref, plain_fn, user_ref
from .time_api import Guarded, month_of
from .payroll_models import (EmployeeLoan, LoanRevision, PayrollConfig, PayrollLine, PayrollRun, DEDUCTION_CODES, EARNING_CODES, LOAN_KINDS, OT_BASIS,
                             REVISION_KINDS, RUN_KINDS)

M = dict(max_digits=12, decimal_places=2)
P = dict(max_digits=5, decimal_places=2)


def money(v): return ps.s2(v)


def posting_out(p):
    return {'id': str(p.pk), 'kind': p.kind, 'sourceKey': p.source_key, 'on': p.on, 'entries': p.entries, 'debitTotal': money(p.debit_total),
            'creditTotal': money(p.credit_total), 'actor': user_ref(p.actor), 'at': p.at}


# ---- HR-08 statutory configuration ---------------------------------------------------------------------------------------
class ConfigIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    entityId = serializers.UUIDField(required=False)
    name = serializers.CharField(max_length=120, required=False)
    effectiveDate = serializers.DateField(source='effective_date', required=False)
    pfEmployeePct = serializers.DecimalField(source='pf_employee_pct', required=False, **P)
    pfEmployerPct = serializers.DecimalField(source='pf_employer_pct', required=False, **P)
    epsPct = serializers.DecimalField(source='eps_pct', required=False, **P)
    pfCeiling = serializers.DecimalField(source='pf_ceiling', required=False, max_digits=10, decimal_places=2)
    edliPct = serializers.DecimalField(source='edli_pct', required=False, **P)
    pfAdminPct = serializers.DecimalField(source='pf_admin_pct', required=False, **P)
    epsAgeLimit = serializers.IntegerField(source='eps_age_limit', required=False, min_value=50, max_value=70)
    esiEmployeePct = serializers.DecimalField(source='esi_employee_pct', required=False, **P)
    esiEmployerPct = serializers.DecimalField(source='esi_employer_pct', required=False, **P)
    esiWageLimit = serializers.DecimalField(source='esi_wage_limit', required=False, max_digits=10, decimal_places=2)
    ptState = serializers.CharField(source='pt_state', max_length=60, required=False)
    ptSlabs = serializers.ListField(source='pt_slabs', child=serializers.DictField(), required=False, max_length=12)
    lwfEmployee = serializers.DecimalField(source='lwf_employee', required=False, max_digits=8, decimal_places=2, min_value=0)
    lwfEmployer = serializers.DecimalField(source='lwf_employer', required=False, max_digits=8, decimal_places=2, min_value=0)
    lwfMonths = serializers.ListField(source='lwf_months', child=serializers.IntegerField(min_value=1, max_value=12), required=False, max_length=12)
    otBasis = serializers.ChoiceField(source='ot_basis', choices=OT_BASIS, required=False)
    otDivisorDays = serializers.IntegerField(source='ot_divisor_days', required=False, min_value=1, max_value=31)
    otHoursPerDay = serializers.IntegerField(source='ot_hours_per_day', required=False, min_value=1, max_value=12)
    maxDeductionPct = serializers.DecimalField(source='max_deduction_pct', required=False, **P)
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True)


class PayrollConfigViewSet(Base):
    resource = 'payroll_config'
    model = PayrollConfig
    serializer = ConfigIn
    update_fn = plain_fn(ps.config_update)
    transition_fn = plain_fn(ps.config_transition)

    def search_q(self, term): return Q(document_no__icontains=term) | Q(name__icontains=term)

    def do_create(self, request, d): return ps.config_create(request.user, self.authz, self.entity(d.pop('entityId', None)), d)

    def row(self, c):
        snap = ps.config_snapshot(c)
        return {**self.common(c), 'name': c.name, **{k: v for k, v in snap.items() if k not in ('id', 'documentNo', 'version')}, 'notes': c.notes,
                'approvedAt': c.approved_at,
                'inUse': ps.active_config(c.entity_id, ps.business_date()) == c if c.status == 'approved' else False}

    @action(detail=False, methods=['get'])
    def choices(self, request):
        return Response({'entities': self.entities(), 'otBasis': OT_BASIS, 'defaultPtSlabs': ps.DEFAULT_PT})


# ---- HR-05 loans & advances ----------------------------------------------------------------------------------------------
class LoanIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    employeeId = serializers.UUIDField(required=False, allow_null=True)
    kind = serializers.ChoiceField(choices=LOAN_KINDS, required=False)
    principal = serializers.DecimalField(required=False, min_value=ps.ONE, **M)
    interestPct = serializers.DecimalField(source='interest_pct', required=False, **P)
    installments = serializers.IntegerField(required=False, min_value=1, max_value=60)
    firstRecovery = serializers.DateField(source='first_recovery', required=False)
    purpose = serializers.CharField(max_length=500, required=False, allow_blank=True)


def loan_brief(l):
    out = ps.outstanding(l)
    return {'outstanding': money(out), 'lockedRecovery': money(ps.locked_recovery(l)), 'totalPayable': money(l.total_payable),
            'recovered': money(l.total_payable - out) if l.disbursed_at else '0.00'}


class LoanViewSet(Guarded, Base):
    resource = 'employee_loan'
    model = EmployeeLoan
    related = ('entity', 'project', 'site', 'created_by', 'employee', 'disbursed_by')
    serializer = LoanIn
    update_fn = plain_fn(ps.loan_update)
    transition_fn = plain_fn(ps.loan_transition)
    export_head = ['Document', 'Employee ID', 'Employee', 'Type', 'Principal', 'EMI', 'Instalments', 'Outstanding', 'Status', 'Paused']

    def export_row(self, l):
        return [l.document_no, l.employee.code, l.employee.name, l.kind, l.principal, l.emi, l.installments, ps.outstanding(l), l.status, 'Yes' if l.paused else '']

    def tx(self, o): return ps.loan_transitions(o, self.authz, self.request.user)

    def do_create(self, request, d): return ps.loan_create(request.user, self.authz, self.target(d.pop('employeeId', None)), d)

    def filtered(self, act='view'):
        qs = super().filtered(act)
        q = self.request.query_params
        if q.get('mine'): qs = qs.filter(employee__user=self.request.user)
        if q.get('kind'): qs = qs.filter(kind=q['kind'])
        return qs

    def row(self, l):
        return {**super().row(l), 'kind': l.kind, 'principal': money(l.principal), 'interestPct': str(l.interest_pct), 'installments': l.installments,
                'emi': money(l.emi), 'firstRecovery': l.first_recovery, 'purpose': l.purpose, 'paused': l.paused, 'approvedAt': l.approved_at,
                'disbursedAt': l.disbursed_at, 'disbursedBy': user_ref(l.disbursed_by), 'disbursementRef': l.disbursement_ref, 'closedAt': l.closed_at,
                **loan_brief(l)}

    def detail_extra(self, l):
        d = super().detail_extra(l)
        d['schedule'] = ps.loan_schedule(l)
        d['revisions'] = [{'id': str(r.pk), 'documentNo': r.document_no, 'kind': r.kind, 'status': r.status, 'reason': r.reason,
                           'newEmi': money(r.new_emi) if r.new_emi else None, 'settleAmount': money(r.settle_amount) if r.settle_amount else None}
                          for r in l.revisions.order_by('-created_at')]
        d['postings'] = [posting_out(p) for p in l.postings.select_related('actor')]
        d['canRevise'] = l.status == 'active' and ps.acc.can(self.authz, 'loan_revision', 'create_draft', l)
        return d

    @action(detail=False, methods=['get'])
    def choices(self, request):
        from .time_services import my_employee
        me = my_employee(request.user)
        return Response({'me': {**emp_ref(me), 'grossMonthly': money(me.gross_monthly)} if me else None, 'staff': self.employees(), 'kinds': LOAN_KINDS})


class RevisionIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    loanId = serializers.UUIDField(required=False)
    kind = serializers.ChoiceField(choices=REVISION_KINDS, required=False)
    newEmi = serializers.DecimalField(source='new_emi', required=False, allow_null=True, **M)
    settleAmount = serializers.DecimalField(source='settle_amount', required=False, allow_null=True, **M)
    settleRef = serializers.CharField(source='settle_ref', max_length=80, required=False, allow_blank=True)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class LoanRevisionViewSet(Guarded, Base):
    resource = 'loan_revision'
    model = LoanRevision
    related = ('entity', 'project', 'site', 'created_by', 'employee', 'loan')
    serializer = RevisionIn
    update_fn = plain_fn(ps.revision_update)
    transition_fn = plain_fn(ps.revision_transition)

    def tx(self, o):
        out = ps.base_transitions(o, self.authz, self.request.user)
        if o.employee.user_id == self.request.user.pk: out = [a for a in out if a not in ('approve', 'return', 'reject')]
        return out

    def do_create(self, request, d):
        pk = d.pop('loanId', None)
        l = EmployeeLoan.objects.filter(pk=pk, org=request.user.org).filter(ps.acc.visible_q(self.authz, 'employee_loan')).select_related('employee', 'entity').first() if pk else None
        if not l: raise DomainError('Choose the loan', field_errors={'loanId': ['Required']})
        return ps.revision_create(request.user, self.authz, l, d)

    def row(self, r):
        return {**super().row(r), 'loan': {'id': str(r.loan_id), 'documentNo': r.loan.document_no, 'emi': money(r.loan.emi), 'paused': r.loan.paused},
                'kind': r.kind, 'newEmi': money(r.new_emi) if r.new_emi else None, 'settleAmount': money(r.settle_amount) if r.settle_amount else None,
                'settleRef': r.settle_ref, 'reason': r.reason, 'approvedAt': r.approved_at, 'outstanding': money(ps.outstanding(r.loan))}


# ---- HR-12 payroll runs --------------------------------------------------------------------------------------------------
class RunIn(serializers.Serializer):
    entityId = serializers.UUIDField()
    month = serializers.CharField(max_length=7)
    kind = serializers.ChoiceField(choices=RUN_KINDS, required=False, default='regular')
    remarks = serializers.CharField(max_length=500, required=False, allow_blank=True)


class HoldIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    employeeId = serializers.UUIDField()
    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default='')


class AdjIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    employeeId = serializers.UUIDField(source='employee_id')
    kind = serializers.ChoiceField(choices=['earning', 'deduction'])
    code = serializers.ChoiceField(choices=EARNING_CODES + DEDUCTION_CODES)
    label = serializers.CharField(max_length=120, required=False, allow_blank=True)
    amount = serializers.DecimalField(min_value=ps.ONE, **M)
    pfWage = serializers.BooleanField(source='pf_wage', required=False, default=False)
    reason = serializers.CharField(max_length=500)


def line_out(L, full=False):
    o = {'id': str(L.pk), 'employee': emp_ref(L.employee), 'status': L.status, 'exceptions': L.exceptions, 'holdReason': L.hold_reason,
         'monthDays': L.month_days, 'employedDays': str(L.employed_days), 'paidDays': str(L.paid_days), 'lopDays': str(L.lop_days),
         'otHours': f'{L.ot_minutes / 60:.1f}', 'gross': money(L.gross), 'deductions': money(L.total_deductions), 'net': money(L.net),
         'employerCost': money(L.employer_cost), 'projects': L.projects, 'slipNo': L.slip_no}
    if full:
        o.update({'rates': L.rates, 'earningLines': L.earnings, 'deductionLines': L.deductions, 'employerLines': L.employer, 'pfWages': money(L.pf_wages),
                  'epsWages': money(L.eps_wages), 'esiWages': money(L.esi_wages), 'inputs': L.inputs})
    return o


class PayrollRunViewSet(Base):
    resource = 'payroll_run'
    model = PayrollRun
    related = ('entity', 'project', 'site', 'created_by', 'posted_by', 'base_run', 'attendance_period', 'config')
    transition_fn = plain_fn(ps.run_transition)
    export_head = ['Document', 'Month', 'Type', 'Status', 'Employees', 'Gross', 'Deductions', 'Net', 'Employer cost']

    def export_row(self, r):
        t = r.totals
        return [r.document_no, f'{r.period_start:%b %Y}', r.kind, r.status, t.get('employees'), t.get('gross'), t.get('deductions'), t.get('net'), t.get('employerCost')]

    def common(self, o):
        d = super().common(o)
        d['permittedTransitions'] = ps.run_transitions(o, self.authz, self.request.user)
        return d

    def search_q(self, term): return Q(document_no__icontains=term)

    def row(self, r):
        return {**self.common(r), 'kind': r.kind, 'periodStart': r.period_start, 'periodEnd': r.period_end, 'month': f'{r.period_start:%b %Y}',
                'totals': r.totals, 'remarks': r.remarks, 'calcVersion': r.calc_version, 'lockedAt': r.locked_at, 'approvedAt': r.approved_at,
                'postedAt': r.posted_at, 'postedBy': user_ref(r.posted_by), 'publishedAt': r.published_at, 'reversedAt': r.reversed_at,
                'reversalReason': r.reversal_reason, 'baseRun': {'id': str(r.base_run_id), 'documentNo': r.base_run.document_no} if r.base_run_id else None,
                'attendancePeriod': {'id': str(r.attendance_period_id), 'documentNo': r.attendance_period.document_no} if r.attendance_period_id else None,
                'config': {'id': str(r.config_id), 'documentNo': r.config.document_no} if r.config_id else None}

    def detail_extra(self, r):
        d = super().detail_extra(r)
        d['lines'] = [line_out(L) for L in r.lines.select_related('employee')]
        d['adjustments'] = [{'id': str(a.pk), 'employee': emp_ref(a.employee), 'kind': a.kind, 'code': a.code, 'label': a.label, 'amount': money(a.amount),
                             'pfWage': a.pf_wage, 'reason': a.reason, 'actor': user_ref(a.actor), 'at': a.at} for a in r.adjustments.select_related('employee', 'actor')]
        d['blockers'] = ps.run_blockers(r) if r.status in ('draft', 'returned') else []
        d['postings'] = [posting_out(p) for p in r.postings.select_related('actor')]
        d['configSnapshot'] = r.config_snapshot
        d['supplementaries'] = [{'id': str(x.pk), 'documentNo': x.document_no, 'status': x.status} for x in r.supplementaries.all()]
        return d

    @transaction.atomic
    def create(self, request):
        r = self._create(request)
        self._get(r.data['id'])
        return r

    @idempotent
    def _create(self, request):
        ser = RunIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        r = ps.run_create(request.user, self.authz, self.entity(d['entityId']), month_of(d['month']), d.get('kind') or 'regular', d.get('remarks', ''))
        return Response(self.out(self._get(r.pk), True), status=201)

    def partial_update(self, request, pk=None): raise DomainError('Use refresh, hold or adjustments on a draft run', code='INVALID_TRANSITION', status=409)

    @action(detail=True, methods=['post'])
    def refresh(self, request, pk=None):
        r = ps.run_refresh(request.user, self.authz, self._get(pk), request.data.get('expectedVersion'))
        return Response(self.out(self._get(r.pk), True))

    @action(detail=True, methods=['post'])
    def hold(self, request, pk=None):
        ser = HoldIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        r = ps.line_hold(request.user, self.authz, self._get(pk), d['expectedVersion'], d['employeeId'], d['reason'])
        return Response(self.out(self._get(r.pk), True))

    @action(detail=True, methods=['post'])
    def adjust(self, request, pk=None):
        ser = AdjIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        r = ps.adjustment_add(request.user, self.authz, self._get(pk), d.pop('expectedVersion'), d)
        return Response(self.out(self._get(r.pk), True))

    @action(detail=True, methods=['post'], url_path='adjust-remove')
    def adjust_remove(self, request, pk=None):
        r = ps.adjustment_remove(request.user, self.authz, self._get(pk), request.data.get('expectedVersion'), request.data.get('adjustmentId'))
        return Response(self.out(self._get(r.pk), True))

    @action(detail=True, methods=['get'], url_path=r'lines/(?P<line>[^/.]+)')
    def line(self, request, pk=None, line=None):
        r = self._get(pk)
        L = r.lines.filter(pk=line).select_related('employee').first() if line else None
        if not L: raise Http404
        return Response({**line_out(L, True), 'run': {'id': str(r.pk), 'documentNo': r.document_no, 'month': f'{r.period_start:%b %Y}', 'status': r.status}})

    @action(detail=True, methods=['get'], url_path='register-export')
    def register_export(self, request, pk=None):
        r = self._get(pk)
        codes = []
        for L in r.lines.all():
            for x in L.earnings + L.deductions + L.employer:
                if (x['code'], x['label']) not in codes: codes.append((x['code'], x['label']))
        head = ['Employee ID', 'Name', 'Status', 'Paid days', 'LOP days'] + [lab for _, lab in codes] + ['Gross', 'Deductions', 'Net', 'Employer cost', 'Projects']
        rows = []
        for L in r.lines.select_related('employee'):
            amt = {}
            for x in L.earnings + L.deductions + L.employer: amt[(x['code'], x['label'])] = x['amount']
            rows.append([L.employee.code, L.employee.name, L.status, L.paid_days, L.lop_days] + [amt.get(c, '') for c in codes] +
                        [L.gross, L.total_deductions, L.net, L.employer_cost, '; '.join(f'{p["code"]}: {p["days"]}' for p in L.projects)])
        return csv_response(f'payroll-register-{r.period_start:%Y-%m}', head, rows)

    def _statutory(self, r):
        if r.status not in ('approved', 'posted', 'published'): raise DomainError('Statutory files are generated from an approved run', code='INVALID_TRANSITION', status=409)
        if not self.authz.can('payroll_run', 'export', r).allowed: raise DomainError('Not permitted', code='FORBIDDEN', status=403)

    @action(detail=True, methods=['get'])
    def ecr(self, request, pk=None):
        r = self._get(pk)
        self._statutory(r)
        resp = HttpResponse('\n'.join(ps.ecr_lines(r)) + '\n', content_type='text/plain; charset=utf-8')
        resp['Content-Disposition'] = f'attachment; filename="ECR-{r.period_start:%Y-%m}.txt"'
        return resp

    @action(detail=True, methods=['get'], url_path='esi-export')
    def esi_export(self, request, pk=None):
        r = self._get(pk)
        self._statutory(r)
        return csv_response(f'esic-contribution-{r.period_start:%Y-%m}', ['IP number', 'IP name', 'Days paid', 'Wages', 'Employee share', 'Employer share'], ps.esi_rows(r))

    @action(detail=True, methods=['get'], url_path='bank-export')
    def bank_export(self, request, pk=None):
        r = self._get(pk)
        self._statutory(r)
        return csv_response(f'salary-bank-advice-{r.period_start:%Y-%m}', ['Employee ID', 'Beneficiary', 'Bank', 'Account', 'IFSC', 'Amount', 'Narration'], ps.bank_rows(r))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        return Response({'entities': self.entities(), 'earningCodes': EARNING_CODES, 'deductionCodes': DEDUCTION_CODES, 'kinds': RUN_KINDS})


# ---- payslips (published runs; employee sees only their own) -------------------------------------------------------------
class PayslipViewSet(ScopedViewSetMixin, viewsets.ViewSet):
    resource = 'payroll_run'

    def scope_filter(self, qs, action='view'): return qs

    def qs(self):
        u = self.request.user
        runs = PayrollRun.objects.filter(org=u.org).filter(self.authz.scope_q('payroll_run', 'view'))
        mine = Q(employee__user=u)
        return (PayrollLine.objects.filter(run__status='published').exclude(status='hold').filter(Q(run__in=runs) | mine)
                .select_related('employee', 'run', 'run__entity'))

    def list(self, request):
        qs = self.qs()
        if request.query_params.get('mine'): qs = qs.filter(employee__user=request.user)
        if request.query_params.get('employee'): qs = qs.filter(employee_id=request.query_params['employee'])
        qs = qs.order_by('-run__period_start', 'employee__code')[:500]
        return Response({'items': [{**line_out(L), 'month': f'{L.run.period_start:%b %Y}', 'runId': str(L.run_id), 'runNo': L.run.document_no,
                                    'kind': L.run.kind, 'publishedAt': L.run.published_at} for L in qs], 'nextCursor': None})

    def retrieve(self, request, pk=None):
        try: L = self.qs().filter(pk=pk).first()
        except (ValueError, TypeError): raise Http404
        if not L: raise Http404
        e = L.employee
        return Response({**line_out(L, True), 'month': f'{L.run.period_start:%B %Y}', 'runNo': L.run.document_no, 'kind': L.run.kind,
                         'company': L.run.entity.name, 'publishedAt': L.run.published_at,
                         'employeeInfo': {'code': e.code, 'name': e.name, 'designation': e.designation, 'department': e.department, 'uan': e.uan,
                                          'esicNo': e.esic_no, 'bank': e.bank_name, 'account': ps.mask(e.bank_account), 'pan': ps.mask(e.pan),
                                          'dateOfJoining': e.date_of_joining}})
