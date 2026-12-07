"""PR-20 API: material estimate baseline revisions (workflow-approved, frozen) and consumption & costing report."""
import csv
import io
from decimal import Decimal

from django.http import Http404, StreamingHttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.models import Project
from core.services import DomainError, audit, business_date
from iam.authz import Authz
from masters.models import Item
from projects.models import WbsNode
from workflow import engine
from . import consumption as svc
from .models import MaterialEstimate
from .stock_statement_api import csv_text


class LineIn(serializers.Serializer):
    wbsId = serializers.PrimaryKeyRelatedField(queryset=WbsNode.objects.all(), source='wbs')
    itemId = serializers.PrimaryKeyRelatedField(queryset=Item.objects.all(), source='item')
    qty = serializers.DecimalField(max_digits=18, decimal_places=3, min_value=Decimal('0.001'))
    rate = serializers.DecimalField(max_digits=18, decimal_places=4, min_value=Decimal('0'))
    norm = serializers.CharField(required=False, allow_blank=True, max_length=300)


class EstimateIn(serializers.Serializer):
    basis = serializers.CharField(required=False, allow_blank=True, max_length=1000, default='')
    lines = LineIn(many=True, required=False)
    expectedVersion = serializers.IntegerField(required=False, min_value=1)


class TransitionIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'cancel'])
    expectedVersion = serializers.IntegerField(min_value=1)
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000)


class ReportIn(serializers.Serializer):
    estimate = serializers.UUIDField(required=False, allow_null=True)
    wbs = serializers.UUIDField(required=False, allow_null=True)
    item = serializers.UUIDField(required=False, allow_null=True)
    dateFrom = serializers.DateField(required=False, allow_null=True)
    dateTo = serializers.DateField(required=False, allow_null=True)


def _project(request, pk, resource, action='view'):
    authz = Authz(request.user)
    p = Project.objects.filter(pk=pk, org=request.user.org).select_related('entity').first()
    if not p or not authz.check(resource, action, entity_id=p.entity_id, project_id=p.pk).allowed:raise Http404
    return authz, p


def _estimate(request, pk):
    authz = Authz(request.user)
    est = MaterialEstimate.objects.filter(pk=pk, org=request.user.org).select_related('project', 'entity').first()
    if not est or not authz.can('material_estimate', 'view', est).allowed:raise Http404
    return authz, est


def est_out(est, authz):
    can = lambda a: authz.can('material_estimate', a, est).allowed
    actions = []
    if est.status in svc.EDITABLE and can('edit_draft'):actions += ['submit', 'cancel']
    if est.status == 'in_review' and can('approve'):actions += ['approve', 'return', 'reject']
    lines = list(est.lines.select_related('wbs', 'item__base_uom').order_by('wbs__code', 'item__name'))
    return {'id': str(est.pk), 'documentNo': est.document_no, 'revision': est.revision, 'status': est.status, 'version': est.version,
            'projectId': str(est.project_id), 'project': est.project.code, 'entityId': str(est.entity_id), 'basis': est.basis, 'total': f'{est.total:f}',
            'approvedAt': est.approved_at, 'createdAt': est.created_at, 'createdBy': est.created_by.get_full_name() or est.created_by.username,
            'editable': est.status in svc.EDITABLE and can('edit_draft'), 'actions': actions,
            'lines': [{'id': str(l.pk), 'wbsId': str(l.wbs_id), 'wbsCode': l.wbs.code, 'wbs': l.wbs.name, 'itemId': str(l.item_id), 'itemCode': l.item.code,
                       'item': l.item.name, 'uom': l.item.base_uom.code, 'qty': f'{l.qty.normalize():f}', 'rate': f'{l.rate:f}', 'amount': f'{l.amount:f}',
                       'norm': l.norm} for l in lines],
            'history': engine.history(est) if hasattr(engine, 'history') else []}


class _Create:
    @idempotent
    def post(self, request, pk):
        authz, p = _project(request, pk, 'material_estimate')
        s = EstimateIn(data=request.data);s.is_valid(raise_exception=True);d = s.validated_data
        est = svc.create(request.user, p, basis=d.get('basis', ''), lines=d.get('lines'), authz=authz)
        return Response(est_out(est, authz), status=201)


@api_view(['GET', 'POST'])
def estimates(request, pk):
    if request.method == 'POST':
        return _Create().post(request, pk)
    authz, p = _project(request, pk, 'material_estimate')
    rows = MaterialEstimate.objects.filter(project=p).order_by('-revision', '-created_at')
    probe = MaterialEstimate(org_id=p.org_id, entity_id=p.entity_id, project=p)
    return Response({'items': [{'id': str(e.pk), 'documentNo': e.document_no, 'revision': e.revision, 'status': e.status, 'total': f'{e.total:f}',
                                'approvedAt': e.approved_at, 'createdAt': e.created_at, 'basis': e.basis, 'lines': e.lines.count()} for e in rows],
                     'wbs': [{'id': str(w.pk), 'code': w.code, 'name': w.name, 'parentId': str(w.parent_id) if w.parent_id else None}
                             for w in WbsNode.objects.filter(project=p, is_active=True).order_by('code')],
                     'permissions': {'create': authz.can('material_estimate', 'create_draft', probe).allowed}})


