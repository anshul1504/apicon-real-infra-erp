"""PL-08 WBS API: project tree, draft node maintenance, publish, structure versions and PM-approved revisions."""
from functools import cached_property

from django.db import transaction
from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.models import Project
from core.services import DomainError
from iam.authz import Authz
from iam.models import User
from masters.models import Uom
from workflow import engine

from . import wbs as svc
from .models import WbsChange, WbsNode, WbsNodeEvent, WbsStructureVersion


class NodeIn(serializers.Serializer):
    parentId = serializers.UUIDField(required=False, allow_null=True)
    code = serializers.CharField(max_length=40)
    name = serializers.CharField(max_length=200)
    quantity = serializers.DecimalField(max_digits=18, decimal_places=3, required=False, allow_null=True)
    uomId = serializers.UUIDField(required=False, allow_null=True)
    ownerId = serializers.UUIDField(required=False, allow_null=True)
    costCode = serializers.CharField(max_length=40, required=False, allow_blank=True)
    deliverable = serializers.CharField(max_length=300, required=False, allow_blank=True)
    sortOrder = serializers.IntegerField(min_value=0, max_value=100000, required=False)


class ChangeLine(serializers.Serializer):
    nodeId = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=svc.KINDS)
    parentId = serializers.UUIDField(required=False, allow_null=True)
    code = serializers.CharField(max_length=40, required=False)
    quantity = serializers.DecimalField(max_digits=18, decimal_places=3, required=False)
    uomId = serializers.UUIDField(required=False, allow_null=True)


class ChangeIn(serializers.Serializer):
    reason = serializers.CharField(max_length=2000)
    lines = ChangeLine(many=True)


class Decision(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'cancel'])
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default='')


def name_of(u):
    return (u.get_full_name() or u.username) if u else None


def q(v):
    return None if v is None else f'{v.normalize():f}'


def change_out(c, authz, user):
    acts = []
    if c.status in svc.EDITABLE and authz.can(c.RESOURCE, 'submit', c).allowed:
        acts += ['submit', 'cancel']
    if c.status == 'in_review' and engine.eligible_task(c, user, authz)[0]:
        acts += ['approve', 'return', 'reject']
    return {'id': str(c.pk), 'documentNo': c.document_no, 'status': c.status, 'version': c.version, 'projectId': str(c.project_id),
            'project': c.project.code, 'entityId': str(c.entity_id), 'reason': c.reason, 'lines': c.lines, 'appliedAt': c.applied_at,
            'createdBy': name_of(c.created_by), 'createdAt': c.created_at, 'approvals': engine.history(c), 'permittedTransitions': acts}


class Base(viewsets.ViewSet):
    @cached_property
    def authz(self):
        return Authz(self.request.user)

    def project(self, pk):
        p = Project.objects.filter(pk=pk, org=self.request.user.org).first()
        if not p or not self.authz.check('wbs', 'view', entity_id=p.entity_id, project_id=p.pk).allowed:
            raise Http404
        return p

    def node(self, pk):
        n = WbsNode.objects.filter(pk=pk, project__org=self.request.user.org).select_related('project').first()
        if not n:
            raise Http404
        self.project(n.project_id)
        return n

    def data(self, d, project):
        out = {}
        m = {'code': 'code', 'name': 'name', 'quantity': 'quantity', 'costCode': 'cost_code', 'deliverable': 'deliverable', 'sortOrder': 'sort_order'}
        for k, v in m.items():
            if k in d:
                out[v] = d[k]
        if 'parentId' in d:
            out['parent'] = WbsNode.objects.filter(pk=d['parentId']).first() if d['parentId'] else None
            if d['parentId'] and (not out['parent'] or out['parent'].project_id != project.pk):
                raise DomainError('Parent must be in the same project', code='WBS_CROSS_PROJECT', status=409)
        if 'uomId' in d:
            out['uom'] = Uom.objects.filter(pk=d['uomId'], org_id=project.org_id).first() if d['uomId'] else None
        if 'ownerId' in d:
            out['owner'] = User.objects.filter(pk=d['ownerId'], org_id=project.org_id, is_active=True).first() if d['ownerId'] else None
            if d['ownerId'] and not out['owner']:
                raise DomainError('Choose an active user as owner', field_errors={'ownerId': ['Invalid']})
        return out


