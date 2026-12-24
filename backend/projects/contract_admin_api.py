"""Govt contract administration API: terms, EOT / LD, IE-AE inspections, advances, price indices and PV claims."""
from decimal import Decimal
from functools import cached_property

from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.models import Project
from core.services import DomainError
from iam.authz import Authz
from workflow import engine

from . import contract_admin as svc, dlp
from .budgets import _plain
from .models import (AdvanceRecovery, ContractAdvance, ContractSecurity, ContractTerms, EotClaim, InspectionObservation, InspectionVisit, LdEntry,
                     PriceIndex, PriceVariationClaim, WbsNode)

D0 = Decimal('0')
P = dict(max_digits=18, decimal_places=2)


class TermsIn(serializers.Serializer):
    ldBasis = serializers.ChoiceField(choices=['day', 'week'], source='ld_basis', required=False)
    ldRatePct = serializers.DecimalField(max_digits=6, decimal_places=3, source='ld_rate_pct', required=False)
    ldCapPct = serializers.DecimalField(max_digits=5, decimal_places=2, source='ld_cap_pct', required=False)
    mobAdvancePct = serializers.DecimalField(max_digits=5, decimal_places=2, source='mob_advance_pct', required=False)
    machineryAdvancePct = serializers.DecimalField(max_digits=5, decimal_places=2, source='machinery_advance_pct', required=False)
    advanceInterestPct = serializers.DecimalField(max_digits=5, decimal_places=2, source='advance_interest_pct', required=False)
    recoveryStartPct = serializers.DecimalField(max_digits=5, decimal_places=2, source='recovery_start_pct', required=False)
    recoveryEndPct = serializers.DecimalField(max_digits=5, decimal_places=2, source='recovery_end_pct', required=False)
    retentionPct = serializers.DecimalField(max_digits=5, decimal_places=2, source='retention_pct', required=False)
    dlpMonths = serializers.IntegerField(min_value=0, max_value=240, source='dlp_months', required=False)
    pvFixedPct = serializers.DecimalField(max_digits=5, decimal_places=2, source='pv_fixed_pct', required=False)
    pvBaseDate = serializers.DateField(source='pv_base_date', required=False, allow_null=True)
    pvComponents = serializers.ListField(child=serializers.DictField(), source='pv_components', required=False)
    notes = serializers.CharField(max_length=5000, required=False, allow_blank=True)


class Decision(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.CharField(max_length=20)
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default='')
    clientRef = serializers.CharField(max_length=200, required=False, source='client_ref')
    decisionRef = serializers.CharField(max_length=200, required=False, source='decision_ref')
    on = serializers.DateField(required=False)
    grantedDays = serializers.IntegerField(min_value=0, required=False, source='granted_days')
    withLd = serializers.BooleanField(required=False, source='with_ld')
    withPv = serializers.BooleanField(required=False, source='with_pv')


def name_of(u):
    return (u.get_full_name() or u.username) if u else None


def acts(obj, authz, user, extra=()):
    a = []
    if obj.status in svc.EDITABLE and authz.can(obj.RESOURCE, 'submit', obj).allowed:
        a += ['submit', 'cancel']
    if obj.status == 'in_review' and engine.eligible_task(obj, user, authz)[0]:
        a += ['approve', 'return', 'reject']
    return a + [x for x in extra]


def base(obj, authz, user, extra=()):
    return {'id': str(obj.pk), 'documentNo': obj.document_no, 'status': obj.status, 'version': obj.version, 'projectId': str(obj.project_id),
            'entityId': str(obj.entity_id), 'createdBy': name_of(obj.created_by), 'createdAt': obj.created_at, 'approvals': engine.history(obj),
            'permittedTransitions': acts(obj, authz, user, extra), 'canEdit': obj.status in svc.EDITABLE and authz.can(obj.RESOURCE, 'edit_draft', obj).allowed}


def terms_out(t, authz, user):
    return _plain({**base(t, authz, user), 'revision': t.revision, 'agreementNo': t.agreement.agreement_no, 'ldBasis': t.ld_basis, 'ldRatePct': t.ld_rate_pct,
                   'ldCapPct': t.ld_cap_pct, 'mobAdvancePct': t.mob_advance_pct, 'machineryAdvancePct': t.machinery_advance_pct, 'advanceInterestPct': t.advance_interest_pct,
                   'recoveryStartPct': t.recovery_start_pct, 'recoveryEndPct': t.recovery_end_pct, 'retentionPct': t.retention_pct, 'dlpMonths': t.dlp_months,
                   'pvFixedPct': t.pv_fixed_pct, 'pvBaseDate': t.pv_base_date, 'pvComponents': t.pv_components, 'notes': t.notes})


