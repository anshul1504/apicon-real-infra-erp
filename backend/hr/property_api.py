"""HR-17 tenant / R&R and HR-18 parking API. Tenant PII (members, contact, ID / bank last-4) only with tenant_case.view_pii."""
from django.db.models import Q
from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.scoped import ScopedViewSetMixin
from core.models import Project
from core.services import DomainError, Forbidden, business_date
from . import access as acc
from . import property_services as pv
from .api import Base, emp_ref, plain_fn, proj_ref, user_ref
from .models import Employee
from .property_models import (TenantCase, RehabUnit, TenantAllotment, ParkingBay, ParkingAllocation, USAGE, OCCUPANCY, ELIGIBILITY, MILESTONES,
                              ALLOT_KINDS, BAY_CATEGORIES, PARTY_KINDS)

A = dict(max_digits=8, decimal_places=2)
M = dict(max_digits=10, decimal_places=2)
mask = lambda s: (s[:1] + '•' * max(len(s) - 2, 1) + s[-1:]) if s else ''


# ---- tenant cases ------------------------------------------------------------------------------------------------------
class MemberIn(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    relation = serializers.CharField(max_length=20)
    age = serializers.IntegerField(required=False, allow_null=True)


class CaseIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    entityId = serializers.UUIDField(required=False)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    surveyRef = serializers.CharField(source='survey_ref', max_length=60, required=False)
    headName = serializers.CharField(source='head_name', max_length=120, required=False)
    originStructure = serializers.CharField(source='origin_structure', max_length=60, required=False)
    originAddress = serializers.CharField(source='origin_address', max_length=300, required=False, allow_blank=True)
    chainage = serializers.CharField(max_length=30, required=False, allow_blank=True)
    ctsNo = serializers.CharField(source='cts_no', max_length=60, required=False, allow_blank=True)
    usage = serializers.ChoiceField(choices=USAGE, required=False)
    occupancy = serializers.ChoiceField(choices=OCCUPANCY, required=False)
    carpetArea = serializers.DecimalField(source='carpet_area', required=False, **A)
    occupiedSince = serializers.DateField(source='occupied_since', required=False, allow_null=True)
    cutOffDate = serializers.DateField(source='cut_off_date', required=False, allow_null=True)
    contact = serializers.CharField(max_length=20, required=False, allow_blank=True)
    idKind = serializers.CharField(source='id_kind', max_length=30, required=False, allow_blank=True)
    idLast4 = serializers.CharField(source='id_last4', max_length=4, required=False, allow_blank=True)
    bankLast4 = serializers.CharField(source='bank_last4', max_length=4, required=False, allow_blank=True)
    members = MemberIn(many=True, required=False)
    eligibility = serializers.ChoiceField(choices=ELIGIBILITY, required=False)
    eligibilityNote = serializers.CharField(source='eligibility_note', max_length=500, required=False, allow_blank=True)
    entitledUsage = serializers.ChoiceField(source='entitled_usage', choices=[''] + USAGE, required=False, allow_blank=True)
    entitledArea = serializers.DecimalField(source='entitled_area', required=False, **A)
    transitRent = serializers.DecimalField(source='transit_rent', required=False, **M)
    shiftingAllowance = serializers.DecimalField(source='shifting_allowance', required=False, **M)


def allot_ref(a):
    return {'id': str(a.pk), 'documentNo': a.document_no, 'kind': a.kind, 'status': a.status, 'unit': str(a.unit), 'unitId': str(a.unit_id),
            'overrideOf': a.override_of.document_no if a.override_of_id else None, 'approvedAt': a.approved_at, 'handedOverAt': a.handed_over_at}


class TenantCaseViewSet(Base):
    resource = 'tenant_case'
    model = TenantCase
    serializer = CaseIn
    update_fn = plain_fn(pv.case_update)
    transition_fn = plain_fn(pv.case_transition)
    export_head = ['Case', 'Project', 'Survey / PAH', 'Head of household', 'Structure', 'Chainage', 'Usage', 'Occupancy', 'Eligibility', 'Entitlement (sq m)', 'Status']

    def export_row(self, c):
        return [c.document_no, c.project.code if c.project_id else '', c.survey_ref, c.head_name, c.origin_structure, c.chainage, c.usage, c.occupancy, c.eligibility,
                c.entitled_area, c.status]

    def search_q(self, term):
        return Q(document_no__icontains=term) | Q(survey_ref__icontains=term) | Q(head_name__icontains=term) | Q(origin_structure__icontains=term) | Q(chainage__icontains=term)

    def filtered(self, act='view'):
        qs = super().filtered(act)
        q = self.request.query_params
        if q.get('eligibility'): qs = qs.filter(eligibility=q['eligibility'])
        return qs

    def do_create(self, request, d):
        d['members'] = [dict(x) for x in d.get('members', [])]
        return pv.case_create(request.user, self.authz, self.entity(d.pop('entityId', None) or (str(d['project'].entity_id) if d.get('project') else None)), d)

    def row(self, c):
        pii = acc.can(self.authz, 'tenant_case', 'view_pii', c)
        active = c.allotments.filter(status__in=['approved', 'handed_over'])
        return {**self.common(c), 'surveyRef': c.survey_ref, 'headName': c.head_name if pii else mask(c.head_name), 'originStructure': c.origin_structure, 'chainage': c.chainage,
                'ctsNo': c.cts_no, 'usage': c.usage, 'occupancy': c.occupancy, 'carpetArea': str(c.carpet_area), 'occupiedSince': c.occupied_since, 'cutOffDate': c.cut_off_date,
                'eligibility': c.eligibility, 'entitledUsage': c.entitled_usage, 'entitledArea': str(c.entitled_area), 'transitRent': str(c.transit_rent),
                'shiftingAllowance': str(c.shifting_allowance), 'milestones': c.milestones, 'approvedAt': c.approved_at, 'pii': pii,
                'allotment': allot_ref(active.select_related('unit', 'override_of').first()) if active.exists() else None}

    def detail_extra(self, c):
        d = super().detail_extra(c)
        if acc.can(self.authz, 'tenant_case', 'view_pii', c):
            d.update({'originAddress': c.origin_address, 'contact': c.contact, 'idKind': c.id_kind, 'idLast4': c.id_last4, 'bankLast4': c.bank_last4,
                      'members': c.members, 'eligibilityNote': c.eligibility_note})
        else: d['files'] = []  # identity / eligibility documents are PII
        d['allotments'] = [allot_ref(a) for a in c.allotments.select_related('unit', 'override_of')]
        d['canManage'] = acc.can(self.authz, 'tenant_case', 'manage', c)
        d['canAllot'] = c.status == 'approved' and c.eligibility == 'eligible' and acc.can(self.authz, 'tenant_allotment', 'create_draft', c)
        d['milestoneOrder'] = MILESTONES
        return d

    @action(detail=True, methods=['post'])
    def milestone(self, request, pk=None):
        from datetime import date
        on = request.data.get('on')
        c = pv.milestone(request.user, self.authz, self._get(pk), request.data.get('expectedVersion'), request.data.get('code'), date.fromisoformat(on) if on else None,
                         request.data.get('note', ''))
        return Response(self.out(self._get(c.pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        return Response({'entities': self.entities(), 'projects': self.projects(), 'usage': USAGE, 'occupancy': OCCUPANCY, 'eligibility': ELIGIBILITY,
                         'milestones': MILESTONES, 'manualMilestones': pv.MANUAL_MILESTONES, 'relations': pv.RELATIONS})


# ---- rehab units -------------------------------------------------------------------------------------------------------
class UnitIn(serializers.Serializer):
    projectId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(required=False)
    building = serializers.CharField(max_length=60, required=False)
    unitNo = serializers.CharField(source='unit_no', max_length=30, required=False)
    floor = serializers.CharField(max_length=10, required=False, allow_blank=True)
    usage = serializers.ChoiceField(choices=USAGE, required=False)
    carpetArea = serializers.DecimalField(source='carpet_area', required=False, **A)
    blocked = serializers.BooleanField(required=False)
    blockedReason = serializers.CharField(source='blocked_reason', max_length=200, required=False, allow_blank=True)


def unit_out(u):
    a = u.allotments.filter(status__in=['approved', 'handed_over', 'in_review']).select_related('case').order_by('-created_at')
    return {'id': str(u.pk), 'projectId': str(u.project_id), 'project': u.project.code, 'building': u.building, 'unitNo': u.unit_no, 'label': str(u), 'floor': u.floor,
            'usage': u.usage, 'carpetArea': str(u.carpet_area), 'status': u.status, 'blockedReason': u.blocked_reason, 'version': u.version,
            'allotments': [{'id': str(x.pk), 'documentNo': x.document_no, 'kind': x.kind, 'status': x.status, 'case': x.case.document_no} for x in a]}


class RehabUnitViewSet(ScopedViewSetMixin, viewsets.ViewSet):
    """Units are scoped like the cases of their project."""
    resource = 'tenant_case'

    def _units(self):
        projects = Project.objects.filter(org=self.request.user.org).filter(self.authz.scope_q('tenant_case', 'view', entity_field='entity_id', project_field='id', site_field=None, owner_field=None))
        qs = RehabUnit.objects.filter(project__in=projects).select_related('project')
        p = self.request.query_params
        if p.get('project'): qs = qs.filter(project_id=p['project'])
        if p.get('status'): qs = qs.filter(status=p['status'])
        if p.get('usage'): qs = qs.filter(usage=p['usage'])
        return qs

    def list(self, request): return Response({'items': [unit_out(u) for u in self._units()[:2000]], 'nextCursor': None})

    def retrieve(self, request, pk=None):
        u = self._units().filter(pk=pk).first()
        if not u: raise Http404
        return Response(unit_out(u))

    def create(self, request):
        ser = UnitIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        p = Project.objects.filter(pk=d.pop('projectId', None), org=request.user.org).first()
        if not p: raise DomainError('Choose the project', field_errors={'projectId': ['Required']})
        return Response(unit_out(pv.unit_save(request.user, self.authz, p, d)), status=201)

    def partial_update(self, request, pk=None):
        u = self._units().filter(pk=pk).first()
        if not u: raise Http404
        ser = UnitIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        d.pop('projectId', None)
        d['expected_version'] = d.pop('expectedVersion', None)
        return Response(unit_out(pv.unit_save(request.user, self.authz, u.project, d, u)))


# ---- allotments --------------------------------------------------------------------------------------------------------
class AllotIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    caseId = serializers.UUIDField(required=False)
    unitId = serializers.UUIDField(required=False)
    kind = serializers.ChoiceField(choices=ALLOT_KINDS, required=False)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)
    overrideReason = serializers.CharField(source='override_reason', max_length=500, required=False, allow_blank=True)
    lotteryRef = serializers.CharField(source='lottery_ref', max_length=60, required=False, allow_blank=True)


class AllotmentViewSet(Base):
    resource = 'tenant_allotment'
    model = TenantAllotment
    related = ('entity', 'project', 'site', 'created_by', 'case', 'unit', 'override_of')
    serializer = AllotIn
    transition_fn = plain_fn(pv.allot_transition)
    export_head = ['Allotment', 'Case', 'Survey / PAH', 'Unit', 'Kind', 'Override of', 'Status', 'Handed over']

    def export_row(self, a): return [a.document_no, a.case.document_no, a.case.survey_ref, str(a.unit), a.kind, a.override_of.document_no if a.override_of_id else '', a.status, a.handed_over_at or '']

    def search_q(self, term): return Q(document_no__icontains=term) | Q(case__document_no__icontains=term) | Q(case__survey_ref__icontains=term) | Q(unit__unit_no__icontains=term)

    def common(self, o):
        d = super().common(o)
        d['permittedTransitions'] = pv.allot_transitions(o, self.authz, self.request.user)
        return d

    def row(self, a):
        pii = acc.can(self.authz, 'tenant_case', 'view_pii', a.case)
        return {**self.common(a), 'case': {'id': str(a.case_id), 'documentNo': a.case.document_no, 'surveyRef': a.case.survey_ref,
                                           'headName': a.case.head_name if pii else mask(a.case.head_name), 'entitledArea': str(a.case.entitled_area),
                                           'entitledUsage': a.case.entitled_usage},
                'unit': {'id': str(a.unit_id), 'label': str(a.unit), 'usage': a.unit.usage, 'carpetArea': str(a.unit.carpet_area), 'status': a.unit.status},
                'kind': a.kind, 'reason': a.reason, 'overrideOf': allot_ref(a.override_of) if a.override_of_id else None, 'overrideReason': a.override_reason,
                'lotteryRef': a.lottery_ref, 'approvedAt': a.approved_at, 'handedOverAt': a.handed_over_at, 'handoverNote': a.handover_note, 'supersededAt': a.superseded_at}

    def detail_extra(self, a):
        d = super().detail_extra(a)
        d['conflicts'] = [allot_ref(x) for x in pv.conflicts(a)] if a.status in ('draft', 'returned', 'in_review') else []
        d['overriddenBy'] = [allot_ref(x) for x in a.overridden_by.all()]
        return d

    def do_create(self, request, d):
        c = TenantCase.objects.filter(pk=d.get('caseId'), org=request.user.org).filter(acc.visible_q(self.authz, 'tenant_case')).first()
        if not c: raise DomainError('Unknown case', field_errors={'caseId': ['Invalid']})
        u = RehabUnit.objects.filter(pk=d.get('unitId'), project_id=c.project_id).first()
        if not u: raise DomainError('Choose a unit of the case project', field_errors={'unitId': ['Invalid']})
        return pv.allot_create(request.user, self.authz, c, u, d)

    def partial_update(self, request, pk=None):
        ser = AllotIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        a = self._get(pk)
        if d.get('unitId'):
            d['unit'] = RehabUnit.objects.filter(pk=d.pop('unitId'), project_id=a.project_id).first()
            if not d['unit']: raise DomainError('Choose a unit of the case project', field_errors={'unitId': ['Invalid']})
        o = pv.allot_update(request.user, self.authz, a, d.pop('expectedVersion', None), d)
        return Response(self.out(self._get(o.pk), True))


# ---- parking -----------------------------------------------------------------------------------------------------------
class BayIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(required=False)
    entityId = serializers.UUIDField(required=False)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    building = serializers.CharField(max_length=60, required=False)
    level = serializers.CharField(max_length=20, required=False, allow_blank=True)
    code = serializers.CharField(max_length=20, required=False)
    category = serializers.ChoiceField(choices=BAY_CATEGORIES, required=False)
    covered = serializers.BooleanField(required=False)
    evCharger = serializers.BooleanField(source='ev_charger', required=False)
    isActive = serializers.BooleanField(source='is_active', required=False)
    notes = serializers.CharField(max_length=200, required=False, allow_blank=True)


def bay_out(b, state=None, allocs=()):
    return {'id': str(b.pk), 'entityId': str(b.entity_id), 'projectId': str(b.project_id) if b.project_id else None, 'project': b.project.code if b.project_id else 'HO',
            'siteId': str(b.site_id) if b.site_id else None, 'building': b.building, 'level': b.level, 'code': b.code, 'category': b.category, 'covered': b.covered,
            'evCharger': b.ev_charger, 'isActive': b.is_active, 'notes': b.notes, 'version': b.version, 'state': state,
            'allocations': [{'id': str(a.pk), 'documentNo': a.document_no, 'status': a.status, 'party': a.party_name, 'vehicleNo': a.vehicle_no, 'start': a.start_date,
                             'end': a.end_date} for a in allocs]}


class AllocIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    bayId = serializers.UUIDField(required=False)
    partyKind = serializers.ChoiceField(source='party_kind', choices=PARTY_KINDS, required=False)
    employeeId = serializers.UUIDField(required=False, allow_null=True)
    tenantCaseId = serializers.UUIDField(required=False, allow_null=True)
    partyName = serializers.CharField(source='party_name', max_length=120, required=False, allow_blank=True)
    vehicleNo = serializers.CharField(source='vehicle_no', max_length=20, required=False)
    vehicleKind = serializers.ChoiceField(source='vehicle_kind', choices=pv.VEHICLE_KINDS, required=False)
    startDate = serializers.DateField(source='start_date', required=False)
    endDate = serializers.DateField(source='end_date', required=False)
    purpose = serializers.CharField(max_length=300, required=False, allow_blank=True)


class AllocAct(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.CharField(max_length=20)
    note = serializers.CharField(max_length=4000, required=False, allow_blank=True, default='')
    endDate = serializers.DateField(required=False)


class ParkingViewSet(Base):
    resource = 'parking_allocation'
    model = ParkingAllocation
    related = ('entity', 'project', 'site', 'created_by', 'bay', 'employee')
    serializer = AllocIn
    export_head = ['Allocation', 'Bay', 'Building', 'Party', 'Vehicle', 'From', 'To', 'Status']

    def export_row(self, a): return [a.document_no, a.bay.code, a.bay.building, a.party_name, a.vehicle_no, a.start_date, a.end_date, a.status]

    def search_q(self, term): return Q(document_no__icontains=term) | Q(vehicle_no__icontains=term.replace(' ', '').upper()) | Q(party_name__icontains=term) | Q(bay__code__icontains=term)

    def filtered(self, act='view'):
        qs = super().filtered(act)
        q = self.request.query_params
        if q.get('mine'): qs = qs.filter(employee__user=self.request.user)
        if q.get('bay'): qs = qs.filter(bay_id=q['bay'])
        return qs

    def common(self, o):
        d = super().common(o)
        d['permittedTransitions'] = pv.alloc_transitions(o, self.authz, self.request.user)
        return d

    def row(self, a):
        return {**self.common(a), 'bay': {'id': str(a.bay_id), 'code': a.bay.code, 'building': a.bay.building, 'level': a.bay.level, 'category': a.bay.category},
                'partyKind': a.party_kind, 'employee': emp_ref(a.employee), 'tenantCase': {'id': str(a.tenant_case_id), 'documentNo': a.tenant_case.document_no} if a.tenant_case_id else None, 'partyName': a.party_name, 'vehicleNo': a.vehicle_no, 'vehicleKind': a.vehicle_kind,
                'startDate': a.start_date, 'endDate': a.end_date, 'purpose': a.purpose, 'approvedAt': a.approved_at, 'releasedAt': a.released_at}

    def detail_extra(self, a):
        d = super().detail_extra(a)
        d['history'] = a.history
        d['overlaps'] = [{'documentNo': x.document_no, 'party': x.party_name, 'start': x.start_date, 'end': x.end_date}
                         for x in pv.overlaps(a.bay_id, a.start_date, a.end_date, exclude=a.pk)] if a.status in ('draft', 'returned', 'in_review') else []
        return d

    def _bays(self, act='view'):
        q = self.authz.scope_q('parking_allocation', act, site_field=None, owner_field=None) | Q(project__isnull=True, entity_id__in=[g.entity_id for g in self.authz.grantables if self.authz.check('parking_allocation', act, entity_id=g.entity_id).allowed])
        return ParkingBay.objects.filter(org=self.request.user.org).filter(q).select_related('project', 'site')

    def resolve(self, d):
        d = self.place(d)
        if 'employeeId' in d:
            pk = d.pop('employeeId')
            d['employee'] = Employee.objects.filter(pk=pk, org=self.request.user.org).first() if pk else None
            if pk and not d['employee']: raise DomainError('Unknown employee', field_errors={'employeeId': ['Invalid']})
            if d['employee'] and d['employee'].user_id != self.request.user.pk and not acc.can(self.authz, 'employee', 'view', d['employee']):
                raise DomainError('Unknown employee', field_errors={'employeeId': ['Invalid']})
        if 'tenantCaseId' in d:
            pk = d.pop('tenantCaseId')
            d['tenant_case'] = TenantCase.objects.filter(pk=pk, org=self.request.user.org).first() if pk else None
            if pk and (not d['tenant_case'] or not acc.can(self.authz, 'tenant_case', 'view', d['tenant_case'])):  # cannot act for a case you are not assigned to
                raise DomainError('Unknown R&R case', field_errors={'tenantCaseId': ['Invalid']})
        if 'bayId' in d:
            d['bay'] = ParkingBay.objects.filter(pk=d.pop('bayId'), org=self.request.user.org, is_active=True).first()
            if not d['bay']: raise DomainError('Choose a bay', field_errors={'bayId': ['Invalid']})
        return d

    def do_create(self, request, d):
        bay = d.pop('bay', None)
        if not bay: raise DomainError('Choose a bay', field_errors={'bayId': ['Required']})
        if d.get('party_kind', 'employee') == 'employee' and not d.get('employee'):
            from .time_services import my_employee
            d['employee'] = my_employee(request.user)
        return pv.alloc_create(request.user, self.authz, bay, d)

    def partial_update(self, request, pk=None):
        ser = AllocIn(data=request.data, partial=True); ser.is_valid(raise_exception=True)
        d = self.resolve(dict(ser.validated_data))
        o = pv.alloc_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d)
        return Response(self.out(self._get(o.pk), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = AllocAct(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        o = pv.alloc_transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note'], d.get('endDate'))
        return Response(self.out(self._get(o.pk), True))

    @action(detail=False, methods=['get'])
    def bays(self, request):
        from datetime import date
        q = request.query_params
        s = date.fromisoformat(q['from']) if q.get('from') else business_date()
        e = date.fromisoformat(q['to']) if q.get('to') else s
        if e < s: raise DomainError('“To” is before “from”', field_errors={'to': ['Invalid']})
        out = []
        ents = {b.entity_id for b in self._bays()}
        allowed = set(self._bays().values_list('pk', flat=True))
        for eid in ents:
            for b, state, al in pv.availability(eid, s, e, q.get('project') or None, q.get('category') or None, q.get('building') or None):
                if b.pk in allowed and (not q.get('free') or state == 'free'): out.append(bay_out(b, state, al))
        return Response({'from': s, 'to': e, 'items': out})

    @action(detail=False, methods=['post'], url_path='bay')
    def bay_save(self, request):
        ser = BayIn(data=request.data); ser.is_valid(raise_exception=True); d = self.place(dict(ser.validated_data))
        pk = request.data.get('id')
        bay = ParkingBay.objects.filter(pk=pk, org=request.user.org).first() if pk else None
        if pk and not bay: raise Http404
        ent = bay.entity if bay else self.entity(d.pop('entityId', None))
        d.pop('entityId', None)
        d['expected_version'] = d.pop('expectedVersion', None)
        b = pv.bay_save(request.user, self.authz, ent, d, bay)
        return Response(bay_out(b), status=200 if bay else 201)

    @action(detail=False, methods=['get'])
    def choices(self, request):
        from .time_services import my_employee
        me = my_employee(request.user)
        ents = self.entities()
        return Response({'entities': ents, 'projects': self.projects(), 'categories': BAY_CATEGORIES, 'partyKinds': PARTY_KINDS, 'vehicleKinds': pv.VEHICLE_KINDS,
                         'me': emp_ref(me), 'staff': self.employees() if any(self.authz.check('parking_allocation', 'manage', entity_id=e['id']).allowed for e in ents) else [],
                         'canManage': any(self.authz.check('parking_allocation', 'manage', entity_id=e['id']).allowed for e in ents),
                         'buildings': sorted(set(self._bays().values_list('building', flat=True))),
                         # R&R households eligible for a bay: verified, unit allotted, visible to this user (document no. only, no PII)
                         'tenantCases': [{'id': str(c.pk), 'documentNo': c.document_no, 'project': c.project.code if c.project_id else ''}
                                         for c in TenantCase.objects.filter(self.authz.scope_q('tenant_case', 'view'), org=request.user.org, status='approved',
                                                                           allotments__status__in=['approved', 'handed_over']).distinct().select_related('project')[:300]]})