class ProjectWbsViewSet(Base):
    def retrieve(self, request, pk=None):
        p = self.project(pk)
        items = svc.nodes(p)
        paths = svc.paths(items)
        refs = svc.reference_counts(p)
        kids = {}
        for n in items:
            kids[n.parent_id] = kids.get(n.parent_id, 0) + 1
        can = lambda a: self.authz.check('wbs', a, entity_id=p.entity_id, project_id=p.pk).allowed
        last = WbsStructureVersion.objects.filter(project=p).order_by('-version_no').first()
        open_change = WbsChange.objects.filter(project=p, status__in=['draft', 'returned', 'in_review']).first()
        rows = [{'id': str(n.pk), 'parentId': str(n.parent_id) if n.parent_id else None, 'code': n.code, 'name': n.name, 'path': paths[n.pk],
                 'depth': paths[n.pk].count(' / '), 'quantity': q(n.quantity), 'uomId': str(n.uom_id) if n.uom_id else None, 'uom': n.uom.code if n.uom_id else None,
                 'ownerId': str(n.owner_id) if n.owner_id else None, 'owner': name_of(n.owner), 'costCode': n.cost_code, 'deliverable': n.deliverable,
                 'sortOrder': n.sort_order, 'isActive': n.is_active, 'published': bool(n.published_at), 'references': refs.get(n.pk, {}),
                 'posted': bool(n.published_at) or bool(refs.get(n.pk)), 'children': kids.get(n.pk, 0), 'version': n.version}
                for n in sorted(items, key=lambda n: (paths[n.pk].count(' / '), n.sort_order, n.code))]
        writable = p.status != 'closed'
        return Response({'project': {'id': str(p.pk), 'code': p.code, 'name': p.name, 'status': p.status, 'entityId': str(p.entity_id)},
                         'items': rows, 'drafts': sum(1 for r in rows if not r['published']),
                         'currentVersion': last.version_no if last else 0,
                         'openChange': {'id': str(open_change.pk), 'documentNo': open_change.document_no, 'status': open_change.status} if open_change else None,
                         'uoms': [{'id': str(u.pk), 'code': u.code} for u in Uom.objects.filter(org_id=p.org_id, is_active=True).order_by('code')],
                         'owners': [{'id': str(u.pk), 'name': name_of(u)} for u in User.objects.filter(org_id=p.org_id, is_active=True, party_id__isnull=True).order_by('first_name')],
                         'permissions': {'create': writable and can('create_draft'), 'edit': writable and can('edit_draft'), 'publish': writable and can('submit'),
                                         'revise': writable and self.authz.check('wbs_change', 'create_draft', entity_id=p.entity_id, project_id=p.pk).allowed}})

    @action(detail=True, methods=['post'])
    def nodes(self, request, pk=None):
        return self._node(request, pk)

    @idempotent
    def _node(self, request, pk=None):
        p = self.project(pk)
        s = NodeIn(data=request.data)
        s.is_valid(raise_exception=True)
        n = svc.create_node(request.user, self.authz, p, self.data(s.validated_data, p))
        return Response({'id': str(n.pk), 'code': n.code}, status=201)

    @action(detail=True, methods=['post'])
    def publish(self, request, pk=None):
        v = svc.publish(request.user, self.authz, self.project(pk), str(request.data.get('note', ''))[:2000])
        return Response({'version': v.version_no, 'nodes': len(v.tree)})

    @action(detail=True, methods=['get'])
    def versions(self, request, pk=None):
        p = self.project(pk)
        return Response({'items': [{'id': str(v.pk), 'version': v.version_no, 'reason': v.reason, 'nodes': len(v.tree), 'by': name_of(v.created_by), 'at': v.at,
                                    'change': v.change.document_no if v.change_id else None, 'tree': v.tree if request.query_params.get('full') else None}
                                   for v in WbsStructureVersion.objects.filter(project=p).select_related('created_by', 'change')]})

    @action(detail=True, methods=['get', 'post'])
    def changes(self, request, pk=None):
        p = self.project(pk)
        if request.method == 'GET':
            qs = WbsChange.objects.filter(project=p).filter(self.authz.scope_q('wbs_change', 'view')).select_related('project', 'created_by').order_by('-created_at')
            return Response({'items': [change_out(c, self.authz, request.user) for c in qs]})
        return self._change(request, pk)

    @idempotent
    def _change(self, request, pk=None):
        p = self.project(pk)
        s = ChangeIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        lines = [{'node': ln['nodeId'], 'kind': ln['kind'], **({'parent': ln.get('parentId')} if 'parentId' in ln else {}),
                  **({'code': ln['code']} if 'code' in ln else {}), **({'quantity': ln['quantity']} if 'quantity' in ln else {}),
                  **({'uom': ln['uomId']} if ln.get('uomId') else {})} for ln in d['lines']]
        c = svc.change_create(request.user, self.authz, p, d['reason'], lines)
        return Response(change_out(c, self.authz, request.user), status=201)


class WbsNodeViewSet(Base):
    def partial_update(self, request, pk=None):
        n = self.node(pk)

        class Patch(NodeIn):
            expectedVersion = serializers.IntegerField(min_value=1)
        s = Patch(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        if 'expectedVersion' not in d:
            raise DomainError('expectedVersion is required', field_errors={'expectedVersion': ['required']})
        n = svc.update_node(request.user, self.authz, n, d.pop('expectedVersion'), self.data(d, n.project))
        return Response({'id': str(n.pk), 'version': n.version})

    def destroy(self, request, pk=None):
        svc.delete_node(request.user, self.authz, self.node(pk))
        return Response(status=204)

    @action(detail=True, methods=['get'])
    def history(self, request, pk=None):
        n = self.node(pk)
        return Response({'items': [{'kind': e.kind, 'before': e.before, 'after': e.after, 'change': e.change.document_no if e.change_id else None,
                                    'actor': name_of(e.actor), 'at': e.at} for e in WbsNodeEvent.objects.filter(node=n).select_related('actor', 'change')]})


class WbsChangeViewSet(viewsets.ViewSet):
    @cached_property
    def authz(self):
        return Authz(self.request.user)

    def fetch(self, pk):
        c = WbsChange.objects.filter(pk=pk, org=self.request.user.org).filter(self.authz.scope_q('wbs_change', 'view')).select_related('project', 'created_by').first()
        if not c:
            raise Http404
        return c

    def retrieve(self, request, pk=None):
        return Response(change_out(self.fetch(pk), self.authz, request.user))

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def transitions(self, request, pk=None):
        s = Decision(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        c = svc.change_transition(request.user, self.authz, self.fetch(pk), d['action'], d['expectedVersion'], d['note'])
        return Response(change_out(WbsChange.objects.select_related('project', 'created_by').get(pk=c.pk), self.authz, request.user))