def eot_out(e, authz, user):
    extra = []
    if authz.can(e.RESOURCE, 'edit_draft', e).allowed:
        extra = ['submit_client'] if e.status == 'approved' else ['decision'] if e.status == 'with_client' else []
    return _plain({**base(e, authz, user, extra), 'cause': e.cause, 'hindranceFrom': e.hindrance_from, 'hindranceTo': e.hindrance_to, 'claimedDays': e.claimed_days,
                   'justification': e.justification, 'hindrance': e.hindrance_snapshot or svc.hindrances(e.project, e.hindrance_from, e.hindrance_to),
                   'clientRef': e.client_ref, 'submittedToClientOn': e.submitted_to_client_on, 'grantedDays': e.granted_days, 'withLd': e.with_ld, 'withPv': e.with_pv,
                   'decisionRef': e.decision_ref, 'decidedOn': e.decided_on})


def visit_out(v, authz, user):
    return {'id': str(v.pk), 'documentNo': v.document_no, 'status': v.status, 'projectId': str(v.project_id), 'entityId': str(v.entity_id), 'visitDate': v.visit_date,
            'inspector': v.inspector, 'inspectorOrg': v.inspector_org, 'kind': v.kind, 'wbs': v.wbs.code if v.wbs_id else None, 'location': v.location,
            'summary': v.summary, 'letterRef': v.letter_ref, 'holdPointReleased': v.hold_point_released, 'createdBy': name_of(v.created_by),
            'observations': [{'id': str(o.pk), 'seq': o.seq, 'severity': o.severity, 'description': o.description, 'requiredAction': o.required_action,
                              'dueDate': o.due_date, 'status': o.status, 'response': o.response, 'respondedBy': name_of(o.responded_by), 'respondedAt': o.responded_at,
                              'closureRef': o.closure_ref, 'closedBy': name_of(o.closed_by), 'closedAt': o.closed_at} for o in v.observations.select_related('responded_by', 'closed_by')],
            'permissions': {'respond': authz.can(v.RESOURCE, 'respond', v).allowed, 'close': authz.can(v.RESOURCE, 'close', v).allowed}}


def adv_out(a, authz, user):
    return _plain({**base(a, authz, user, ['recover'] if a.status == 'approved' and authz.can(a.RESOURCE, 'recover', a).allowed else []), 'kind': a.kind, 'amount': a.amount,
                   'receivedOn': a.received_on, 'clientRef': a.client_ref, 'security': a.security.instrument_no if a.security_id else None, 'interestPct': a.interest_pct,
                   'recoveryStartPct': a.recovery_start_pct, 'recoveryEndPct': a.recovery_end_pct, 'position': svc.advance_position(a),
                   'recoveries': [{'billRef': r.bill_ref, 'billDate': r.bill_date, 'workValue': r.cumulative_work_value, 'principal': r.principal, 'interest': r.interest,
                                   'expectedCumulative': r.expected_cumulative, 'by': name_of(r.actor)} for r in a.recoveries.select_related('actor')]})


def pv_out(c, authz, user):
    return _plain({**base(c, authz, user), 'period': c.period, 'billRef': c.bill_ref, 'workValue': c.work_value, 'excludedNote': c.excluded_note,
                   'computation': c.computation, 'amount': c.amount})


class Base(viewsets.ViewSet):
    @cached_property
    def authz(self):
        return Authz(self.request.user)

    def project(self, pk, resource='contract_terms'):
        p = Project.objects.filter(pk=pk, org=self.request.user.org).first()
        if not p or not any(self.authz.check(r, 'view', entity_id=p.entity_id, project_id=p.pk).allowed for r in ('contract_terms', 'eot', 'ie_inspection', 'contract_advance', 'price_variation')):
            raise Http404
        return p

    def doc(self, model, pk):
        o = model.objects.filter(pk=pk, org=self.request.user.org).filter(self.authz.scope_q(model.RESOURCE, 'view')).first()
        if not o:
            raise Http404
        return o

    def can(self, p, resource, action='view'):
        return self.authz.check(resource, action, entity_id=p.entity_id, project_id=p.pk).allowed


