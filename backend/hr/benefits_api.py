"""HR-03 / 06 claims · HR-07 insurance · HR-09 evaluation API. Dependants, insurance claims and draft feedback are restricted."""
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.api.scoped import ScopedViewSetMixin
from core.models import LegalEntity
from core.services import DomainError, Forbidden, business_date
from . import access as acc
from . import benefits_services as bs
from .api import Base, emp_ref, plain_fn, user_ref
from .time_api import Guarded
from .models import Employee
from .benefits_models import (ExpenseCategory, ExpenseClaim, InsuranceClaimRef, InsuranceEnrollment, InsurancePolicy, ReviewCycle, Evaluation,
                              CAP_BASIS, CHANNELS, CITY_CLASSES, CLAIM_KINDS, INS_CLAIM_STATUS, POLICY_KINDS, RELATIONS)

M = dict(max_digits=12, decimal_places=2)
money = bs.s2


# ---- claims --------------------------------------------------------------------------------------------------------------
class LineIn(serializers.Serializer):
    categoryId = serializers.UUIDField(source='category_id')
    date = serializers.DateField()
    description = serializers.CharField(max_length=300, required=False, allow_blank=True)
    vendor = serializers.CharField(max_length=160, required=False, allow_blank=True)
    receiptNo = serializers.CharField(source='receipt_no', max_length=60, required=False, allow_blank=True)
    hasReceipt = serializers.BooleanField(source='has_receipt', required=False, default=True)
    km = serializers.DecimalField(max_digits=8, decimal_places=1, required=False, allow_null=True)
    days = serializers.DecimalField(max_digits=4, decimal_places=1, required=False, allow_null=True)
    amount = serializers.DecimalField(required=False, allow_null=True, **M)
    exceptionReason = serializers.CharField(source='exception_reason', max_length=300, required=False, allow_blank=True)


class ClaimIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    employeeId = serializers.UUIDField(required=False, allow_null=True)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    kind = serializers.ChoiceField(choices=CLAIM_KINDS, required=False)
    purpose = serializers.CharField(max_length=500, required=False, allow_blank=True)
    tripFrom = serializers.CharField(source='trip_from', max_length=120, required=False, allow_blank=True)
    tripTo = serializers.CharField(source='trip_to', max_length=120, required=False, allow_blank=True)
    startDate = serializers.DateField(source='start_date', required=False)
    endDate = serializers.DateField(source='end_date', required=False)
    cityClass = serializers.ChoiceField(source='city_class', choices=[''] + CITY_CLASSES, required=False, allow_blank=True)
    channel = serializers.ChoiceField(choices=CHANNELS, required=False)
    lines = LineIn(many=True, required=False)


def line_out(L):
    return {'id': str(L.pk), 'categoryId': str(L.category_id), 'category': L.category.name, 'categoryCode': L.category.code, 'date': L.date, 'description': L.description,
            'vendor': L.vendor, 'receiptNo': L.receipt_no, 'hasReceipt': L.has_receipt, 'km': str(L.km) if L.km is not None else None, 'days': str(L.days),
            'amount': money(L.amount), 'eligible': money(L.eligible), 'overCap': L.eligible < L.amount, 'exceptionReason': L.exception_reason,
            'duplicateOf': L.duplicate_of, 'decision': L.decision, 'approvedAmount': money(L.approved_amount) if L.approved_amount is not None else None,
            'decisionNote': L.decision_note, 'decidedBy': user_ref(L.decided_by), 'paid': hasattr(L, 'paid')}


def cat_out(c):
    return {'id': str(c.pk), 'code': c.code, 'name': c.name, 'travel': c.travel, 'general': c.general, 'capBasis': c.cap_basis, 'cap': money(c.cap),
            'cityCaps': c.city_caps, 'gradeCaps': c.grade_caps, 'receiptAbove': money(c.receipt_above), 'isActive': c.is_active, 'version': c.version}


