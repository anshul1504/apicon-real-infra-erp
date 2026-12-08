"""PL-09/10/11 API: schedule revisions, activities, links, calculation, approval, progress, impact and Gantt."""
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

from . import schedule as svc
from .models import Activity, ActivityLink, ProgressEvent, Schedule, WbsNode


class RevisionIn(serializers.Serializer):
    reason = serializers.CharField(max_length=2000)
    startDate = serializers.DateField(required=False, allow_null=True)
    fromWbs = serializers.BooleanField(required=False, default=False)


class SchedulePatch(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(max_length=2000, required=False)
    startDate = serializers.DateField(required=False)
    dataDate = serializers.DateField(required=False, allow_null=True)
    useLatestCalendar = serializers.BooleanField(required=False, default=False)


class ActivityIn(serializers.Serializer):
    key = serializers.CharField(max_length=30)
    name = serializers.CharField(max_length=200)
    wbsId = serializers.UUIDField(required=False, allow_null=True)
    duration = serializers.IntegerField(min_value=0, max_value=3650, required=False, default=1)
    isMilestone = serializers.BooleanField(required=False, default=False)
    constraintStart = serializers.DateField(required=False, allow_null=True)
    crew = serializers.CharField(max_length=100, required=False, allow_blank=True)
    crewSize = serializers.IntegerField(min_value=0, max_value=10000, required=False, default=0)
    sortOrder = serializers.IntegerField(min_value=0, required=False, default=0)
    plannedQty = serializers.DecimalField(max_digits=18, decimal_places=3, min_value=Decimal('0'), required=False, allow_null=True)
    uomId = serializers.UUIDField(required=False, allow_null=True)


class LinkIn(serializers.Serializer):
    predecessorId = serializers.UUIDField()
    successorId = serializers.UUIDField()
    type = serializers.ChoiceField(choices=ActivityLink.TYPES, default='FS')
    lag = serializers.IntegerField(min_value=-3650, max_value=3650, default=0)


class ProgressIn(serializers.Serializer):
    activityKey = serializers.CharField(max_length=30)
    actualStart = serializers.DateField(required=False, allow_null=True)
    actualFinish = serializers.DateField(required=False, allow_null=True)
    percent = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal('0'), max_value=Decimal('100'))
    note = serializers.CharField(max_length=1000, required=False, allow_blank=True, default='')


class Decision(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'cancel'])
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default='')


MAP = {'key': 'key', 'name': 'name', 'duration': 'duration', 'isMilestone': 'is_milestone', 'constraintStart': 'constraint_start',
       'crew': 'crew', 'crewSize': 'crew_size', 'sortOrder': 'sort_order', 'plannedQty': 'planned_qty'}


def name_of(u):
    return (u.get_full_name() or u.username) if u else None


def head(s):
    return {'id': str(s.pk), 'documentNo': s.document_no, 'revision': s.revision_no, 'status': s.status, 'version': s.version,
            'isBaseline': s.is_baseline, 'isCurrent': s.is_current, 'reason': s.reason, 'startDate': s.start_date, 'dataDate': s.data_date,
            'finishDate': s.finish_date, 'calendarVersion': s.calendar.version_no, 'projectId': str(s.project_id), 'project': s.project.code,
            'entityId': str(s.entity_id), 'createdBy': name_of(s.created_by), 'createdAt': s.created_at, 'approvedAt': s.approved_at,
            'source': s.source.document_no if s.source_id else None}


def act_out(a):
    return {'id': str(a.pk), 'key': a.key, 'name': a.name, 'wbsId': str(a.wbs_id) if a.wbs_id else None, 'wbs': a.wbs.code if a.wbs_id else None,
            'duration': a.duration, 'isMilestone': a.is_milestone, 'constraintStart': a.constraint_start, 'crew': a.crew, 'crewSize': a.crew_size,
            'start': a.start, 'finish': a.finish, 'totalFloat': a.total_float, 'critical': a.is_critical, 'adjustments': a.adjustments,
            'actualStart': a.actual_start, 'actualFinish': a.actual_finish, 'percent': f'{a.percent_complete.normalize():f}', 'sortOrder': a.sort_order,
            'plannedQty': None if a.planned_qty is None else f'{a.planned_qty.normalize():f}', 'uomId': str(a.uom_id) if a.uom_id else None, 'uom': a.uom.code if a.uom_id else None}


