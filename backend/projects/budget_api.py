"""PL-07 API: budget revisions (WBS × category × period), controls report and frozen forecast versions."""
from datetime import date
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

from . import budgets as svc
from .budgets import _plain
from .models import COST_CATEGORIES, Budget, ForecastVersion, WbsNode


class Cell(serializers.Serializer):
    wbsId = serializers.UUIDField()
    category = serializers.ChoiceField(choices=COST_CATEGORIES)
    period = serializers.RegexField(r'^\d{4}-\d{2}$')
    amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal('0'))


class Decision(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'cancel'])
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default='')


class ForecastIn(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    assumptions = serializers.CharField(max_length=5000)
    asOf = serializers.DateField(required=False, allow_null=True)
    etc = serializers.DictField(child=serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal('0')), required=False, default=dict)


def name_of(u):
    return (u.get_full_name() or u.username) if u else None


def head(b):
    return {'id': str(b.pk), 'documentNo': b.document_no, 'revision': b.revision_no, 'status': b.status, 'version': b.version, 'reason': b.reason,
            'total': _plain(b.total), 'isBaseline': b.is_baseline, 'isCurrent': b.is_current, 'previous': b.previous.document_no if b.previous_id else None,
            'sourceEstimate': b.source_estimate.document_no if b.source_estimate_id else None, 'approvedAt': b.approved_at, 'projectId': str(b.project_id),
            'project': b.project.code, 'entityId': str(b.entity_id), 'createdBy': name_of(b.created_by), 'createdAt': b.created_at}


class Base(viewsets.ViewSet):
    @cached_property
    def authz(self):
        return Authz(self.request.user)

    def project(self, pk):
        p = Project.objects.filter(pk=pk, org=self.request.user.org).first()
        if not p or not self.authz.check('budget', 'view', entity_id=p.entity_id, project_id=p.pk).allowed:
            raise Http404
        return p

    def budget(self, pk):
        b = Budget.objects.filter(pk=pk, org=self.request.user.org).filter(self.authz.scope_q('budget', 'view')).select_related('project', 'previous', 'source_estimate', 'created_by').first()
        if not b:
            raise Http404
        return b

    def detail_out(self, b):
        b = Budget.objects.select_related('project', 'previous', 'source_estimate', 'created_by').get(pk=b.pk)
        out = head(b)
        out['lines'] = [{'wbsId': str(l.wbs_id), 'wbs': l.wbs.code, 'wbsName': l.wbs.name, 'category': l.category, 'period': l.period, 'amount': _plain(l.amount)}
                        for l in b.lines.select_related('wbs').order_by('wbs__code', 'category', 'period')]
        acts = []
        if b.status in svc.EDITABLE and self.authz.can(b.RESOURCE, 'submit', b).allowed:
            acts += ['submit', 'cancel']
        if b.status == 'in_review' and engine.eligible_task(b, self.request.user, self.authz)[0]:
            acts += ['approve', 'return', 'reject']
        out.update({'permittedTransitions': acts, 'permissions': {'edit': b.status in svc.EDITABLE and self.authz.can(b.RESOURCE, 'edit_draft', b).allowed},
                    'approvals': engine.history(b), 'categories': COST_CATEGORIES,
                    'wbs': [{'id': str(w.pk), 'code': w.code, 'name': w.name} for w in WbsNode.objects.filter(project=b.project, is_active=True).order_by('code')],
                    'periods': svc.months(b.project.start_date, b.project.end_date) if b.project.start_date and b.project.end_date else []})
        return out


