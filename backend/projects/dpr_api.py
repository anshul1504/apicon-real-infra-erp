"""PL-06 DPR API: prefill, offline-safe create, edit, review workflow, register and summary."""
from datetime import date, timedelta
from decimal import Decimal
from functools import cached_property

from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.models import Project, Site
from core.services import DomainError, business_date
from iam.authz import Authz
from workflow import engine

from . import dpr as svc
from .models import DELAY_CATEGORIES, Dpr


class LineIn(serializers.Serializer):
    activityKey = serializers.CharField(max_length=30, source='activity_key')
    qty = serializers.DecimalField(max_digits=18, decimal_places=3, min_value=Decimal('0'), default=Decimal('0'))
    completed = serializers.BooleanField(default=False)
    constraintNote = serializers.CharField(max_length=1000, required=False, allow_blank=True, source='constraint_note')
    drawingRef = serializers.CharField(max_length=120, required=False, allow_blank=True, source='drawing_ref')
    drawingRevisionId = serializers.UUIDField(required=False, allow_null=True, source='drawing_revision')


class ResourceIn(serializers.Serializer):
    kind = serializers.ChoiceField(choices=['manpower', 'equipment'])
    category = serializers.CharField(max_length=100)
    contractor = serializers.CharField(max_length=200, required=False, allow_blank=True)
    count = serializers.IntegerField(min_value=0, max_value=100000, default=0)
    hours = serializers.DecimalField(max_digits=7, decimal_places=2, min_value=Decimal('0'), default=Decimal('0'))
    idleHours = serializers.DecimalField(max_digits=7, decimal_places=2, min_value=Decimal('0'), default=Decimal('0'), source='idle_hours')
    idleReason = serializers.CharField(max_length=300, required=False, allow_blank=True, source='idle_reason')


class DelayIn(serializers.Serializer):
    activityKey = serializers.CharField(max_length=30, required=False, allow_blank=True, source='activity_key')
    category = serializers.ChoiceField(choices=DELAY_CATEGORIES)
    hoursLost = serializers.DecimalField(max_digits=6, decimal_places=2, min_value=Decimal('0'), default=Decimal('0'), source='hours_lost')
    description = serializers.CharField(max_length=1000)


class DprIn(serializers.Serializer):
    operationId = serializers.CharField(max_length=80, source='operation_id')
    siteId = serializers.UUIDField()
    reportDate = serializers.DateField(source='report_date')
    shift = serializers.ChoiceField(choices=svc.SHIFTS, default='day')
    weather = serializers.CharField(max_length=60, required=False, allow_blank=True)
    remarks = serializers.CharField(max_length=5000, required=False, allow_blank=True)
    lines = LineIn(many=True, default=list)
    resources = ResourceIn(many=True, default=list)
    delays = DelayIn(many=True, default=list)


class Decision(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'cancel'])
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default='')


def q(v):
    return f'{Decimal(v).normalize():f}'


def name_of(u):
    return (u.get_full_name() or u.username) if u else None


def head(d):
    return {'id': str(d.pk), 'documentNo': d.document_no, 'status': d.status, 'version': d.version, 'projectId': str(d.project_id), 'project': d.project.code,
            'entityId': str(d.entity_id), 'siteId': str(d.site_id), 'site': d.site.code, 'reportDate': d.report_date, 'shift': d.shift, 'weather': d.weather,
            'createdBy': name_of(d.created_by), 'createdAt': d.created_at, 'approvedAt': d.approved_at, 'schedule': d.schedule.document_no,
            'activities': d.lines.count(), 'manpower': sum(r.count for r in d.resources.all() if r.kind == 'manpower'),
            'hoursLost': q(sum((x.hours_lost for x in d.delays.all()), Decimal('0')))}


def detail(d, authz, user):
    out = head(d)
    out.update({'remarks': d.remarks, 'operationId': d.operation_id,
                'lines': [{'activityKey': l.activity_key, 'name': l.activity_name, 'wbs': l.wbs.code if l.wbs_id else None, 'uom': l.uom,
                           'plannedQty': None if l.planned_qty is None else q(l.planned_qty), 'previousQty': q(l.previous_qty), 'qty': q(l.qty),
                           'cumulative': q(l.previous_qty + l.qty), 'percentAfter': q(l.percent_after), 'completed': l.completed,
                           'constraintNote': l.constraint_note, 'drawingRef': l.drawing_ref,
                           'drawingRevisionId': str(l.drawing_revision_id) if l.drawing_revision_id else None,
                           'drawingStatus': l.drawing_revision.status if l.drawing_revision_id else None} for l in d.lines.select_related('wbs', 'drawing_revision')],
                'resources': [{'kind': r.kind, 'category': r.category, 'contractor': r.contractor, 'count': r.count, 'hours': q(r.hours),
                               'idleHours': q(r.idle_hours), 'idleReason': r.idle_reason} for r in d.resources.all()],
                'delays': [{'activityKey': x.activity_key, 'category': x.category, 'hoursLost': q(x.hours_lost), 'description': x.description} for x in d.delays.all()],
                'approvals': engine.history(d)})
    acts = []
    if d.status in svc.EDITABLE and authz.can(d.RESOURCE, 'submit', d).allowed:
        acts += ['submit', 'cancel']
    if d.status == 'in_review' and engine.eligible_task(d, user, authz)[0]:
        acts += ['approve', 'return', 'reject']
    out['permittedTransitions'] = acts
    out['permissions'] = {'edit': d.status in svc.EDITABLE and authz.can(d.RESOURCE, 'edit_draft', d).allowed}
    return out