class CatIn(serializers.Serializer):
    id = serializers.UUIDField()
    expectedVersion = serializers.IntegerField(min_value=1)
    capBasis = serializers.ChoiceField(source='cap_basis', choices=CAP_BASIS, required=False)
    cap = serializers.DecimalField(required=False, min_value=bs.Z, **M)
    cityCaps = serializers.DictField(source='city_caps', required=False)
    gradeCaps = serializers.DictField(source='grade_caps', required=False)
    receiptAbove = serializers.DecimalField(source='receipt_above', required=False, min_value=bs.Z, **M)
    isActive = serializers.BooleanField(source='is_active', required=False)


class LineDecisionIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    lineId = serializers.UUIDField()
    decision = serializers.ChoiceField(choices=['approved', 'partial', 'rejected'])
    amount = serializers.DecimalField(required=False, allow_null=True, **M)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default='')


class ExpenseClaimViewSet(Guarded, Base):
    resource = 'expense_claim'
    model = ExpenseClaim
    related = ('entity', 'project', 'site', 'created_by', 'employee', 'settled_by', 'payroll_run')
    serializer = ClaimIn
    transition_fn = plain_fn(bs.claim_transition)
    export_head = ['Document', 'Employee ID', 'Employee', 'Type', 'Purpose', 'From', 'To', 'Claimed', 'Approved', 'Channel', 'Status', 'Settled']

    def export_row(self, c):
        return [c.document_no, c.employee.code, c.employee.name, c.kind, c.purpose, c.start_date, c.end_date, c.claimed_total, c.approved_total, c.channel, c.status,
                c.settlement_ref]

    def tx(self, o): return bs.claim_transitions(o, self.authz, self.request.user)

    def filtered(self, act='view'):
        qs = super().filtered(act)
        q = self.request.query_params
        if q.get('mine'): qs = qs.filter(employee__user=self.request.user)
        if q.get('kind'): qs = qs.filter(kind=q['kind'])
        return qs

    def row(self, c):
        return {**super().row(c), 'kind': c.kind, 'purpose': c.purpose, 'tripFrom': c.trip_from, 'tripTo': c.trip_to, 'startDate': c.start_date, 'endDate': c.end_date,
                'cityClass': c.city_class, 'channel': c.channel, 'claimedTotal': money(c.claimed_total), 'approvedTotal': money(c.approved_total),
                'approvedAt': c.approved_at, 'settledAt': c.settled_at, 'settledBy': user_ref(c.settled_by), 'settlementRef': c.settlement_ref,
                'payrollRun': {'id': str(c.payroll_run_id), 'documentNo': c.payroll_run.document_no} if c.payroll_run_id else None,
                'flags': {'duplicates': c.lines.exclude(duplicate_of='').count(), 'exceptions': c.lines.exclude(exception_reason='').count()}}

    def detail_extra(self, c):
        d = super().detail_extra(c)
        d['lines'] = [line_out(L) for L in c.lines.select_related('category', 'decided_by')]
        d['canReviewLines'] = bs.can_review_lines(c, self.authz, self.request.user)
        d['stage'] = bs._stage_action(c)
        from .payroll_models import PayrollPosting
        d['postings'] = [{'kind': p.kind, 'sourceKey': p.source_key, 'entries': p.entries, 'on': p.on} for p in PayrollPosting.objects.filter(source_key__startswith=f'expense-claim:{c.pk}:')]
        return d

    def _lines(self, d):
        rows = d.pop('lines', None)
        return [dict(x) for x in rows] if rows is not None else None

    def do_create(self, request, d):
        lines = self._lines(d)
        emp = self.target(d.pop('employeeId', None), 'view')
        return bs.claim_create(request.user, self.authz, emp, d, lines or [])

    def partial_update(self, request, pk=None):
        ser = ClaimIn(data=request.data, partial=True); ser.is_valid(raise_exception=True)
        d = self.resolve(dict(ser.validated_data)); d.pop('employeeId', None)
        lines = self._lines(d)
        o = bs.claim_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d, lines)
        return Response(self.out(self._get(o.pk), True))

    @action(detail=True, methods=['post'], url_path='review-line')
    def review_line(self, request, pk=None):
        ser = LineDecisionIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        o = bs.review_line(request.user, self.authz, self._get(pk), d['expectedVersion'], d['lineId'], d['decision'], d.get('amount'), d.get('note'))
        return Response(self.out(self._get(o.pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        from .time_services import my_employee
        me = my_employee(request.user)
        ents = LegalEntity.objects.filter(org=request.user.org, is_active=True)
        want = request.query_params.get('entityId')
        ent = ents.filter(pk=want).first() if want else None
        if ent and not self.authz.check('expense_claim', 'view', entity_id=ent.pk).allowed: ent = None
        if not ent and me: ent = me.entity
        if not ent: ent = next((e for e in ents if self.authz.check('expense_claim', 'view', entity_id=e.pk).allowed), None)
        if ent: bs.ensure_categories(ent)
        cats = ExpenseCategory.objects.filter(entity=ent, is_active=True) if ent else []
        return Response({'me': {**emp_ref(me), 'grade': me.grade, 'projectId': str(me.project_id) if me.project_id else None} if me else None,
                         'staff': self.employees(), 'projects': self.projects(), 'categories': [cat_out(c) for c in cats], 'cityClasses': CITY_CLASSES,
                         'channels': CHANNELS, 'canConfigure': bool(ent) and self.authz.check('expense_claim', 'configure', entity_id=ent.pk).allowed})

    @action(detail=False, methods=['post'])
    def category(self, request):
        ser = CatIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        c = ExpenseCategory.objects.filter(pk=d.pop('id'), org=request.user.org).first()
        if not c: raise Http404
        if not self.authz.check('expense_claim', 'configure', entity_id=c.entity_id).allowed: raise Forbidden('Not permitted')
        if c.version != d.pop('expectedVersion'): raise DomainError('Changed by someone else — reload', code='VERSION_CONFLICT', status=409)
        for k, v in d.items(): setattr(c, k, v)
        c.version += 1
        c.save()
        from core.services import audit
        audit('expense_policy.update', c, actor=request.user, object_type='hr.expensecategory', object_id=c.pk, org_id=c.org_id)
        return Response(cat_out(c))


# ---- insurance -----------------------------------------------------------------------------------------------------------
class PolicyIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    entityId = serializers.UUIDField(required=False)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    renewalOfId = serializers.UUIDField(required=False, allow_null=True)
    kind = serializers.ChoiceField(choices=POLICY_KINDS, required=False)
    insurer = serializers.CharField(max_length=160, required=False)
    policyNo = serializers.CharField(source='policy_no', max_length=60, required=False)
    tpa = serializers.CharField(max_length=160, required=False, allow_blank=True)
    coverageStart = serializers.DateField(source='coverage_start', required=False)
    coverageEnd = serializers.DateField(source='coverage_end', required=False)
    sumInsured = serializers.DecimalField(source='sum_insured', max_digits=14, decimal_places=2, required=False)
    premium = serializers.DecimalField(max_digits=14, decimal_places=2, required=False)
    coversDependants = serializers.BooleanField(source='covers_dependants', required=False)
    eligibleTypes = serializers.ListField(source='eligible_types', child=serializers.CharField(max_length=20), required=False)
    eligibleGrades = serializers.ListField(source='eligible_grades', child=serializers.CharField(max_length=10), required=False)
    projectOnly = serializers.BooleanField(source='project_only', required=False)
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True)


class DepIn(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    relation = serializers.ChoiceField(choices=RELATIONS)
    dateOfBirth = serializers.DateField(required=False, allow_null=True)


class EnrollIn(serializers.Serializer):
    employeeId = serializers.UUIDField()
    sumInsured = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True)
    memberId = serializers.CharField(max_length=60, required=False, allow_blank=True, default='')
    dependants = DepIn(many=True, required=False)


class InsClaimIn(serializers.Serializer):
    enrollmentId = serializers.UUIDField()
    claimNo = serializers.CharField(source='claim_no', max_length=60)
    claimDate = serializers.DateField(source='claim_date')
    claimant = serializers.CharField(max_length=20, required=False, default='self')
    amount = serializers.DecimalField(**M)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)


def enrol_out(en, full):
    o = {'id': str(en.pk), 'employee': emp_ref(en.employee), 'status': en.status, 'fromDate': en.from_date, 'toDate': en.to_date, 'sumInsured': money(en.sum_insured),
         'reviewFlag': en.review_flag, 'dependantCount': len(en.dependants)}
    if full:
        o.update({'memberId': en.member_id, 'dependants': en.dependants,
                  'claims': [{'id': str(c.pk), 'claimNo': c.claim_no, 'claimDate': c.claim_date, 'claimant': c.claimant, 'amount': money(c.amount),
                              'settledAmount': money(c.settled_amount) if c.settled_amount is not None else None, 'status': c.status,
                              'policySnapshot': c.policy_snapshot, 'note': c.note} for c in en.claims.all()]})
    return o


class InsurancePolicyViewSet(Base):
    resource = 'insurance_policy'
    model = InsurancePolicy
    related = ('entity', 'project', 'site', 'created_by', 'renewal_of')
    serializer = PolicyIn
    update_fn = plain_fn(bs.policy_update)
    transition_fn = plain_fn(bs.policy_transition)

    def search_q(self, term): return Q(document_no__icontains=term) | Q(policy_no__icontains=term) | Q(insurer__icontains=term)

    def list(self, request):
        bs.flag_expired()
        return super().list(request)

    def do_create(self, request, d):
        ren = None
        if d.get('renewalOfId'):
            ren = self._get(d.pop('renewalOfId'))
            d.setdefault('kind', ren.kind)
        else: d.pop('renewalOfId', None)
        return bs.policy_create(request.user, self.authz, self.entity(d.pop('entityId', None) or (str(ren.entity_id) if ren else None)), d, ren)

    def row(self, p):
        today = business_date()
        en = p.enrollments.filter(status='enrolled')
        return {**self.common(p), 'kind': p.kind, 'insurer': p.insurer, 'policyNo': p.policy_no, 'tpa': p.tpa, 'coverageStart': p.coverage_start,
                'coverageEnd': p.coverage_end, 'sumInsured': money(p.sum_insured), 'premium': money(p.premium), 'coversDependants': p.covers_dependants,
                'eligibleTypes': p.eligible_types, 'eligibleGrades': p.eligible_grades, 'projectOnly': p.project_only, 'notes': p.notes,
                'renewalOf': {'id': str(p.renewal_of_id), 'documentNo': p.renewal_of.document_no} if p.renewal_of_id else None,
                'members': en.count(), 'flagged': en.exclude(review_flag='').count(),
                'coverState': 'expired' if p.coverage_end < today else 'expiring' if (p.coverage_end - today).days <= 30 else 'active' if p.coverage_start <= today else 'upcoming'}

    def detail_extra(self, p):
        d = super().detail_extra(p)
        full = acc.can(self.authz, 'insurance_policy', 'view_dependants', p)
        d['canSeeDependants'] = full
        d['canEnroll'] = acc.can(self.authz, 'insurance_policy', 'enroll', p) and p.status in ('draft', 'returned', 'approved')
        d['enrollments'] = [enrol_out(e, full) for e in p.enrollments.select_related('employee').prefetch_related('claims')]
        d['eligibleNotEnrolled'] = [emp_ref(e) for e in bs.eligible_employees(p).exclude(insurance_enrollments__policy=p, insurance_enrollments__status='enrolled')[:300]]
        d['renewals'] = [{'id': str(x.pk), 'documentNo': x.document_no, 'status': x.status} for x in p.renewals.all()]
        return d

    def _post(self, pk, fn):
        o = fn(self._get(pk))
        return Response(self.out(self._get(pk), True))

    @action(detail=True, methods=['post'])
    def enroll(self, request, pk=None):
        ser = EnrollIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        p = self._get(pk)
        emp = Employee.objects.filter(pk=d['employeeId'], entity_id=p.entity_id).first()
        if not emp: raise DomainError('Unknown employee', field_errors={'employeeId': ['Invalid']})
        bs.enroll(request.user, self.authz, p, emp, d.get('sumInsured'), [dict(x) for x in d.get('dependants', [])], d.get('memberId', ''))
        return Response(self.out(self._get(pk), True))

    @action(detail=True, methods=['post'], url_path='enroll-eligible')
    def enroll_eligible(self, request, pk=None):
        n = bs.enroll_eligible(request.user, self.authz, self._get(pk))
        return Response({**self.out(self._get(pk), True), 'enrolled': n})

    @action(detail=True, methods=['post'], url_path='exit')
    def exit_member(self, request, pk=None):
        p = self._get(pk)
        en = p.enrollments.filter(pk=request.data.get('enrollmentId')).first()
        if not en: raise DomainError('Unknown member', field_errors={'enrollmentId': ['Invalid']})
        on = request.data.get('toDate')
        from datetime import date
        bs.exit_enrollment(request.user, self.authz, en, date.fromisoformat(on) if on else None, request.data.get('reason', ''))
        return Response(self.out(self._get(pk), True))

    @action(detail=True, methods=['post'])
    def claim(self, request, pk=None):
        ser = InsClaimIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        p = self._get(pk)
        en = p.enrollments.filter(pk=d.pop('enrollmentId')).first()
        if not en: raise DomainError('Unknown member', field_errors={'enrollmentId': ['Invalid']})
        bs.add_claim_ref(request.user, self.authz, en, d)
        return Response(self.out(self._get(pk), True), status=201)

    @action(detail=True, methods=['post'], url_path='claim-status')
    def claim_status(self, request, pk=None):
        p = self._get(pk)
        ref = InsuranceClaimRef.objects.filter(pk=request.data.get('claimId'), enrollment__policy=p).first()
        if not ref: raise Http404
        bs.update_claim_ref(request.user, self.authz, ref, request.data.get('status'), request.data.get('settledAmount'), request.data.get('note', ''))
        return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'], url_path='my-cover')
    def my_cover(self, request):
        ens = InsuranceEnrollment.objects.filter(employee__user=request.user, status='enrolled', policy__status='approved').select_related('policy', 'employee').prefetch_related('claims')
        return Response({'items': [{**enrol_out(e, True), 'policy': {'documentNo': e.policy.document_no, 'kind': e.policy.kind, 'insurer': e.policy.insurer,
                                                                     'policyNo': e.policy.policy_no, 'tpa': e.policy.tpa, 'coverageStart': e.policy.coverage_start,
                                                                     'coverageEnd': e.policy.coverage_end}} for e in ens]})

    @action(detail=False, methods=['get'])
    def choices(self, request):
        from .models import EMPLOYMENT_TYPES, GRADES
        return Response({'entities': self.entities(), 'projects': self.projects(), 'kinds': POLICY_KINDS, 'relations': RELATIONS, 'claimStatus': INS_CLAIM_STATUS,
                         'employmentTypes': EMPLOYMENT_TYPES, 'grades': GRADES})


# ---- evaluation ----------------------------------------------------------------------------------------------------------
class CycleIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    entityId = serializers.UUIDField(required=False)
    name = serializers.CharField(max_length=120, required=False)
    periodStart = serializers.DateField(source='period_start', required=False)
    periodEnd = serializers.DateField(source='period_end', required=False)
    selfDue = serializers.DateField(source='self_due', required=False)
    managerDue = serializers.DateField(source='manager_due', required=False)
    criteria = serializers.ListField(child=serializers.DictField(), required=False, max_length=12)
    scaleMax = serializers.IntegerField(source='scale_max', required=False)
    departments = serializers.ListField(child=serializers.CharField(max_length=30), required=False)


class ReviewCycleViewSet(Base):
    resource = 'review_cycle'
    model = ReviewCycle
    serializer = CycleIn
    update_fn = plain_fn(bs.cycle_update)
    transition_fn = plain_fn(bs.cycle_transition)

    def search_q(self, term): return Q(document_no__icontains=term) | Q(name__icontains=term)

    def do_create(self, request, d): return bs.cycle_create(request.user, self.authz, self.entity(d.pop('entityId', None)), d)

    def common(self, o):
        d = super().common(o)
        if o.status == 'approved' and acc.can(self.authz, 'review_cycle', 'approve', o): d['permittedTransitions'] = ['publish', 'sync_reviewers']
        return d

    def row(self, c):
        counts = dict(c.evaluations.values_list('status').annotate(n=Count('id')))
        return {**self.common(c), 'name': c.name, 'periodStart': c.period_start, 'periodEnd': c.period_end, 'selfDue': c.self_due, 'managerDue': c.manager_due,
                'criteria': c.criteria, 'scaleMax': c.scale_max, 'departments': c.departments, 'templateVersion': c.template_version, 'publishedAt': c.published_at,
                'counts': counts, 'total': sum(counts.values())}

    def detail_extra(self, c):
        d = super().detail_extra(c)
        d['evaluations'] = [ev_row(e, self.request.user, self.authz) for e in c.evaluations.select_related('employee', 'reviewer', 'scored_by', 'cycle')]
        return d

    @action(detail=False, methods=['get'])
    def choices(self, request):
        from .models import DEPARTMENTS
        return Response({'entities': self.entities(), 'departments': DEPARTMENTS, 'defaultCriteria': bs.DEFAULT_CRITERIA})


def ev_row(e, user, authz):
    hr = bs.is_hr(authz, e)
    show = hr or bs.is_reviewer(e, user) or e.status == 'published'
    return {'id': str(e.pk), 'cycle': {'id': str(e.cycle_id), 'name': e.cycle.name, 'documentNo': e.cycle.document_no}, 'employee': emp_ref(e.employee),
            'status': e.status, 'reviewer': user_ref(e.reviewer), 'scoredBy': user_ref(e.scored_by) if show else None,
            'weightedScore': str(e.weighted_score) if show and e.weighted_score is not None else None,
            'finalRating': str(e.final_rating) if (hr or e.status == 'published') and e.final_rating is not None else None,
            'selfSubmittedAt': e.self_submitted_at, 'publishedAt': e.published_at, 'acknowledgedAt': e.acknowledged_at, 'version': e.version}


class EvalSelfIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    goals = serializers.ListField(child=serializers.DictField(), max_length=12)
    comment = serializers.CharField(max_length=4000, required=False, allow_blank=True, default='')
    submit = serializers.BooleanField(default=False)


class EvalScoreIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    scores = serializers.DictField()
    goals = serializers.ListField(child=serializers.DictField(), required=False, max_length=12)
    comment = serializers.CharField(max_length=4000, required=False, allow_blank=True, default='')
    submit = serializers.BooleanField(default=False)


class EvaluationViewSet(ScopedViewSetMixin, viewsets.ViewSet):
    """Own evaluation · evaluations I review now · all (HR). Old reviewers lose access when the review is reassigned."""
    resource = 'review_cycle'

    def visible(self):
        u = self.request.user
        hr_entities = [g.entity_id for g in self.authz.grantables if self.authz.check('review_cycle', 'approve', entity_id=g.entity_id).allowed]
        return (Evaluation.objects.filter(cycle__org=u.org).filter(Q(employee__user=u) | Q(reviewer=u) | Q(cycle__entity_id__in=hr_entities))
                .exclude(cycle__status__in=['cancelled']).select_related('cycle', 'employee', 'reviewer', 'scored_by', 'calibrated_by'))

    def _get(self, pk):
        try: e = self.visible().filter(pk=pk).first()
        except (ValueError, TypeError): raise Http404
        if not e: raise Http404
        return e

    def list(self, request):
        qs = self.visible()
        q = request.query_params
        if q.get('mine'): qs = qs.filter(employee__user=request.user)
        if q.get('toReview'): qs = qs.filter(reviewer=request.user).exclude(employee__user=request.user)
        if q.get('cycle'): qs = qs.filter(cycle_id=q['cycle'])
        return Response({'items': [ev_row(e, request.user, self.authz) for e in qs.order_by('-cycle__period_end', 'employee__code')[:1000]], 'nextCursor': None})

    def out(self, e):
        u = self.request.user
        hr, rv, me = bs.is_hr(self.authz, e), bs.is_reviewer(e, u), bs.is_self(e, u)
        o = ev_row(e, u, self.authz)
        o.update({'criteria': e.cycle.criteria, 'scaleMax': e.cycle.scale_max, 'selfDue': e.cycle.self_due, 'managerDue': e.cycle.manager_due,
                  'cycleStatus': e.cycle.status, 'selfComment': e.self_comment})
        feedback = hr or rv or e.status == 'published'  # draft feedback stays inside the reviewer chain
        o['goals'] = e.goals if feedback else [{k: v for k, v in g.items() if k not in ('managerScore', 'managerComment')} for g in e.goals]
        if feedback: o.update({'scores': e.scores, 'managerComment': e.manager_comment, 'calibrationNote': e.calibration_note if (hr or e.status == 'published') else None})
        if hr: o.update({'reviewerHistory': e.reviewer_history, 'calibratedBy': user_ref(e.calibrated_by)})
        if hr or rv:  # HR-20: the period's end-of-day work report record for the appraisal
            from .workreport_api import summary as wr_summary
            o['workReports'] = wr_summary([e.employee], e.cycle.period_start, e.cycle.period_end, months=True)[0]
            from worktasks.automation import person_summary  # WT-2: assigned work done on time, extensions, late items
            o['workTasks'] = person_summary(e.employee.user, e.cycle.period_start, e.cycle.period_end) if e.employee.user_id else None
        o['can'] = {'self': me and e.status == 'self_review' and e.cycle.status == 'approved', 'score': rv and not me and e.status in ('self_review', 'manager_review'),
                    'calibrate': hr and not me and e.scored_by_id != u.pk and e.status == 'calibration', 'acknowledge': me and e.status == 'published' and not e.acknowledged_at,
                    'reassign': hr and e.status in ('self_review', 'manager_review')}
        return o

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk)))

    @action(detail=True, methods=['post'], url_path='self-review')
    def self_review(self, request, pk=None):
        ser = EvalSelfIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        e = bs.self_review(request.user, self._get(pk), d['expectedVersion'], d['goals'], d['comment'], d['submit'])
        return Response(self.out(self._get(e.pk)))

    @action(detail=True, methods=['post'])
    def score(self, request, pk=None):
        ser = EvalScoreIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        e = bs.manager_review(request.user, self.authz, self._get(pk), d['expectedVersion'], d['scores'], d.get('goals'), d['comment'], d['submit'])
        return Response(self.out(self._get(e.pk)))

    @action(detail=True, methods=['post'])
    def calibrate(self, request, pk=None):
        e = bs.calibrate(request.user, self.authz, self._get(pk), request.data.get('expectedVersion'), request.data.get('rating'), request.data.get('note', ''))
        return Response(self.out(self._get(e.pk)))

    @action(detail=True, methods=['post'])
    def acknowledge(self, request, pk=None):
        e = bs.acknowledge(request.user, self._get(pk), request.data.get('expectedVersion'))
        return Response(self.out(self._get(e.pk)))

    @action(detail=True, methods=['post'])
    def reassign(self, request, pk=None):
        e = self._get(pk)
        if not bs.is_hr(self.authz, e) or e.status not in ('self_review', 'manager_review'): raise Forbidden('HR reassigns open reviews')
        from iam.models import User
        new = User.objects.filter(pk=request.data.get('reviewerId'), org=request.user.org, is_active=True).first()
        if not new or new.pk == e.employee.user_id: raise DomainError('Choose another reviewer', field_errors={'reviewerId': ['Invalid']})
        bs.ev_check(e, request.data.get('expectedVersion'))
        if not (request.data.get('reason') or '').strip(): raise DomainError('Record the reason', field_errors={'reason': ['Required']})
        with transaction.atomic(): bs.reassign(request.user, e, new, request.data['reason'].strip()[:200])
        return Response(self.out(self._get(e.pk)))
