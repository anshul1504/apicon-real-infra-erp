"""IT-01..06 API: tickets (requester / watcher / IT scope), access requests (IAM approval), SLA settings and system health."""
import csv
import uuid
from functools import cached_property

from django.db.models import Q
from django.http import Http404, HttpResponse
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.models import LegalEntity, Project
from core.services import Forbidden
from iam.authz import Authz
from iam.models import User
from workflow import engine
from . import services as svc
from .models import AccessRequest, Ticket, ACTIVE, CATEGORIES, CATEGORY_LABELS, IT_ASSET_CATEGORIES, PRIORITIES

STATES = ['open', 'in_progress', 'resolved', 'closed', 'cancelled']


class TicketIn(serializers.Serializer):
    clientDraftId = serializers.UUIDField()
    summary = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True, default='', max_length=8000)
    category = serializers.ChoiceField(choices=CATEGORIES, default='bug')
    priority = serializers.ChoiceField(choices=PRIORITIES, default='medium')
    pageUrl = serializers.CharField(required=False, allow_blank=True, default='', max_length=500)
    module = serializers.CharField(required=False, allow_blank=True, default='', max_length=40)
    device = serializers.CharField(required=False, allow_blank=True, default='', max_length=300)
    traceId = serializers.CharField(required=False, allow_blank=True, default='', max_length=64)
    entityId = serializers.UUIDField(required=False, allow_null=True)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    assetId = serializers.UUIDField(required=False, allow_null=True)
    healthEventId = serializers.IntegerField(required=False, allow_null=True)
    watchers = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)


class ActIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['start', 'resolve', 'close', 'reopen', 'cancel'])
    note = serializers.CharField(required=False, allow_blank=True, default='', max_length=4000)


class AssignIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    assigneeId = serializers.UUIDField(required=False, allow_null=True)
    priority = serializers.ChoiceField(choices=PRIORITIES, required=False)
    watchers = serializers.ListField(child=serializers.UUIDField(), required=False)
    note = serializers.CharField(required=False, allow_blank=True, default='', max_length=2000)


class WatchIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    watchers = serializers.ListField(child=serializers.UUIDField())


class CommentIn(serializers.Serializer):
    body = serializers.CharField(max_length=8000)
    internal = serializers.BooleanField(default=False)


class SlaRow(serializers.Serializer):
    priority = serializers.ChoiceField(choices=PRIORITIES)
    responseHours = serializers.IntegerField(min_value=1, max_value=720)
    resolveHours = serializers.IntegerField(min_value=1, max_value=2160)
    version = serializers.IntegerField(required=False, allow_null=True)


class SlaIn(serializers.Serializer):
    rows = SlaRow(many=True, allow_empty=False)


def user_ref(u): return {'id': str(u.pk), 'name': svc.who(u)} if u else None


class Base(viewsets.ViewSet):
    @cached_property
    def authz(self): return Authz(self.request.user)


