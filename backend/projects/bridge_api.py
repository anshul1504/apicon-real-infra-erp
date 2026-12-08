"""⭐ Bridge registers API: structure elements, stage records (piling / casting / stressing / grouting / launching), BBS."""
from functools import cached_property

from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.models import Project
from iam.authz import Authz
from workflow import engine

from . import bridge as svc
from .budgets import _plain
from .models import ELEMENT_TYPES, Bbs, Drawing, DrawingRevision, StageRecord, StructureElement, WbsNode


def name_of(u):
    return (u.get_full_name() or u.username) if u else None


def rec_out(r):
    return {'id': str(r.pk), 'stage': r.stage, 'completedOn': r.completed_on, 'reference': r.reference, 'ieApprovalRef': r.ie_approval_ref, 'data': r.data,
            'remarks': r.remarks, 'flags': r.flags, 'by': name_of(r.actor), 'verifiedBy': name_of(r.verified_by), 'verifiedAt': r.verified_at, 'at': r.at}


def el_out(e, full=False):
    pr = svc.progress(e)
    out = {'id': str(e.pk), 'type': e.element_type, 'code': e.code, 'name': e.name, 'chainage': e.chainage, 'spanLengthM': _plain(e.span_length_m),
           'parentId': str(e.parent_id) if e.parent_id else None, 'parent': e.parent.code if e.parent_id else None, 'wbs': e.wbs.code if e.wbs_id else None,
           'drawing': e.drawing.number if e.drawing_id else None, 'stages': e.stages, 'design': e.design, 'progress': pr,
           'flags': sum(len(r.flags) for r in e.stage_records.all()), 'unverified': sum(1 for r in e.stage_records.all() if not r.verified_at)}
    if full:
        out['records'] = [rec_out(r) for r in e.stage_records.select_related('actor', 'verified_by')]
        out['bbs'] = [{'id': str(b.pk), 'documentNo': b.document_no, 'revision': b.revision, 'status': b.status, 'totalKg': _plain(b.total_kg)} for b in e.bbs.order_by('-revision')]
    return out


def bbs_out(b, authz, user):
    acts = []
    if b.status in ('draft', 'returned', 'rejected') and authz.can(b.RESOURCE, 'submit', b).allowed:
        acts += ['submit', 'cancel']
    if b.status == 'in_review' and engine.eligible_task(b, user, authz)[0]:
        acts += ['approve', 'return', 'reject']
    by_dia = {}
    for l in b.lines.all():
        by_dia[l.dia_mm] = by_dia.get(l.dia_mm, 0) + l.weight_kg
    return _plain({'id': str(b.pk), 'documentNo': b.document_no, 'revision': b.revision, 'status': b.status, 'version': b.version, 'element': b.element.code,
                   'elementId': str(b.element_id), 'projectId': str(b.project_id), 'entityId': str(b.entity_id), 'totalKg': b.total_kg,
                   'drawing': f'{b.drawing_revision.drawing.number} {b.drawing_revision.revision_code}' if b.drawing_revision_id else None,
                   'lines': [{'barMark': l.bar_mark, 'diaMm': l.dia_mm, 'shapeCode': l.shape_code, 'members': l.members, 'barsPerMember': l.bars_per_member,
                              'cutLengthMm': l.cut_length_mm, 'totalLengthM': l.total_length_m, 'unitWeight': l.unit_weight, 'weightKg': l.weight_kg, 'remarks': l.remarks}
                             for l in b.lines.order_by('bar_mark')],
                   'byDia': [{'diaMm': k, 'kg': v} for k, v in sorted(by_dia.items())], 'approvals': engine.history(b), 'permittedTransitions': acts,
                   'canEdit': b.status in ('draft', 'returned', 'rejected') and authz.can(b.RESOURCE, 'edit_draft', b).allowed})


class Base(viewsets.ViewSet):
    @cached_property
    def authz(self):
        return Authz(self.request.user)

    def project(self, pk):
        p = Project.objects.filter(pk=pk, org=self.request.user.org).first()
        if not p or not self.authz.check('bridge_register', 'view', entity_id=p.entity_id, project_id=p.pk).allowed:
            raise Http404
        return p

    def element(self, pk):
        e = StructureElement.objects.filter(pk=pk, project__org=self.request.user.org).select_related('project', 'parent', 'wbs', 'drawing').first()
        if not e:
            raise Http404
        self.project(e.project_id)
        return e


