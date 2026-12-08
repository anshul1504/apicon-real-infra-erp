"""PL-03/04 API: rate master, estimate revisions, build-up, import, variance, resource requirement and export."""
import csv
from decimal import Decimal
from functools import cached_property

from django.http import Http404, HttpResponse
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.models import LegalEntity, Project, Site
from core.services import DomainError
from iam.authz import Authz
from masters.models import Item, Uom
from workflow import engine

from . import estimates as svc
from .models import RESOURCE_TYPES, BoqLine, EstimateLine, EstimateResource, ProjectEstimate, ResourceRate, WbsNode

D0 = Decimal('0')


class RateIn(serializers.Serializer):
    entityId = serializers.UUIDField()
    resourceType = serializers.ChoiceField(choices=RESOURCE_TYPES)
    code = serializers.CharField(max_length=40)
    name = serializers.CharField(max_length=200)
    uomId = serializers.UUIDField()
    rate = serializers.DecimalField(max_digits=18, decimal_places=4, min_value=D0)
    effectiveFrom = serializers.DateField()
    source = serializers.CharField(max_length=300)
    itemId = serializers.UUIDField(required=False, allow_null=True)


class EstimateIn(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    rateDate = serializers.DateField(required=False, allow_null=True)
    overheadPct = serializers.DecimalField(max_digits=6, decimal_places=2, min_value=D0, max_value=Decimal('100'), default=D0)
    fromBoq = serializers.BooleanField(default=False)


class LineIn(serializers.Serializer):
    key = serializers.CharField(max_length=40)
    description = serializers.CharField(max_length=500)
    uom = serializers.CharField(max_length=10)
    quantity = serializers.DecimalField(max_digits=18, decimal_places=3, min_value=Decimal('0.001'))
    qtySource = serializers.CharField(max_length=200)
    wbsId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    boqLineId = serializers.UUIDField(required=False, allow_null=True)
    sortOrder = serializers.IntegerField(min_value=0, required=False)


class ResourceIn(serializers.Serializer):
    resourceType = serializers.ChoiceField(choices=RESOURCE_TYPES)
    code = serializers.CharField(max_length=40)
    name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    uom = serializers.CharField(max_length=10, required=False, allow_blank=True)
    norm = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=D0, required=False, allow_null=True)
    productivity = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=D0, required=False, allow_null=True)
    wastagePct = serializers.DecimalField(max_digits=6, decimal_places=2, min_value=D0, max_value=Decimal('100'), default=D0)
    rate = serializers.DecimalField(max_digits=18, decimal_places=4, min_value=D0, required=False, allow_null=True)
    rateSource = serializers.CharField(max_length=300, required=False, allow_blank=True)
    refresh = serializers.BooleanField(required=False, default=False)


class Decision(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'cancel'])
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default='')


LMAP = {'key': 'key', 'description': 'description', 'uom': 'uom', 'quantity': 'quantity', 'qtySource': 'qty_source', 'sortOrder': 'sort_order'}
RMAP = {'resourceType': 'resource_type', 'code': 'code', 'name': 'name', 'uom': 'uom', 'norm': 'norm', 'productivity': 'productivity',
        'wastagePct': 'wastage_pct', 'rate': 'rate', 'rateSource': 'rate_source', 'refresh': 'refresh'}


def n(v):
    return None if v is None else f'{Decimal(v).normalize():f}'


def name_of(u):
    return (u.get_full_name() or u.username) if u else None


def rate_out(r):
    return {'id': str(r.pk), 'entityId': str(r.entity_id), 'resourceType': r.resource_type, 'code': r.code, 'name': r.name, 'uom': r.uom.code, 'rate': n(r.rate),
            'effectiveFrom': r.effective_from, 'source': r.source, 'item': r.item.code if r.item_id else None, 'createdBy': name_of(r.created_by), 'createdAt': r.created_at}


def head(e):
    return {'id': str(e.pk), 'documentNo': e.document_no, 'revision': e.revision_no, 'status': e.status, 'version': e.version, 'title': e.title,
            'rateDate': e.rate_date, 'overheadPct': n(e.overhead_pct), 'directCost': n(e.direct_cost), 'overhead': n(e.overhead), 'total': n(e.total),
            'varianceNote': e.variance_note, 'previous': e.previous.document_no if e.previous_id else None, 'approvedAt': e.approved_at,
            'projectId': str(e.project_id), 'project': e.project.code, 'entityId': str(e.entity_id), 'createdBy': name_of(e.created_by), 'createdAt': e.created_at}


