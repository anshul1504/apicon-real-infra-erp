"""PL-05 drawing register API."""
from functools import cached_property

from django.db.models import Count, Q
from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.models import Project
from core.services import DomainError
from iam.authz import Authz
from iam.models import RoleAssignment, User
from workflow import engine

from . import drawings as svc
from .models import DRAWING_DISCIPLINES, DRAWING_PURPOSES, DRAWING_TYPES, Drawing, DrawingDistribution, DrawingRevision, WbsNode


class DrawingIn(serializers.Serializer):
    number = serializers.CharField(max_length=80)
    title = serializers.CharField(max_length=300)
    discipline = serializers.ChoiceField(choices=DRAWING_DISCIPLINES)
    drawingType = serializers.ChoiceField(choices=DRAWING_TYPES)
    wbsIds = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)


class RevisionIn(serializers.Serializer):
    revisionCode = serializers.CharField(max_length=10)
    purpose = serializers.ChoiceField(choices=DRAWING_PURPOSES, default='construction')
    changeNote = serializers.CharField(max_length=2000, required=False, allow_blank=True, default='')
    clientApprovalRef = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')


class Decision(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'issue', 'cancel'])
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default='')
    recipients = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)


def name_of(u):
    return (u.get_full_name() or u.username) if u else None


def rev_out(r, authz, user, full=False):
    out = {'id': str(r.pk), 'documentNo': r.document_no, 'drawingId': str(r.drawing_id), 'number': r.drawing.number, 'title': r.drawing.title,
           'revisionCode': r.revision_code, 'purpose': r.purpose, 'status': r.status, 'version': r.version, 'changeNote': r.change_note,
           'clientApprovalRef': r.client_approval_ref, 'issuedAt': r.issued_at, 'issuedBy': name_of(r.issued_by), 'supersededAt': r.superseded_at,
           'file': r.file_snapshot or None, 'projectId': str(r.project_id), 'entityId': str(r.entity_id), 'createdBy': name_of(r.created_by), 'createdAt': r.created_at}
    if full:
        dist = list(r.distribution.select_related('user'))
        acts = []
        if r.status in svc.EDITABLE and authz.can(r.RESOURCE, 'submit', r).allowed:
            acts += ['submit', 'cancel']
        if r.status == 'in_review' and engine.eligible_task(r, user, authz)[0]:
            acts += ['approve', 'return', 'reject']
        if r.status == 'approved' and authz.can(r.RESOURCE, 'issue', r).allowed:
            acts += ['issue']
        mine = next((x for x in dist if x.user_id == user.pk), None)
        out.update({'distribution': [{'user': name_of(x.user), 'username': x.user.username, 'notifiedAt': x.notified_at, 'acknowledgedAt': x.acknowledged_at, 'note': x.note} for x in dist],
                    'approvals': engine.history(r), 'permittedTransitions': acts,
                    'permissions': {'edit': r.status in svc.EDITABLE and authz.can(r.RESOURCE, 'edit_draft', r).allowed,
                                    'acknowledge': bool(mine and not mine.acknowledged_at and r.status == 'issued')},
                    'history': [{'id': str(x.pk), 'revisionCode': x.revision_code, 'status': x.status, 'purpose': x.purpose, 'issuedAt': x.issued_at, 'supersededAt': x.superseded_at}
                                for x in r.drawing.revisions.order_by('-created_at')]})
    return out


class Base(viewsets.ViewSet):
    @cached_property
    def authz(self):
        return Authz(self.request.user)

    def project(self, pk):
        p = Project.objects.filter(pk=pk, org=self.request.user.org).first()
        if not p or not self.authz.check('drawing', 'view', entity_id=p.entity_id, project_id=p.pk).allowed:
            raise Http404
        return p

    def rev(self, pk):
        r = DrawingRevision.objects.filter(pk=pk, org=self.request.user.org).filter(self.authz.scope_q('drawing', 'view')).select_related('drawing', 'issued_by', 'created_by').first()
        if not r:
            raise Http404
        return r