class TicketViewSet(Base):
    def qs(self):
        u = self.request.user
        return (Ticket.objects.filter(org=u.org).filter(svc.visible_q(u, self.authz))
                .select_related('entity', 'project', 'asset', 'assignee', 'created_by', 'health_event'))

    def _get(self, pk):
        try: uuid.UUID(str(pk))
        except ValueError: raise Http404
        t = self.qs().filter(pk=pk).first()
        if not t: raise Http404
        return t

    def out(self, t, detail=False):
        u, az = self.request.user, self.authz
        it = svc.is_it(az, t, 'work')
        d = {'id': str(t.pk), 'documentNo': t.document_no, 'status': t.status, 'version': t.version, 'entityId': str(t.entity_id), 'entity': t.entity.name,
             'projectId': str(t.project_id) if t.project_id else None, 'project': t.project.code if t.project_id else None,
             'summary': t.summary, 'category': t.category, 'categoryLabel': CATEGORY_LABELS.get(t.category, t.category), 'priority': t.priority,
             'module': t.module, 'requester': user_ref(t.created_by), 'assignee': user_ref(t.assignee), 'createdAt': t.created_at,
             'responseDueAt': t.response_due_at, 'resolveDueAt': t.resolve_due_at, 'firstResponseAt': t.first_response_at, 'resolvedAt': t.resolved_at,
             'closedAt': t.closed_at, 'reopenCount': t.reopen_count, **svc.flags(t), 'mine': t.created_by_id == u.pk,
             'asset': {'id': str(t.asset_id), 'tag': t.asset.tag, 'name': t.asset.name} if t.asset_id else None}
        if detail:
            comments = t.comments.select_related('author').order_by('created_at')
            if not it: comments = comments.filter(internal=False)
            d.update({'description': t.description, 'pageUrl': t.page_url, 'device': t.device, 'traceId': t.trace_id, 'resolution': t.resolution,
                      'slaResponseHours': t.sla_response_hours, 'slaResolveHours': t.sla_resolve_hours,
                      'watchers': [user_ref(x) for x in User.objects.filter(pk__in=t.watchers or [])], 'history': t.history,
                      'healthEvent': {'id': t.health_event_id, 'kind': t.health_event.kind, 'route': t.health_event.route, 'status': t.health_event.status,
                                      'at': t.health_event.at, 'error': t.health_event.error if it else ''} if t.health_event_id else None,
                      'comments': [{'id': str(c.pk), 'author': user_ref(c.author), 'body': c.body, 'internal': c.internal, 'at': c.created_at} for c in comments],
                      'accessRequests': [{'id': str(a.pk), 'documentNo': a.document_no, 'status': a.status, 'role': a.role.name} for a in t.access_requests.select_related('role')],
                      'permittedTransitions': svc.transitions(u, az, t),
                      'permissions': {'assign': svc.is_it(az, t, 'assign') and t.status in ACTIVE, 'internalNotes': it,
                                      'comment': t.status not in ('closed', 'cancelled'), 'watchers': t.created_by_id == u.pk or it,
                                      'attach': t.status in ACTIVE + ['resolved']}})
        return d

    def filtered(self):
        p, u, qs = self.request.query_params, self.request.user, self.qs()
        view = p.get('view') or 'all'
        if view == 'mine': qs = qs.filter(created_by=u)
        elif view == 'watching': qs = qs.filter(watchers__contains=[str(u.pk)])
        elif view == 'assigned': qs = qs.filter(assignee=u)
        elif view == 'unassigned': qs = qs.filter(assignee__isnull=True, status__in=ACTIVE)
        for f in ['status', 'category', 'priority']:
            if p.get(f): qs = qs.filter(**{f: p[f]})
        if p.get('entity'): qs = qs.filter(entity_id=p['entity'])
        if p.get('overdue') == 'true':
            now = timezone.now()
            qs = qs.filter(status__in=ACTIVE).filter(Q(resolve_due_at__lt=now) | Q(first_response_at__isnull=True, response_due_at__lt=now))
        t = (p.get('search') or '').strip()
        if t: qs = qs.filter(Q(document_no__icontains=t) | Q(summary__icontains=t) | Q(trace_id__iexact=t) | Q(created_by__first_name__icontains=t) | Q(created_by__username__icontains=t))
        return qs.order_by('-created_at', 'id')

    def list(self, request):
        return Response({'items': [self.out(t) for t in self.filtered()[:500]], 'nextCursor': None})

    def retrieve(self, request, pk=None):
        return Response(self.out(self._get(pk), True))

    @idempotent
    def create(self, request):
        s = TicketIn(data=request.data); s.is_valid(raise_exception=True)
        t, created = svc.create_ticket(request.user, self.authz, s.validated_data)
        return Response(self.out(self.qs().get(pk=t.pk), True), status=201 if created else 200)

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        s = ActIn(data=request.data); s.is_valid(raise_exception=True); d = s.validated_data
        t = svc.transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note'])
        return Response(self.out(self._get(t.pk), True))

    @action(detail=True, methods=['post'])
    def assign(self, request, pk=None):
        s = AssignIn(data=request.data); s.is_valid(raise_exception=True); d = s.validated_data
        t = svc.assign(request.user, self.authz, self._get(pk), d['expectedVersion'], d.get('assigneeId'), d.get('priority'), d.get('watchers'), d['note'])
        return Response(self.out(self._get(t.pk), True))

    @action(detail=True, methods=['post'])
    def watchers(self, request, pk=None):
        s = WatchIn(data=request.data); s.is_valid(raise_exception=True); d = s.validated_data
        t = svc.set_watchers(request.user, self.authz, self._get(pk), d['expectedVersion'], d['watchers'])
        return Response(self.out(self._get(t.pk), True))

    @action(detail=True, methods=['post'])
    def comments(self, request, pk=None):
        s = CommentIn(data=request.data); s.is_valid(raise_exception=True); d = s.validated_data
        svc.comment(request.user, self.authz, self._get(pk), d['body'], d['internal'])
        return Response(self.out(self._get(pk), True), status=201)

    @action(detail=False, methods=['get'])
    def choices(self, request):
        u, az = request.user, self.authz
        e = svc.default_entity(u, az)
        probe = Ticket(org=u.org, entity=e) if e else None
        it = bool(probe and svc.is_it(az, probe, 'work'))
        from assets.models import Asset
        assets = Asset.objects.filter(org=u.org, category__in=IT_ASSET_CATEGORIES).exclude(status__in=['disposed', 'cancelled', 'rejected'])
        if not it: assets = assets.filter(custodian=u)
        users = User.objects.filter(org=u.org, is_active=True, party_id__isnull=True).exclude(pk=u.pk).order_by('first_name', 'username')[:500]
        return Response({'categories': [{'value': c, 'label': CATEGORY_LABELS[c]} for c in CATEGORIES], 'priorities': PRIORITIES,
                         'sla': svc.sla_table(u.org), 'assets': [{'id': str(a.pk), 'label': f'{a.tag} · {a.name}', 'entityId': str(a.entity_id)} for a in assets.order_by('tag')[:300]],
                         'users': [user_ref(x) for x in users], 'itStaff': [user_ref(x) for x in svc.it_staff(e.pk)] if (e and it) else [],
                         'entities': [{'id': str(x.pk), 'name': x.name} for x in LegalEntity.objects.filter(org=u.org, is_active=True).order_by('code')],
                         'defaultEntityId': str(e.pk) if e else None,
                         'permissions': {'it': it, 'configureSla': bool(probe and svc.is_it(az, probe, 'configure')),
                                         'health': svc.has_grant(az, 'system_health', 'view'), 'export': bool(probe and svc.is_it(az, probe, 'export'))}})

    @action(detail=False, methods=['get', 'put'])
    def sla(self, request):
        if request.method == 'GET': return Response({'items': svc.sla_table(request.user.org)})
        s = SlaIn(data=request.data); s.is_valid(raise_exception=True)
        return Response({'items': svc.save_sla(request.user, self.authz, s.validated_data['rows'])})

    @action(detail=False, methods=['get'])
    def export(self, request):
        e = svc.default_entity(request.user, self.authz)
        if not e or not svc.is_it(self.authz, Ticket(org=request.user.org, entity=e), 'export'): raise Http404
        r = HttpResponse(content_type='text/csv; charset=utf-8'); r['Content-Disposition'] = 'attachment; filename="it-tickets.csv"'; r.write('﻿')
        w = csv.writer(r)
        w.writerow(['Ticket', 'Raised (IST)', 'Requester', 'Category', 'Priority', 'Status', 'Assignee', 'Module', 'Response due', 'First response', 'Resolve due',
                    'Resolved', 'Response SLA breached', 'Resolve SLA breached', 'Reopened', 'Summary'])
        tz = timezone.get_current_timezone()
        fmt = lambda v: timezone.localtime(v, tz).strftime('%d-%m-%Y %H:%M') if v else ''
        for t in self.filtered():
            late_resp = bool(t.response_due_at and ((t.first_response_at or timezone.now()) > t.response_due_at))
            late_res = bool(t.resolve_due_at and ((t.resolved_at or timezone.now()) > t.resolve_due_at))
            w.writerow([t.document_no, fmt(t.created_at), svc.who(t.created_by), CATEGORY_LABELS.get(t.category), t.priority, t.status, svc.who(t.assignee) or '',
                        t.module, fmt(t.response_due_at), fmt(t.first_response_at), fmt(t.resolve_due_at), fmt(t.resolved_at), 'Yes' if late_resp else 'No',
                        'Yes' if late_res else 'No', t.reopen_count, t.summary])
        return r