class ProjectBridgeViewSet(Base):
    def retrieve(self, request, pk=None):
        p = self.project(pk)
        els = StructureElement.objects.filter(project=p).select_related('parent', 'wbs', 'drawing').prefetch_related('stage_records')
        can = lambda a, r='bridge_register': self.authz.check(r, a, entity_id=p.entity_id, project_id=p.pk).allowed
        return Response({'project': {'id': str(p.pk), 'code': p.code}, 'items': [el_out(e) for e in els], 'types': ELEMENT_TYPES, 'defaults': svc.DEFAULT_STAGES,
                         'castStages': svc.CAST_STAGES, 'steel': svc.steel_summary(p),
                         'wbs': [{'id': str(w.pk), 'code': w.code} for w in WbsNode.objects.filter(project=p, is_active=True).order_by('code')],
                         'drawings': [{'id': str(d.pk), 'number': d.number} for d in Drawing.objects.filter(project=p)],
                         'permissions': {'element': p.status != 'closed' and can('edit_draft'), 'record': p.status != 'closed' and can('create_draft'), 'verify': can('verify'),
                                         'bbs': can('create_draft', 'bbs')}})

    @action(detail=True, methods=['post'])
    def elements(self, request, pk=None):
        class In(serializers.Serializer):
            elementType = serializers.ChoiceField(choices=ELEMENT_TYPES, source='element_type')
            code = serializers.CharField(max_length=40)
            name = serializers.CharField(max_length=200, required=False, allow_blank=True)
            chainage = serializers.CharField(max_length=30, required=False, allow_blank=True)
            spanLengthM = serializers.DecimalField(max_digits=8, decimal_places=3, required=False, allow_null=True, source='span_length_m')
            parentId = serializers.UUIDField(required=False, allow_null=True)
            wbsId = serializers.UUIDField(required=False, allow_null=True)
            drawingId = serializers.UUIDField(required=False, allow_null=True)
            stages = serializers.ListField(child=serializers.CharField(max_length=60), required=False)
            design = serializers.DictField(required=False)
        p = self.project(pk)
        s = In(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        for k, m in (('parentId', StructureElement), ('wbsId', WbsNode), ('drawingId', Drawing)):
            v = d.pop(k, None)
            d[k[:-2]] = m.objects.filter(pk=v).first() if v else None
        e = svc.element_create(request.user, self.authz, p, d)
        return Response(el_out(e, True), status=201)


class ElementViewSet(Base):
    def retrieve(self, request, pk=None):
        return Response(_plain(self.full(self.element(pk))))

    def full(self, e):
        p = e.project
        can = lambda a, r='bridge_register': self.authz.check(r, a, entity_id=p.entity_id, project_id=p.pk).allowed
        return {**el_out(e, True), 'projectId': str(p.pk), 'entityId': str(p.entity_id),
                'permissions': {'record': p.status != 'closed' and can('create_draft'), 'verify': can('verify'), 'bbs': can('create_draft', 'bbs')}}

    @action(detail=True, methods=['post'])
    def stages(self, request, pk=None):
        class In(serializers.Serializer):
            stage = serializers.CharField(max_length=60)
            completedOn = serializers.DateField()
            reference = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')
            ieApprovalRef = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')
            remarks = serializers.CharField(max_length=1000, required=False, allow_blank=True, default='')
            data = serializers.DictField(required=False, default=dict)
        e = self.element(pk)
        s = In(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        svc.record_stage(request.user, self.authz, e, d['stage'], d['completedOn'], d['data'], d['reference'], d['ieApprovalRef'], d['remarks'])
        return Response(_plain(self.full(self.element(pk))), status=201)

    @action(detail=True, methods=['post'], url_path=r'records/(?P<rid>[0-9a-f-]+)/(?P<op>verify|update)')
    def record(self, request, pk=None, rid=None, op=None):
        e = self.element(pk)
        r = StageRecord.objects.filter(pk=rid, element=e).first()
        if not r:
            raise Http404
        if op == 'verify':
            svc.verify_stage(request.user, self.authz, r)
        else:
            svc.update_stage_data(request.user, self.authz, r, dict(request.data.get('data') or {}))
        return Response(_plain(self.full(self.element(pk))))

    @action(detail=True, methods=['post'])
    def bbs(self, request, pk=None):
        e = self.element(pk)
        dr = DrawingRevision.objects.filter(pk=request.data.get('drawingRevisionId')).first() if request.data.get('drawingRevisionId') else None
        b = svc.bbs_create(request.user, self.authz, e, list(request.data.get('lines') or []), dr)
        return Response(bbs_out(b, self.authz, request.user), status=201)


class BbsViewSet(Base):
    def fetch(self, pk):
        b = Bbs.objects.filter(pk=pk, org=self.request.user.org).filter(self.authz.scope_q('bbs', 'view')).select_related('element', 'drawing_revision__drawing').first()
        if not b:
            raise Http404
        return b

    def retrieve(self, request, pk=None):
        return Response(bbs_out(self.fetch(pk), self.authz, request.user))

    def partial_update(self, request, pk=None):
        b = svc.bbs_update(request.user, self.authz, self.fetch(pk), request.data.get('expectedVersion'), list(request.data.get('lines') or []))
        return Response(bbs_out(self.fetch(b.pk), self.authz, request.user))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        b = svc.bbs_transition(request.user, self.authz, self.fetch(pk), str(request.data.get('action', '')), request.data.get('expectedVersion'), str(request.data.get('note', '')))
        return Response(bbs_out(self.fetch(b.pk), self.authz, request.user))