class ProjectContractViewSet(Base):
    def retrieve(self, request, pk=None):
        p = self.project(pk)
        u, a = request.user, self.authz
        sq = lambda m: m.objects.filter(project=p).filter(a.scope_q(m.RESOURCE, 'view')).order_by('-created_at')
        terms = list(sq(ContractTerms).select_related('agreement', 'created_by'))
        probe = lambda m: a.can(m.RESOURCE, 'create_draft', m(org_id=p.org_id, entity_id=p.entity_id, project=p, created_by=u)).allowed
        return Response({'project': {'id': str(p.pk), 'code': p.code, 'status': p.status},
                         'terms': [terms_out(t, a, u) for t in terms], 'ld': _plain(svc.ld_position(p)) if self.can(p, 'eot') else None,
                         'ldEntries': _plain([{'kind': e.kind, 'amount': e.amount, 'billRef': e.bill_ref, 'on': e.on, 'note': e.note, 'by': name_of(e.actor)}
                                              for e in LdEntry.objects.filter(project=p).select_related('actor').order_by('-on')]) if self.can(p, 'eot') else [],
                         'eot': [eot_out(e, a, u) for e in sq(EotClaim).select_related('project', 'created_by')],
                         'visits': [visit_out(v, a, u) for v in sq(InspectionVisit).select_related('wbs', 'created_by')],
                         'advances': [adv_out(x, a, u) for x in sq(ContractAdvance).select_related('security', 'created_by')],
                         'pv': [pv_out(c, a, u) for c in sq(PriceVariationClaim).select_related('created_by')],
                         'securities': [{'id': str(s.pk), 'label': f'{s.instrument_no} · {s.kind}'} for s in ContractSecurity.objects.filter(project=p, status='active')],
                         'wbs': [{'id': str(w.pk), 'code': w.code, 'name': w.name} for w in WbsNode.objects.filter(project=p, is_active=True).order_by('code')],
                         'permissions': {'terms': probe(ContractTerms), 'eot': probe(EotClaim), 'ld': self.can(p, 'eot', 'edit_draft'), 'visit': probe(InspectionVisit),
                                         'advance': probe(ContractAdvance), 'pv': probe(PriceVariationClaim)},
                         'causes': svc.EOT_CAUSES, 'dlp': _plain(dlp.position(p)), 'canRecordCompletion': self.can(p, 'contract_terms', 'create_draft')})

    @action(detail=True, methods=['post'])
    def completion(self, request, pk=None):
        """⭐ Record the client's completion certificate (starts DLP), retention released so far, or close the DLP."""
        from datetime import date as _d
        from decimal import Decimal, InvalidOperation
        from core.services import audit
        from .models import ProjectCompletion
        p = self.project(pk)
        if not self.can(p, 'contract_terms', 'create_draft'): raise Http404
        d = request.data
        try:
            on = _d.fromisoformat(str(d.get('completedOn'))[:10])
            rel = Decimal(str(d.get('retentionReleased') or 0))
            closed = _d.fromisoformat(str(d['closedOn'])[:10]) if d.get('closedOn') else None
        except (ValueError, InvalidOperation): raise DomainError('Enter the completion date and amounts correctly', field_errors={'completedOn': ['Invalid']})
        if not str(d.get('certificateRef') or '').strip(): raise DomainError('Enter the completion certificate reference', field_errors={'certificateRef': ['Required']})
        c, _ = ProjectCompletion.objects.update_or_create(project=p, defaults={'completed_on': on, 'certificate_ref': str(d['certificateRef'])[:200],
                                                                              'issued_by': str(d.get('issuedBy') or '')[:200], 'retention_released': rel,
                                                                              'dlp_closed_on': closed, 'recorded_by': request.user})
        audit('project.completion_recorded', actor=request.user, org_id=p.org_id, object_type='project', object_id=str(p.pk),
              data={'completedOn': str(on), 'certificateRef': c.certificate_ref, 'closedOn': str(closed) if closed else None})
        return Response(_plain(dlp.position(p)))

    @action(detail=True, methods=['post'])
    def terms(self, request, pk=None):
        s = TermsIn(data=request.data)
        s.is_valid(raise_exception=True)
        t = svc.terms_create(request.user, self.authz, self.project(pk), dict(s.validated_data))
        return Response(terms_out(t, self.authz, request.user), status=201)

    @action(detail=True, methods=['post'])
    def eot(self, request, pk=None):
        class In(serializers.Serializer):
            cause = serializers.ChoiceField(choices=svc.EOT_CAUSES)
            hindranceFrom = serializers.DateField(source='hindrance_from')
            hindranceTo = serializers.DateField(source='hindrance_to')
            claimedDays = serializers.IntegerField(min_value=1, source='claimed_days')
            justification = serializers.CharField(max_length=10000)
        s = In(data=request.data)
        s.is_valid(raise_exception=True)
        e = svc.eot_create(request.user, self.authz, self.project(pk), dict(s.validated_data))
        return Response(eot_out(e, self.authz, request.user), status=201)

    @action(detail=True, methods=['get'])
    def hindrances(self, request, pk=None):
        from datetime import date
        p = self.project(pk)
        try:
            frm, to = date.fromisoformat(request.query_params['from']), date.fromisoformat(request.query_params['to'])
        except (KeyError, ValueError):
            raise DomainError('Give from and to dates', field_errors={'from': ['Required']})
        return Response(svc.hindrances(p, frm, to))

    @action(detail=True, methods=['post'])
    def ld(self, request, pk=None):
        class In(serializers.Serializer):
            kind = serializers.ChoiceField(choices=['levied', 'withheld', 'released'])
            amount = serializers.DecimalField(**P, min_value=Decimal('0.01'))
            billRef = serializers.CharField(max_length=100)
            on = serializers.DateField()
            note = serializers.CharField(max_length=1000, required=False, allow_blank=True, default='')
        s = In(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        svc.ld_record(request.user, self.authz, self.project(pk), d['kind'], d['amount'], d['billRef'], d['on'], d['note'])
        return Response(_plain(svc.ld_position(self.project(pk))), status=201)

    @action(detail=True, methods=['post'])
    def visits(self, request, pk=None):
        return self._visit(request, pk)

    @idempotent
    def _visit(self, request, pk=None):
        class Obs(serializers.Serializer):
            severity = serializers.ChoiceField(choices=['minor', 'major', 'critical'])
            description = serializers.CharField(max_length=5000)
            requiredAction = serializers.CharField(max_length=5000, required=False, allow_blank=True, source='required_action')
            dueDate = serializers.DateField(required=False, allow_null=True, source='due_date')

        class In(serializers.Serializer):
            visitDate = serializers.DateField(source='visit_date')
            inspector = serializers.CharField(max_length=200)
            inspectorOrg = serializers.ChoiceField(choices=['IE', 'AE', 'client', 'third_party'], source='inspector_org')
            kind = serializers.ChoiceField(choices=['routine', 'stage', 'hold_point', 'test_witness', 'joint_measurement'])
            wbsId = serializers.UUIDField(required=False, allow_null=True)
            location = serializers.CharField(max_length=300, required=False, allow_blank=True)
            summary = serializers.CharField(max_length=10000, required=False, allow_blank=True)
            letterRef = serializers.CharField(max_length=200, required=False, allow_blank=True, source='letter_ref')
            holdPointReleased = serializers.BooleanField(required=False, allow_null=True, source='hold_point_released')
            observations = Obs(many=True, default=list)
        p = self.project(pk)
        s = In(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        w = d.pop('wbsId', None)
        d['wbs'] = WbsNode.objects.filter(pk=w).first() if w else None
        obs = [dict(o) for o in d.pop('observations')]
        v = svc.visit_create(request.user, self.authz, p, d, obs)
        return Response(visit_out(v, self.authz, request.user), status=201)

    @action(detail=True, methods=['post'])
    def advances(self, request, pk=None):
        class In(serializers.Serializer):
            kind = serializers.ChoiceField(choices=['mobilisation', 'machinery'])
            amount = serializers.DecimalField(**P, min_value=Decimal('0.01'))
            receivedOn = serializers.DateField(source='received_on')
            clientRef = serializers.CharField(max_length=200, source='client_ref')
            securityId = serializers.UUIDField(required=False, allow_null=True)
        p = self.project(pk)
        s = In(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        sid = d.pop('securityId', None)
        d['security'] = ContractSecurity.objects.filter(pk=sid).first() if sid else None
        adv = svc.advance_create(request.user, self.authz, p, d)
        return Response(adv_out(adv, self.authz, request.user), status=201)

    @action(detail=True, methods=['post'], url_path='pv-claims')
    def pv_claims(self, request, pk=None):
        class In(serializers.Serializer):
            period = serializers.RegexField(r'^\d{4}-\d{2}$')
            billRef = serializers.CharField(max_length=100)
            workValue = serializers.DecimalField(**P)
            excludedNote = serializers.CharField(max_length=1000, required=False, allow_blank=True, default='')
        s = In(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        c = svc.pv_create(request.user, self.authz, self.project(pk), d['period'], d['billRef'], d['workValue'], d['excludedNote'])
        return Response(pv_out(c, self.authz, request.user), status=201)


class ContractDocViewSet(Base):
    """Transitions / actions on contract-administration documents, addressed by kind."""
    MODELS = {'terms': ContractTerms, 'eot': EotClaim, 'advance': ContractAdvance, 'pv': PriceVariationClaim}
    OUT = {'terms': terms_out, 'eot': eot_out, 'advance': adv_out, 'pv': pv_out}

    def _kind(self, kind):
        if kind not in self.MODELS:
            raise Http404
        return self.MODELS[kind]

    def retrieve(self, request, pk=None, kind=None):
        return Response(self.OUT[kind](self.doc(self._kind(kind), pk), self.authz, request.user))

    def partial_update(self, request, pk=None, kind=None):
        if kind != 'terms':
            raise Http404
        s = TermsIn(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        t = svc.terms_update(request.user, self.authz, self.doc(ContractTerms, pk), request.data.get('expectedVersion'), dict(s.validated_data))
        return Response(terms_out(t, self.authz, request.user))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None, kind=None):
        s = Decision(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        obj = self.doc(self._kind(kind), pk)
        act, ver, note = d.pop('action'), d.pop('expectedVersion'), d.pop('note')
        if kind == 'terms':
            obj = svc.terms_transition(request.user, self.authz, obj, act, ver, note)
        elif kind == 'eot':
            obj = svc.eot_transition(request.user, self.authz, obj, act, ver, note, **d)
        elif kind == 'advance':
            obj = svc.advance_transition(request.user, self.authz, obj, act, ver, note)
        else:
            obj = svc.pv_transition(request.user, self.authz, obj, act, ver, note)
        return Response(self.OUT[kind](obj, self.authz, request.user))

    @action(detail=True, methods=['post'])
    def recover(self, request, pk=None, kind=None):
        if kind != 'advance':
            raise Http404

        class In(serializers.Serializer):
            billRef = serializers.CharField(max_length=100)
            billDate = serializers.DateField()
            workValue = serializers.DecimalField(**P, min_value=D0)
            principal = serializers.DecimalField(**P, min_value=D0)
            interest = serializers.DecimalField(**P, min_value=D0, default=D0)
        s = In(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        adv = self.doc(ContractAdvance, pk)
        svc.advance_recover(request.user, self.authz, adv, d['billRef'], d['billDate'], d['workValue'], d['principal'], d['interest'])
        return Response(adv_out(adv, self.authz, request.user))


class ObservationViewSet(Base):
    @action(detail=True, methods=['post'])
    def act(self, request, pk=None):
        o = InspectionObservation.objects.filter(pk=pk, visit__org=request.user.org).select_related('visit').first()
        if not o or not self.authz.can('ie_inspection', 'view', o.visit).allowed:
            raise Http404
        svc.observation_act(request.user, self.authz, o, str(request.data.get('action', '')), str(request.data.get('text', '')), str(request.data.get('ref', '')))
        return Response(visit_out(o.visit, self.authz, request.user))


class PriceIndexViewSet(Base):
    def list(self, request):
        return Response({'items': [{'series': i.series, 'month': i.month, 'value': f'{i.value.normalize():f}', 'source': i.source, 'by': name_of(i.created_by)}
                                   for i in PriceIndex.objects.filter(org=request.user.org).select_related('created_by').order_by('series', '-month')[:1000]]})

    def create(self, request):
        class In(serializers.Serializer):
            series = serializers.CharField(max_length=60)
            month = serializers.RegexField(r'^\d{4}-\d{2}$')
            value = serializers.DecimalField(max_digits=12, decimal_places=3)
            source = serializers.CharField(max_length=300)
        s = In(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        i = svc.index_add(request.user, self.authz, request.user.org, d['series'], d['month'], d['value'], d['source'])
        return Response({'series': i.series, 'month': i.month, 'value': f'{i.value.normalize():f}'}, status=201)