class Base(viewsets.ViewSet):
    @cached_property
    def authz(self):
        return Authz(self.request.user)

    def project(self, pk):
        p = Project.objects.filter(pk=pk, org=self.request.user.org).first()
        if not p or not self.authz.check('dpr', 'view', entity_id=p.entity_id, project_id=p.pk).allowed:
            raise Http404
        return p

    def fetch(self, pk):
        d = Dpr.objects.filter(pk=pk, org=self.request.user.org).filter(self.authz.scope_q('dpr', 'view')).select_related('project', 'site', 'schedule', 'created_by').first()
        if not d:
            raise Http404
        return d


class ProjectDprViewSet(Base):
    def retrieve(self, request, pk=None):
        p = self.project(pk)
        qs = Dpr.objects.filter(project=p).filter(self.authz.scope_q('dpr', 'view')).select_related('project', 'site', 'schedule', 'created_by').prefetch_related('resources', 'delays')
        prm = request.query_params
        if prm.get('site'):
            qs = qs.filter(site_id=prm['site'])
        if prm.get('status'):
            qs = qs.filter(status=prm['status'])
        sites = [s for s in Site.objects.filter(project=p, is_active=True).order_by('code')
                 if self.authz.check('dpr', 'create_draft', entity_id=p.entity_id, project_id=p.pk, site_id=s.pk).allowed]
        from core.api.paging import window
        page, nxt = window(request, qs.order_by('-report_date', '-created_at'))
        return Response({'items': [head(d) for d in page], 'nextCursor': nxt, 'total': qs.count(),
                         'sites': [{'id': str(s.pk), 'code': s.code, 'name': s.name} for s in sites],
                         'delayCategories': DELAY_CATEGORIES, 'permissions': {'create': bool(sites) and p.status == 'active'}})

    @action(detail=True, methods=['get'])
    def prefill(self, request, pk=None):
        p = self.project(pk)
        site = Site.objects.filter(pk=request.query_params.get('site'), project=p).first()
        if not site:
            raise DomainError('Choose a site of this project', field_errors={'site': ['Required']})
        try:
            on = date.fromisoformat(request.query_params.get('date') or str(business_date()))
        except ValueError:
            raise DomainError('Invalid date', field_errors={'date': ['Invalid']})
        return Response(svc.prefill(p, site, on, request.query_params.get('shift') or 'day', self.authz))

    @action(detail=True, methods=['post'])
    def reports(self, request, pk=None):
        p = self.project(pk)
        s = DprIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        site = Site.objects.filter(pk=d.pop('siteId'), project=p).first()
        if not site:
            raise DomainError('Choose a site of this project', field_errors={'siteId': ['Invalid']})
        d['lines'] = [dict(x) for x in d['lines']]
        d['resources'] = [dict(x) for x in d['resources']]
        d['delays'] = [dict(x) for x in d['delays']]
        obj, made = svc.create(request.user, self.authz, p, site, d)
        obj = self.fetch(obj.pk)
        return Response(detail(obj, self.authz, request.user), status=201 if made else 200)

    @action(detail=True, methods=['get'])
    def summary(self, request, pk=None):
        p = self.project(pk)
        to = date.fromisoformat(request.query_params.get('to') or str(business_date()))
        frm = date.fromisoformat(request.query_params.get('from') or str(to - timedelta(days=30)))
        return Response(svc.summary(p, frm, to))


class DprViewSet(Base):
    def retrieve(self, request, pk=None):
        return Response(detail(self.fetch(pk), self.authz, request.user))

    def partial_update(self, request, pk=None):
        obj = self.fetch(pk)

        class Patch(serializers.Serializer):
            expectedVersion = serializers.IntegerField(min_value=1)
            weather = serializers.CharField(max_length=60, required=False, allow_blank=True)
            remarks = serializers.CharField(max_length=5000, required=False, allow_blank=True)
            lines = LineIn(many=True, default=list)
            resources = ResourceIn(many=True, default=list)
            delays = DelayIn(many=True, default=list)
        s = Patch(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        for k in ('lines', 'resources', 'delays'):
            d[k] = [dict(x) for x in d[k]]
        obj = svc.update(request.user, self.authz, obj, d.pop('expectedVersion'), d)
        return Response(detail(self.fetch(obj.pk), self.authz, request.user))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        s = Decision(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        obj = svc.transition(request.user, self.authz, self.fetch(pk), d['action'], d['expectedVersion'], d['note'])
        return Response(detail(self.fetch(obj.pk), self.authz, request.user))