class ProjectDrawingViewSet(Base):
    def retrieve(self, request, pk=None):
        p = self.project(pk)
        rows = []
        for d in Drawing.objects.filter(project=p).prefetch_related('wbs', 'revisions'):
            revs = sorted(d.revisions.all(), key=lambda r: r.created_at, reverse=True)
            cur = next((r for r in revs if r.status == 'issued'), None)
            open_ = next((r for r in revs if r.status in ('draft', 'returned', 'in_review', 'approved')), None)
            pending = DrawingDistribution.objects.filter(revision=cur, acknowledged_at__isnull=True).count() if cur else 0
            rows.append({'id': str(d.pk), 'number': d.number, 'title': d.title, 'discipline': d.discipline, 'drawingType': d.drawing_type, 'version': d.version,
                         'wbs': [{'id': str(w.pk), 'code': w.code} for w in d.wbs.all()],
                         'current': {'id': str(cur.pk), 'revisionCode': cur.revision_code, 'purpose': cur.purpose, 'issuedAt': cur.issued_at} if cur else None,
                         'open': {'id': str(open_.pk), 'revisionCode': open_.revision_code, 'status': open_.status} if open_ else None,
                         'revisions': len(revs), 'pendingAcks': pending})
        can = lambda a: self.authz.check('drawing', a, entity_id=p.entity_id, project_id=p.pk).allowed
        team = (User.objects.filter(assignments__in=RoleAssignment.objects.filter(RoleAssignment.active_q(), entity_id=p.entity_id).filter(Q(all_projects=True) | Q(projects=p)),
                                    is_active=True, party_id__isnull=True).distinct().order_by('first_name'))
        return Response({'items': rows, 'wbs': [{'id': str(w.pk), 'code': w.code, 'name': w.name} for w in WbsNode.objects.filter(project=p, is_active=True).order_by('code')],
                         'team': [{'id': str(u.pk), 'name': name_of(u)} for u in team],
                         'choices': {'disciplines': DRAWING_DISCIPLINES, 'types': DRAWING_TYPES, 'purposes': DRAWING_PURPOSES},
                         'permissions': {'create': p.status != 'closed' and can('create_draft')}})

    @action(detail=True, methods=['post'])
    def drawings(self, request, pk=None):
        return self._drawing(request, pk)

    @idempotent
    def _drawing(self, request, pk=None):
        p = self.project(pk)
        s = DrawingIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        obj = svc.create_drawing(request.user, self.authz, p, d['number'], d['title'], d['discipline'], d['drawingType'], d['wbsIds'])
        return Response({'id': str(obj.pk), 'number': obj.number}, status=201)


class DrawingViewSet(Base):
    def drawing(self, pk):
        d = Drawing.objects.filter(pk=pk, project__org=self.request.user.org).select_related('project').first()
        if not d:
            raise Http404
        self.project(d.project_id)
        return d

    def partial_update(self, request, pk=None):
        d = self.drawing(pk)

        class Patch(serializers.Serializer):
            expectedVersion = serializers.IntegerField(min_value=1)
            title = serializers.CharField(max_length=300, required=False)
            wbsIds = serializers.ListField(child=serializers.UUIDField(), required=False)
        s = Patch(data=request.data)
        s.is_valid(raise_exception=True)
        v = s.validated_data
        data = {**({'title': v['title']} if 'title' in v else {}), **({'wbs_ids': v['wbsIds']} if 'wbsIds' in v else {})}
        svc.update_drawing(request.user, self.authz, d, v['expectedVersion'], data)
        return Response({'id': str(d.pk)})

    @action(detail=True, methods=['post'])
    def revisions(self, request, pk=None):
        return self._rev(request, pk)

    @idempotent
    def _rev(self, request, pk=None):
        d = self.drawing(pk)
        s = RevisionIn(data=request.data)
        s.is_valid(raise_exception=True)
        v = s.validated_data
        r = svc.add_revision(request.user, self.authz, d, v['revisionCode'], v['purpose'], v['changeNote'], v['clientApprovalRef'])
        return Response(rev_out(r, self.authz, request.user, True), status=201)


class DrawingRevisionViewSet(Base):
    def retrieve(self, request, pk=None):
        return Response(rev_out(self.rev(pk), self.authz, request.user, True))

    def partial_update(self, request, pk=None):
        class Patch(serializers.Serializer):
            expectedVersion = serializers.IntegerField(min_value=1)
            purpose = serializers.ChoiceField(choices=DRAWING_PURPOSES, required=False)
            changeNote = serializers.CharField(max_length=2000, required=False, allow_blank=True)
            clientApprovalRef = serializers.CharField(max_length=200, required=False, allow_blank=True)
        s = Patch(data=request.data)
        s.is_valid(raise_exception=True)
        v = s.validated_data
        data = {k2: v[k1] for k1, k2 in (('purpose', 'purpose'), ('changeNote', 'change_note'), ('clientApprovalRef', 'client_approval_ref')) if k1 in v}
        r = svc.update_revision(request.user, self.authz, self.rev(pk), v['expectedVersion'], data)
        return Response(rev_out(self.rev(r.pk), self.authz, request.user, True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        s = Decision(data=request.data)
        s.is_valid(raise_exception=True)
        v = s.validated_data
        r = svc.transition(request.user, self.authz, self.rev(pk), v['action'], v['expectedVersion'], v['note'], v['recipients'])
        return Response(rev_out(self.rev(r.pk), self.authz, request.user, True))

    @action(detail=True, methods=['post'])
    def acknowledge(self, request, pk=None):
        svc.acknowledge(request.user, self.rev(pk), str(request.data.get('note', '')))
        return Response(rev_out(self.rev(pk), self.authz, request.user, True))

    @action(detail=False, methods=['get'], url_path='my-pending')
    def my_pending(self, request):
        rows = DrawingDistribution.objects.filter(user=request.user, acknowledged_at__isnull=True, revision__status='issued').select_related('revision__drawing')
        return Response({'items': [{'id': str(x.revision_id), 'number': x.revision.drawing.number, 'revisionCode': x.revision.revision_code, 'title': x.revision.drawing.title} for x in rows]})