class Base(viewsets.ViewSet):
    @cached_property
    def authz(self):
        return Authz(self.request.user)

    def project(self, pk):
        p = Project.objects.filter(pk=pk, org=self.request.user.org).first()
        if not p or not self.authz.check('estimate', 'view', entity_id=p.entity_id, project_id=p.pk).allowed:
            raise Http404
        return p

    def est(self, pk):
        e = ProjectEstimate.objects.filter(pk=pk, org=self.request.user.org).filter(self.authz.scope_q('estimate', 'view')).select_related('project', 'previous', 'created_by').first()
        if not e:
            raise Http404
        return e

    def detail_out(self, e):
        e = ProjectEstimate.objects.select_related('project', 'previous', 'created_by').get(pk=e.pk)
        out = head(e)
        out['lines'] = [{'id': str(l.pk), 'key': l.key, 'description': l.description, 'uom': l.uom, 'quantity': n(l.quantity), 'qtySource': l.qty_source,
                         'wbsId': str(l.wbs_id) if l.wbs_id else None, 'wbs': l.wbs.code if l.wbs_id else None, 'siteId': str(l.site_id) if l.site_id else None,
                         'site': l.site.code if l.site_id else None, 'boqLineId': str(l.boq_line_id) if l.boq_line_id else None,
                         'directCost': n(l.direct_cost), 'unitRate': n(l.unit_rate), 'amount': n(l.amount),
                         'resources': [{'id': str(r.pk), 'resourceType': r.resource_type, 'code': r.code, 'name': r.name, 'uom': r.uom, 'norm': n(r.norm),
                                        'productivity': n(r.productivity), 'wastagePct': n(r.wastage_pct), 'rate': n(r.rate), 'rateDate': r.rate_date,
                                        'rateSource': r.rate_source, 'fromMaster': bool(r.rate_ref_id), 'qtyBeforeWastage': n(r.qty_before_wastage), 'qty': n(r.qty),
                                        'cost': n(r.cost)} for r in l.resources.all()]}
                        for l in e.lines.select_related('wbs', 'site').prefetch_related('resources')]
        out['issues'] = svc.issues(e)
        acts = []
        if e.status in svc.EDITABLE and self.authz.can(e.RESOURCE, 'submit', e).allowed:
            acts += ['submit', 'cancel']
        if e.status == 'in_review' and engine.eligible_task(e, self.request.user, self.authz)[0]:
            acts += ['approve', 'return', 'reject']
        out['permittedTransitions'] = acts
        out['permissions'] = {'edit': e.status in svc.EDITABLE and self.authz.can(e.RESOURCE, 'edit_draft', e).allowed}
        out['approvals'] = engine.history(e)
        out['wbs'] = [{'id': str(w.pk), 'code': w.code, 'name': w.name} for w in WbsNode.objects.filter(project=e.project, is_active=True).order_by('code')]
        out['sites'] = [{'id': str(s.pk), 'code': s.code} for s in Site.objects.filter(project=e.project, is_active=True).order_by('code')]
        out['rates'] = [{'code': r.code, 'name': r.name, 'uom': r.uom.code, 'type': r.resource_type} for r in
                        ResourceRate.objects.filter(entity_id=e.entity_id).select_related('uom').order_by('code', '-effective_from').distinct('code')]
        return out


class RateViewSet(Base):
    def list(self, request):
        ents = [g.entity_id for g in self.authz.grantables if (g.role, 'resource_rate', 'view') in self.authz.grants]
        qs = ResourceRate.objects.filter(entity_id__in=ents).select_related('uom', 'item', 'created_by')
        p = request.query_params
        if p.get('entity'):
            qs = qs.filter(entity_id=p['entity'])
        if p.get('code'):
            qs = qs.filter(code=p['code'].upper())
        if p.get('q'):
            qs = qs.filter(name__icontains=p['q']) | qs.filter(code__icontains=p['q'])
        rows = [rate_out(r) for r in qs.order_by('code', '-effective_from')[:1000]]
        create = sorted({str(g.entity_id) for g in self.authz.grantables if (g.role, 'resource_rate', 'create_draft') in self.authz.grants})
        return Response({'items': rows, 'permissions': {'createEntities': create},
                         'uoms': [{'id': str(u.pk), 'code': u.code} for u in Uom.objects.filter(org=request.user.org, is_active=True).order_by('code')]})

    @idempotent
    def create(self, request):
        s = RateIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        entity = LegalEntity.objects.filter(pk=d['entityId'], org=request.user.org).first()
        uom = Uom.objects.filter(pk=d['uomId'], org=request.user.org).first()
        if not entity or not uom:
            raise DomainError('Choose a legal entity and UOM', field_errors={'uomId': ['Invalid']})
        item = Item.objects.filter(pk=d['itemId'], org=request.user.org).first() if d.get('itemId') else None
        r = svc.add_rate(request.user, self.authz, entity, {'resource_type': d['resourceType'], 'code': d['code'], 'name': d['name'], 'uom': uom, 'rate': d['rate'],
                                                             'effective_from': d['effectiveFrom'], 'source': d['source'], 'item': item})
        return Response(rate_out(r), status=201)