class RequestIn(serializers.Serializer):
    entityId = serializers.UUIDField()
    roleCode = serializers.CharField(max_length=40)
    forUserId = serializers.UUIDField(required=False, allow_null=True)
    allProjects = serializers.BooleanField(default=False)
    projectIds = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)
    siteIds = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)
    validFrom = serializers.DateField(required=False, allow_null=True)
    validTo = serializers.DateField(required=False, allow_null=True)
    justification = serializers.CharField(max_length=4000)
    ticketId = serializers.UUIDField(required=False, allow_null=True)


class DecideIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['approve', 'reject', 'cancel'])
    note = serializers.CharField(required=False, allow_blank=True, default='', max_length=4000)


class AccessRequestViewSet(Base):
    def qs(self):
        u = self.request.user
        return (AccessRequest.objects.filter(org=u.org)
                .filter(Q(created_by=u) | Q(for_user=u) | self.authz.scope_q('access_request', 'view'))
                .select_related('entity', 'role', 'for_user', 'created_by', 'approved_by', 'ticket'))

    def _get(self, pk):
        try: uuid.UUID(str(pk))
        except ValueError: raise Http404
        o = self.qs().filter(pk=pk).first()
        if not o: raise Http404
        return o

    def out(self, a, detail=False):
        u = self.request.user
        d = {'id': str(a.pk), 'documentNo': a.document_no, 'status': a.status, 'version': a.version, 'entityId': str(a.entity_id), 'entity': a.entity.name,
             'role': {'code': a.role.code, 'name': a.role.name, 'privileged': a.role.is_privileged}, 'forUser': user_ref(a.for_user), 'requestedBy': user_ref(a.created_by),
             'allProjects': a.all_projects, 'projects': list(Project.objects.filter(pk__in=a.projects).values_list('code', flat=True)),
             'validFrom': a.valid_from, 'validTo': a.valid_to, 'createdAt': a.created_at, 'approvedAt': a.approved_at, 'approvedBy': user_ref(a.approved_by),
             'ticket': {'id': str(a.ticket_id), 'documentNo': a.ticket.document_no} if a.ticket_id else None,
             'permittedTransitions': svc.request_transitions(u, self.authz, a)}
        if detail:
            from core.models import Site
            d.update({'justification': a.justification, 'sites': list(Site.objects.filter(pk__in=a.sites).values_list('name', flat=True)),
                      'assignmentId': str(a.assignment_id) if a.assignment_id else None, 'approvals': engine.history(a)})
        return d

    def list(self, request):
        qs = self.qs()
        p = request.query_params
        if p.get('status'): qs = qs.filter(status=p['status'])
        if p.get('view') == 'mine': qs = qs.filter(Q(created_by=request.user) | Q(for_user=request.user))
        rows = [self.out(a) for a in qs.order_by('-created_at')[:500]]
        if p.get('view') == 'to_approve': rows = [r for r in rows if 'approve' in r['permittedTransitions']]
        return Response({'items': rows, 'nextCursor': None})

    def retrieve(self, request, pk=None):
        return Response(self.out(self._get(pk), True))

    @idempotent
    def create(self, request):
        s = RequestIn(data=request.data); s.is_valid(raise_exception=True)
        a = svc.create_request(request.user, self.authz, s.validated_data)
        return Response(self.out(self._get(a.pk), True), status=201)

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        s = DecideIn(data=request.data); s.is_valid(raise_exception=True); d = s.validated_data
        a = svc.decide_request(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note'])
        return Response(self.out(self._get(a.pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        u = request.user
        ents = LegalEntity.objects.filter(org=u.org, is_active=True).order_by('code')
        projects = Project.objects.filter(org=u.org, entity__in=ents).exclude(status='closed').prefetch_related('sites').order_by('code')
        return Response({'roles': [{'code': r.code, 'name': r.name, 'description': r.description, 'privileged': r.is_privileged} for r in svc.requestable_roles()],
                         'entities': [{'id': str(e.pk), 'name': e.name} for e in ents],
                         'projects': [{'id': str(p.pk), 'entityId': str(p.entity_id), 'label': f'{p.code} · {p.name}',
                                       'sites': [{'id': str(s.pk), 'name': s.name} for s in p.sites.all()]} for p in projects],
                         'it': self.authz.has_any_role('IT_SUPPORT')})


class HealthViewSet(Base):
    def list(self, request):
        if not svc.has_grant(self.authz, 'system_health', 'view'): raise Http404
        try: hours = max(1, min(int(request.query_params.get('hours', 24)), 24 * 30))
        except ValueError: hours = 24
        return Response(svc.health(request.user.org, hours))