class Base(viewsets.ViewSet):
    @cached_property
    def authz(self):
        return Authz(self.request.user)

    def project(self, pk):
        p = Project.objects.filter(pk=pk, org=self.request.user.org).first()
        if not p or not self.authz.check('schedule', 'view', entity_id=p.entity_id, project_id=p.pk).allowed:
            raise Http404
        return p

    def schedule(self, pk):
        s = Schedule.objects.filter(pk=pk, org=self.request.user.org).filter(self.authz.scope_q('schedule', 'view')).select_related('project', 'calendar', 'created_by', 'source').first()
        if not s:
            raise Http404
        return s

    def detail_out(self, s):
        s = Schedule.objects.select_related('project', 'calendar', 'created_by', 'source').get(pk=s.pk)
        out = head(s)
        acts = list(s.activities.select_related('wbs', 'uom'))
        out['activities'] = [act_out(a) for a in acts]
        out['links'] = [{'id': str(l.pk), 'predecessorId': str(l.predecessor_id), 'successorId': str(l.successor_id), 'predecessor': l.predecessor.key,
                         'successor': l.successor.key, 'type': l.type, 'lag': l.lag} for l in s.links.select_related('predecessor', 'successor')]
        out['issues'] = s.issues
        out['criticalPath'] = [a.key for a in sorted(acts, key=lambda a: (a.start or s.start_date, a.key)) if a.is_critical]
        out['approvals'] = engine.history(s)
        acts_allowed = []
        if s.status in svc.EDITABLE and svc.can(self.authz, s, 'submit'):
            acts_allowed += ['submit', 'cancel']
        if s.status == 'in_review' and engine.eligible_task(s, self.request.user, self.authz)[0]:
            acts_allowed += ['approve', 'return', 'reject']
        out['permittedTransitions'] = acts_allowed
        out['permissions'] = {'edit': s.status in svc.EDITABLE and svc.can(self.authz, s, 'edit_draft'),
                              'progress': s.is_current and svc.can(self.authz, s, 'progress')}
        out['wbs'] = [{'id': str(n.pk), 'code': n.code, 'name': n.name} for n in WbsNode.objects.filter(project=s.project, is_active=True).order_by('code')]
        from masters.models import Uom
        out['uoms'] = [{'id': str(u.pk), 'code': u.code} for u in Uom.objects.filter(org_id=s.org_id, is_active=True).order_by('code')]
        return out


class ProjectScheduleViewSet(Base):
    def retrieve(self, request, pk=None):
        p = self.project(pk)
        revs = Schedule.objects.filter(project=p).filter(self.authz.scope_q('schedule', 'view')).select_related('project', 'calendar', 'created_by', 'source').order_by('-revision_no')
        cur, base = svc.current(p), svc.baseline(p)
        probe = Schedule(org_id=p.org_id, entity_id=p.entity_id, project=p, created_by=request.user)
        return Response({'project': {'id': str(p.pk), 'code': p.code, 'name': p.name, 'status': p.status, 'startDate': p.start_date, 'endDate': p.end_date},
                         'current': head(cur) if cur else None, 'baseline': head(base) if base else None, 'revisions': [head(s) for s in revs],
                         'open': next((head(s) for s in revs if s.status in svc.OPEN), None),
                         'permissions': {'create': p.status == 'active' and svc.can(self.authz, probe, 'create_draft')}})

    @action(detail=True, methods=['post'])
    def revisions(self, request, pk=None):
        return self._revision(request, pk)

    @idempotent
    def _revision(self, request, pk=None):
        s = RevisionIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        obj = svc.create_revision(request.user, self.authz, self.project(pk), d['reason'], d.get('startDate'), d['fromWbs'])
        return Response(self.detail_out(obj), status=201)

    @action(detail=True, methods=['post'])
    def progress(self, request, pk=None):
        s = ProgressIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        ev = svc.record_progress(request.user, self.authz, self.project(pk), d['activityKey'].upper(), d.get('actualStart'), d.get('actualFinish'), d['percent'], note=d['note'])
        return Response({'id': str(ev.pk), 'percent': f'{ev.percent_complete.normalize():f}'}, status=201)

    @action(detail=True, methods=['get'], url_path='progress-log')
    def progress_log(self, request, pk=None):
        p = self.project(pk)
        return Response({'items': [{'key': e.activity_key, 'actualStart': e.actual_start, 'actualFinish': e.actual_finish, 'percent': f'{e.percent_complete.normalize():f}',
                                    'source': e.source, 'note': e.note, 'by': name_of(e.actor), 'at': e.at} for e in ProgressEvent.objects.filter(project=p).select_related('actor')[:500]]})