class ProjectBudgetViewSet(Base):
    def retrieve(self, request, pk=None):
        p = self.project(pk)
        revs = Budget.objects.filter(project=p).filter(self.authz.scope_q('budget', 'view')).select_related('project', 'previous', 'source_estimate', 'created_by').order_by('-revision_no')
        probe = Budget(org_id=p.org_id, entity_id=p.entity_id, project=p, created_by=request.user)
        can = lambda a: self.authz.check('budget', a, entity_id=p.entity_id, project_id=p.pk).allowed
        return Response({'project': {'id': str(p.pk), 'code': p.code, 'status': p.status}, 'revisions': [head(b) for b in revs],
                         'current': head(svc.current(p)) if svc.current(p) else None, 'baseline': head(svc.baseline(p)) if svc.baseline(p) else None,
                         'open': next((head(b) for b in revs if b.status in svc.OPEN), None),
                         'permissions': {'create': p.status != 'closed' and self.authz.can('budget', 'create_draft', probe).allowed, 'forecast': can('forecast')}})

    @action(detail=True, methods=['post'])
    def revisions(self, request, pk=None):
        return self._rev(request, pk)

    @idempotent
    def _rev(self, request, pk=None):
        reason = str(request.data.get('reason', ''))[:2000]
        b = svc.create(request.user, self.authz, self.project(pk), reason, bool(request.data.get('fromEstimate')))
        return Response(self.detail_out(b), status=201)

    @action(detail=True, methods=['get'])
    def controls(self, request, pk=None):
        p = self.project(pk)
        try:
            as_of = date.fromisoformat(request.query_params['asOf']) if request.query_params.get('asOf') else None
        except ValueError:
            raise DomainError('Invalid cut-off date', field_errors={'asOf': ['Invalid']})
        return Response(_plain(svc.controls(p, as_of)))

    @action(detail=True, methods=['get', 'post'])
    def forecasts(self, request, pk=None):
        p = self.project(pk)
        if request.method == 'GET':
            return Response({'items': [{'id': str(f.pk), 'name': f.name, 'asOf': f.as_of, 'budget': f.budget.document_no, 'method': f.method, 'assumptions': f.assumptions,
                                        'eac': f.totals.get('eac'), 'budgetTotal': f.totals.get('budget'), 'fingerprint': f.fingerprint, 'by': name_of(f.created_by), 'at': f.created_at}
                                       for f in ForecastVersion.objects.filter(project=p).select_related('budget', 'created_by')]})
        return self._forecast(request, pk)

    @idempotent
    def _forecast(self, request, pk=None):
        s = ForecastIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        fv = svc.publish_forecast(request.user, self.authz, self.project(pk), d['name'], d['assumptions'], d.get('asOf'), {k: v for k, v in d['etc'].items()} or None)
        return Response({'id': str(fv.pk), 'name': fv.name, 'fingerprint': fv.fingerprint, 'totals': fv.totals}, status=201)


class BudgetViewSet(Base):
    def retrieve(self, request, pk=None):
        return Response(self.detail_out(self.budget(pk)))

    def partial_update(self, request, pk=None):
        class Patch(serializers.Serializer):
            expectedVersion = serializers.IntegerField(min_value=1)
            reason = serializers.CharField(max_length=2000, required=False)
            cells = Cell(many=True, required=False, default=list)
        s = Patch(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        b = svc.set_lines(request.user, self.authz, self.budget(pk), d['expectedVersion'],
                          [{'wbs': c['wbsId'], 'category': c['category'], 'period': c['period'], 'amount': c['amount']} for c in d['cells']], d.get('reason'))
        return Response(self.detail_out(b))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        s = Decision(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        return Response(self.detail_out(svc.transition(request.user, self.authz, self.budget(pk), d['action'], d['expectedVersion'], d['note'])))


class ForecastViewSet(Base):
    def retrieve(self, request, pk=None):
        f = ForecastVersion.objects.filter(pk=pk, project__org=request.user.org).select_related('project', 'budget', 'created_by').first()
        if not f:
            raise Http404
        self.project(f.project_id)
        return Response({'id': str(f.pk), 'name': f.name, 'asOf': f.as_of, 'project': f.project.code, 'projectId': str(f.project_id), 'budget': f.budget.document_no,
                         'assumptions': f.assumptions, 'method': f.method, 'rows': f.rows, 'totals': f.totals, 'fingerprint': f.fingerprint,
                         'by': name_of(f.created_by), 'at': f.created_at})