@api_view(['GET', 'PATCH'])
def estimate(request, pk):
    authz, est = _estimate(request, pk)
    if request.method == 'PATCH':
        s = EstimateIn(data=request.data);s.is_valid(raise_exception=True);d = s.validated_data
        est = svc.update(request.user, est, d.get('expectedVersion'), basis=d.get('basis', est.basis), lines=d.get('lines'), authz=authz)
    return Response(est_out(est, authz))


@api_view(['POST'])
def estimate_transition(request, pk):
    authz, est = _estimate(request, pk)
    s = TransitionIn(data=request.data);s.is_valid(raise_exception=True);d = s.validated_data
    est = svc.transition(request.user, est, d['action'], d['expectedVersion'], d.get('note', ''), authz=authz)
    return Response(est_out(est, authz))


def _report_args(request, p):
    s = ReportIn(data=request.query_params);s.is_valid(raise_exception=True);d = s.validated_data
    est = None
    if d.get('estimate'):
        est = MaterialEstimate.objects.filter(pk=d['estimate'], project=p, status__in=['approved', 'superseded']).first()
        if not est:raise Http404
    wbs = WbsNode.objects.filter(pk=d['wbs'], project=p).first() if d.get('wbs') else None
    item = Item.objects.filter(pk=d['item'], org=p.org).first() if d.get('item') else None
    if (d.get('wbs') and not wbs) or (d.get('item') and not item):raise Http404
    today = business_date()
    start, end = d.get('dateFrom'), min(d.get('dateTo') or today, today)
    if start and start > end:
        raise DomainError('Start date must be on or before the end date', field_errors={'dateFrom': ['After end date']})
    f = {'estimate': str(est.pk) if est else None, 'wbs': str(wbs.pk) if wbs else None, 'item': str(item.pk) if item else None,
         'dateFrom': start.isoformat() if start else None, 'dateTo': end.isoformat()}
    return dict(estimate=est, wbs=wbs, item=item, start=start, end=end), f


@api_view(['GET'])
def report(request, pk):
    authz, p = _project(request, pk, 'consumption_report')
    kw, f = _report_args(request, p)
    data = svc.report(authz, p, with_events=bool(kw['item'] or kw['wbs']), **kw)
    revisions = [{'id': str(e.pk), 'label': f'Rev {e.revision} · {e.document_no}' + (' (in force)' if e.status == 'approved' else ''), 'status': e.status}
                 for e in MaterialEstimate.objects.filter(project=p, status__in=['approved', 'superseded']).order_by('-revision')]
    return Response({'project': {'id': str(p.pk), 'code': p.code, 'name': p.name}, 'filters': f, 'generatedAt': timezone.now(), **data,
                     'revisions': revisions,
                     'permissions': {'export': authz.check('consumption_report', 'export', entity_id=p.entity_id, project_id=p.pk).allowed}})


FIELDS = [('wbsCode', 'WBS'), ('wbs', 'WBS name'), ('itemCode', 'Code'), ('item', 'Material'), ('uom', 'Base UOM'), ('estQty', 'Estimate qty'),
          ('estRate', 'Estimate rate'), ('estAmount', 'Estimate amount'), ('issuedQty', 'Issued qty'), ('returnedQty', 'Returned qty'), ('netQty', 'Net consumed qty'), ('balanceQty', 'Balance to consume'),
          ('actualRate', 'Actual avg rate'), ('actualCost', 'Actual cost'), ('consumptionVariance', 'Consumption variance'), ('priceVariance', 'Price variance'),
          ('totalVariance', 'Total variance'), ('usagePct', 'Usage % of estimate'), ('status', 'Status'), ('norm', 'Norm')]
TEXT = {'wbsCode', 'wbs', 'itemCode', 'item', 'uom', 'status', 'norm'}


@api_view(['GET'])
def export(request, pk):
    authz, p = _project(request, pk, 'consumption_report', 'export')
    kw, f = _report_args(request, p)
    data = svc.report(authz, p, **kw)
    audit('consumption_report.export', p, actor=request.user, data=f)
    est = data['estimate']

    def content():
        buf = io.StringIO();w = csv.writer(buf)
        for k, v in [('Report', 'Material consumption & costing'), ('Project', f'{p.code} · {p.name}'),
                     ('Estimate baseline', f"{est['documentNo']} rev {est['revision']}" if est else 'No approved estimate'),
                     ('Period', f"{f['dateFrom'] or 'start'} to {f['dateTo']}"),
                     ('Basis', 'Net issues less returns at posted valuation; transfers and in-transit stock are not consumption'),
                     ('Generated', timezone.now().isoformat())]:
            w.writerow([csv_text(k), csv_text(v)])
        w.writerow([lbl for _, lbl in FIELDS])
        yield '﻿' + buf.getvalue();buf.seek(0);buf.truncate(0)
        for r in data['rows']:
            w.writerow([csv_text(r.get(k)) if k in TEXT else r.get(k) for k, _ in FIELDS])
            yield buf.getvalue();buf.seek(0);buf.truncate(0)
    response = StreamingHttpResponse(content(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="consumption-{p.code}-{f["dateTo"]}.csv"';response['Cache-Control'] = 'private, no-store'
    return response