class ScheduleViewSet(Base):
    def retrieve(self, request, pk=None):
        return Response(self.detail_out(self.schedule(pk)))

    def partial_update(self, request, pk=None):
        s = SchedulePatch(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if 'expectedVersion' not in d:
            raise DomainError('expectedVersion is required', field_errors={'expectedVersion': ['required']})
        data = {k2: d[k1] for k1, k2 in (('reason', 'reason'), ('startDate', 'start_date'), ('dataDate', 'data_date'), ('useLatestCalendar', 'use_latest_calendar')) if k1 in d}
        return Response(self.detail_out(svc.update_schedule(request.user, self.authz, self.schedule(pk), d['expectedVersion'], data)))

    def _data(self, d, s):
        out = {MAP[k]: v for k, v in d.items() if k in MAP}
        if 'uomId' in d:
            from masters.models import Uom
            out['uom'] = Uom.objects.filter(pk=d['uomId'], org_id=s.org_id).first() if d['uomId'] else None
        if 'wbsId' in d:
            out['wbs'] = WbsNode.objects.filter(pk=d['wbsId']).first() if d['wbsId'] else None
            if d['wbsId'] and not out['wbs']:
                raise DomainError('Unknown WBS node', field_errors={'wbsId': ['Invalid']})
        return out

    @action(detail=True, methods=['post'])
    def activities(self, request, pk=None):
        s = self.schedule(pk)
        v = ActivityIn(data=request.data)
        v.is_valid(raise_exception=True)
        svc.add_activity(request.user, self.authz, s, self._data(v.validated_data, s))
        return Response(self.detail_out(s), status=201)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'activities/(?P<aid>[0-9a-f-]+)')
    def activity(self, request, pk=None, aid=None):
        s = self.schedule(pk)
        a = Activity.objects.filter(pk=aid, schedule=s).first()
        if not a:
            raise Http404
        if request.method == 'DELETE':
            svc.delete_activity(request.user, self.authz, a)
        else:
            v = ActivityIn(data=request.data, partial=True)
            v.is_valid(raise_exception=True)
            svc.update_activity(request.user, self.authz, a, self._data(v.validated_data, s))
        return Response(self.detail_out(s))

    @action(detail=True, methods=['post'])
    def links(self, request, pk=None):
        s = self.schedule(pk)
        v = LinkIn(data=request.data)
        v.is_valid(raise_exception=True)
        d = v.validated_data
        pred, succ = Activity.objects.filter(pk=d['predecessorId'], schedule=s).first(), Activity.objects.filter(pk=d['successorId'], schedule=s).first()
        if not pred or not succ:
            raise DomainError('Link activities of this revision', code='LINK_SCOPE')
        svc.add_link(request.user, self.authz, s, pred, succ, d['type'], d['lag'])
        return Response(self.detail_out(s), status=201)

    @action(detail=True, methods=['delete'], url_path=r'links/(?P<lid>[0-9a-f-]+)')
    def link(self, request, pk=None, lid=None):
        s = self.schedule(pk)
        l = ActivityLink.objects.filter(pk=lid, schedule=s).first()
        if not l:
            raise Http404
        svc.delete_link(request.user, self.authz, l)
        return Response(self.detail_out(s))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        v = Decision(data=request.data)
        v.is_valid(raise_exception=True)
        d = v.validated_data
        s = svc.transition(request.user, self.authz, self.schedule(pk), d['action'], d['expectedVersion'], d['note'])
        return Response(self.detail_out(s))

    @action(detail=True, methods=['get'])
    def impact(self, request, pk=None):
        return Response(svc.compare(self.schedule(pk)))

    @action(detail=True, methods=['get'])
    def gantt(self, request, pk=None):
        s = self.schedule(pk)
        wbs = request.query_params.get('wbs')
        if wbs and not WbsNode.objects.filter(pk=wbs, project=s.project).exists():
            raise DomainError('Choose a WBS node of this project', field_errors={'wbs': ['Invalid']})
        import uuid
        return Response(svc.gantt(s, uuid.UUID(wbs) if wbs else None))