class ProjectEstimateViewSet(Base):
    def retrieve(self, request, pk=None):
        p = self.project(pk)
        revs = ProjectEstimate.objects.filter(project=p).filter(self.authz.scope_q('estimate', 'view')).select_related('project', 'previous', 'created_by').order_by('-revision_no')
        probe = ProjectEstimate(org_id=p.org_id, entity_id=p.entity_id, project=p, created_by=request.user)
        ap = svc.approved(p)
        return Response({'project': {'id': str(p.pk), 'code': p.code, 'status': p.status}, 'approved': head(ap) if ap else None,
                         'revisions': [head(e) for e in revs], 'open': next((head(e) for e in revs if e.status in svc.OPEN), None),
                         'permissions': {'create': p.status != 'closed' and self.authz.can('estimate', 'create_draft', probe).allowed}})

    @action(detail=True, methods=['post'])
    def revisions(self, request, pk=None):
        return self._rev(request, pk)

    @idempotent
    def _rev(self, request, pk=None):
        s = EstimateIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        e = svc.create(request.user, self.authz, self.project(pk), d['title'], d.get('rateDate'), d['overheadPct'], d['fromBoq'])
        return Response(self.detail_out(e), status=201)


class EstimateViewSet(Base):
    def retrieve(self, request, pk=None):
        return Response(self.detail_out(self.est(pk)))

    def partial_update(self, request, pk=None):
        class Patch(serializers.Serializer):
            expectedVersion = serializers.IntegerField(min_value=1)
            title = serializers.CharField(max_length=200, required=False)
            rateDate = serializers.DateField(required=False)
            overheadPct = serializers.DecimalField(max_digits=6, decimal_places=2, min_value=D0, max_value=Decimal('100'), required=False)
            varianceNote = serializers.CharField(max_length=5000, required=False, allow_blank=True)
        s = Patch(data=request.data)
        s.is_valid(raise_exception=True)
        v = s.validated_data
        data = {b: v[a] for a, b in (('title', 'title'), ('rateDate', 'rate_date'), ('overheadPct', 'overhead_pct'), ('varianceNote', 'variance_note')) if a in v}
        return Response(self.detail_out(svc.update(request.user, self.authz, self.est(pk), v['expectedVersion'], data)))

    def _ldata(self, d, e):
        out = {LMAP[k]: v for k, v in d.items() if k in LMAP}
        if 'wbsId' in d:
            out['wbs'] = WbsNode.objects.filter(pk=d['wbsId']).first() if d['wbsId'] else None
        if 'siteId' in d:
            out['site'] = Site.objects.filter(pk=d['siteId']).first() if d['siteId'] else None
        if 'boqLineId' in d:
            out['boq_line'] = BoqLine.objects.filter(pk=d['boqLineId']).select_related('boq').first() if d['boqLineId'] else None
        return out

    @action(detail=True, methods=['post'])
    def lines(self, request, pk=None):
        e = self.est(pk)
        s = LineIn(data=request.data)
        s.is_valid(raise_exception=True)
        svc.add_line(request.user, self.authz, e, self._ldata(s.validated_data, e))
        return Response(self.detail_out(e), status=201)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'lines/(?P<lid>[0-9a-f-]+)')
    def line(self, request, pk=None, lid=None):
        e = self.est(pk)
        ln = EstimateLine.objects.filter(pk=lid, estimate=e).first()
        if not ln:
            raise Http404
        if request.method == 'DELETE':
            svc.delete_line(request.user, self.authz, ln)
        else:
            s = LineIn(data=request.data, partial=True)
            s.is_valid(raise_exception=True)
            svc.update_line(request.user, self.authz, ln, self._ldata(s.validated_data, e))
        return Response(self.detail_out(e))

    @action(detail=True, methods=['post'], url_path=r'lines/(?P<lid>[0-9a-f-]+)/resources')
    def resources(self, request, pk=None, lid=None):
        e = self.est(pk)
        ln = EstimateLine.objects.filter(pk=lid, estimate=e).first()
        if not ln:
            raise Http404
        s = ResourceIn(data=request.data)
        s.is_valid(raise_exception=True)
        svc.add_resource(request.user, self.authz, ln, {RMAP[k]: v for k, v in s.validated_data.items() if k in RMAP})
        return Response(self.detail_out(e), status=201)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'resources/(?P<rid>[0-9a-f-]+)')
    def resource(self, request, pk=None, rid=None):
        e = self.est(pk)
        r = EstimateResource.objects.filter(pk=rid, line__estimate=e).select_related('line__estimate').first()
        if not r:
            raise Http404
        if request.method == 'DELETE':
            svc.delete_resource(request.user, self.authz, r)
        else:
            s = ResourceIn(data=request.data, partial=True)
            s.is_valid(raise_exception=True)
            svc.update_resource(request.user, self.authz, r, {RMAP[k]: v for k, v in s.validated_data.items() if k in RMAP})
        return Response(self.detail_out(e))

    @action(detail=True, methods=['post'], url_path='refresh-rates')
    def refresh_rates(self, request, pk=None):
        svc.refresh_rates(request.user, self.authz, self.est(pk))
        return Response(self.detail_out(self.est(pk)))

    @action(detail=True, methods=['post'], url_path='import')
    def import_file(self, request, pk=None):
        e = self.est(pk)
        f = request.FILES.get('file')
        text = f.read().decode('utf-8-sig') if f else str(request.data.get('csv', ''))
        if len(text) > 2_000_000:
            raise DomainError('File too large (2 MB max)', field_errors={'file': ['Too large']})
        result = svc.import_csv(request.user, self.authz, e, text)
        return Response({**result, 'estimate': self.detail_out(e)})

    @action(detail=True, methods=['get'])
    def variance(self, request, pk=None):
        return Response(svc.variance(self.est(pk)))

    @action(detail=True, methods=['get'])
    def requirements(self, request, pk=None):
        g = request.query_params.get('group', 'resource')
        return Response({'group': g, 'items': svc.requirements(self.est(pk), g if g in ('wbs', 'site') else 'resource')})

    @action(detail=True, methods=['get'])
    def export(self, request, pk=None):
        e = self.est(pk)
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = f'attachment; filename="{e.document_no.replace("/", "-")}-build-up.csv"'
        w = csv.writer(resp)
        w.writerow(['Item', 'Description', 'WBS', 'Site', 'UOM', 'Quantity', 'Quantity source', 'Resource type', 'Resource', 'Resource UOM', 'Norm per unit',
                    'Productivity', 'Wastage %', 'Qty before wastage', 'Qty incl. wastage', 'Rate (INR)', 'Rate date', 'Rate basis', 'Cost (INR)',
                    'Line direct cost', f'Overhead {e.overhead_pct}% basis direct cost', 'Unit rate (INR)', 'Amount (INR)'])
        safe = lambda v: f"'{v}" if isinstance(v, str) and v[:1] in ('=', '+', '-', '@') else v
        for l in e.lines.select_related('wbs', 'site').prefetch_related('resources'):
            for r in l.resources.all():
                w.writerow([safe(x) for x in [l.key, l.description, l.wbs.code if l.wbs_id else '', l.site.code if l.site_id else '', l.uom, n(l.quantity), l.qty_source,
                            r.resource_type, f'{r.code} {r.name}', r.uom, n(r.norm), n(r.productivity) or '', n(r.wastage_pct), n(r.qty_before_wastage), n(r.qty),
                            n(r.rate) if r.rate is not None else 'MISSING', r.rate_date or '', r.rate_source, n(r.cost), n(l.direct_cost),
                            n(l.amount - l.direct_cost), n(l.unit_rate), n(l.amount)]])
        return resp

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        s = Decision(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        return Response(self.detail_out(svc.transition(request.user, self.authz, self.est(pk), d['action'], d['expectedVersion'], d['note'])))
