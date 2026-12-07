"""PR-19 material rate history: quoted / ordered / invoiced rates per base UOM from the immutable rate ledger."""
import csv
import io
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q
from django.http import Http404, StreamingHttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.models import LegalEntity, Project
from core.services import DomainError, audit, business_date
from iam.authz import Authz
from masters.models import Item
from vendors.models import Vendor
from workflow.engine import record_link
from .models import MaterialBillLine, MaterialRate
from .stock_statement_api import csv_text

KIND_RESOURCE = {'quoted': 'rfq', 'ordered': 'purchase_order', 'invoiced': 'material_bill'}
KIND_LABEL = dict(MaterialRate.KINDS)
LINKS = {'rfq': '/procurement/rfqs/{}', 'purchase_order': '/procurement/purchase-orders/{}', 'material_bill': '/procurement/billing/{}'}


class FilterIn(serializers.Serializer):
    entity = serializers.UUIDField()
    item = serializers.UUIDField(required=False, allow_null=True)
    vendor = serializers.UUIDField(required=False, allow_null=True)
    project = serializers.UUIDField(required=False, allow_null=True)
    kind = serializers.ChoiceField(choices=['', *KIND_RESOURCE], required=False, allow_blank=True)
    dateFrom = serializers.DateField(required=False, allow_null=True)
    dateTo = serializers.DateField(required=False, allow_null=True)


def scoped(authz, qs):
    """Each kind is visible only to readers of its source document (opened RFQ, PO, posted bill)."""
    q = Q(pk__in=[])
    for kind, resource in KIND_RESOURCE.items():
        q |= Q(kind=kind) & authz.scope_q(resource, 'view', project_field='project_id', site_field=None, owner_field='source_id')
    return qs.filter(q)


def visible_kinds(authz, entity_id):
    return [k for k, res in KIND_RESOURCE.items() if any(str(g.entity_id) == str(entity_id) and (g.role, res, 'view') in authz.grants for g in authz.grantables)]


def _load(request, action='view'):
    s = FilterIn(data=request.query_params);s.is_valid(raise_exception=True);d = s.validated_data
    org = request.user.org
    entity = LegalEntity.objects.filter(pk=d['entity'], org=org).first()
    if not entity:raise Http404
    project = Project.objects.filter(pk=d['project'], entity=entity).first() if d.get('project') else None
    if d.get('project') and not project:raise Http404
    authz = Authz(request.user)
    if not authz.check('rate_history', action, entity_id=entity.pk, project_id=project.pk if project else None).allowed:raise Http404
    item = Item.objects.filter(pk=d['item'], org=org).select_related('base_uom').first() if d.get('item') else None
    vendor = Vendor.objects.filter(pk=d['vendor'], org=org).first() if d.get('vendor') else None
    if (d.get('item') and not item) or (d.get('vendor') and not vendor):raise Http404
    start, end = d.get('dateFrom'), d.get('dateTo')
    if start and end and start > end:
        raise DomainError('Start date must be on or before the end date', field_errors={'dateFrom': ['After end date']})
    qs = scoped(authz, MaterialRate.objects.filter(entity=entity))
    if project:qs = qs.filter(project=project)
    if vendor:qs = qs.filter(vendor=vendor)
    if d.get('kind'):qs = qs.filter(kind=d['kind'])
    if start:qs = qs.filter(effective_date__gte=start)
    if end:qs = qs.filter(effective_date__lte=end)
    f = {'entity': str(entity.pk), 'item': str(item.pk) if item else None, 'vendor': str(vendor.pk) if vendor else None,
         'project': str(project.pk) if project else None, 'kind': d.get('kind') or None,
         'dateFrom': start.isoformat() if start else None, 'dateTo': end.isoformat() if end else None}
    return authz, entity, project, item, vendor, f, qs.select_related('item__base_uom', 'vendor', 'project', 'source_uom', 'base_uom')


def _d(v, places='0.01'):
    return None if v is None else f'{Decimal(v).quantize(Decimal(places)):f}'


def row(r, ordered=None):
    out = {'id': str(r.pk), 'kind': r.kind, 'kindLabel': KIND_LABEL[r.kind], 'itemId': str(r.item_id), 'itemCode': r.item.code, 'item': r.item.name,
           'vendorId': str(r.vendor_id), 'vendor': r.vendor.legal_name, 'project': r.project.code if r.project_id else None,
           'documentNo': r.document_no, 'revision': r.revision, 'link': LINKS[r.resource].format(r.source_id), 'date': r.effective_date.isoformat(),
           'currency': r.currency, 'fxRate': f'{r.fx_rate:f}', 'fxAt': r.fx_at, 'sourceRate': _d(r.source_rate, '0.0001'), 'sourceUom': r.source_uom.code,
           'baseUom': r.base_uom.code, 'baseFactor': _d(r.base_factor, '0.000001'), 'rateBase': _d(r.rate_base_inr), 'qtyBase': _d(r.qty_base, '0.001'),
           'taxPct': _d(r.tax_pct), 'freight': _d(r.freight_inr), 'basis': r.basis, 'recordedAt': r.recorded_at}
    if ordered is not None:
        out['orderedRate'] = _d(ordered.rate_base_inr)
        out['orderedDocumentNo'] = f'{ordered.document_no} rev {ordered.revision}'
        out['varianceVsOrderPct'] = _d((r.rate_base_inr - ordered.rate_base_inr) * 100 / ordered.rate_base_inr) if r.rate_base_inr and ordered.rate_base_inr else None
    return out


def ordered_for_invoices(rows):
    """Matched invoice → the PO line it was allocated against (via GRN schedule) → that PO line's released rate on the invoice date."""
    inv = [r for r in rows if r.kind == 'invoiced']
    if not inv:return {}
    po_line = dict(MaterialBillLine.objects.filter(pk__in=[r.source_line_id for r in inv]).values_list('pk', 'receipt_line__schedule__line_id'))
    ordered = defaultdict(list)
    for o in MaterialRate.objects.filter(kind='ordered', source_line_id__in=[x for x in po_line.values() if x]).order_by('revision'):
        ordered[o.source_line_id].append(o)
    out = {}
    for r in inv:
        revs = [o for o in ordered.get(po_line.get(r.source_line_id), []) if o.effective_date <= r.effective_date] or ordered.get(po_line.get(r.source_line_id), [])
        if revs:out[r.pk] = revs[-1]
    return out


def stats(rows):
    """Per kind: latest, min, max and quantity-weighted average of the base-UOM rate (rows without a base rate are skipped)."""
    out = {}
    for kind in KIND_RESOURCE:
        rs = [r for r in rows if r.kind == kind and r.rate_base_inr is not None]
        if not rs:out[kind] = None;continue
        latest = max(rs, key=lambda r: (r.effective_date, r.recorded_at))
        weight = sum((r.qty_base or Decimal('0')) for r in rs)
        avg = sum((r.rate_base_inr * (r.qty_base or Decimal('0')) for r in rs), Decimal('0')) / weight if weight else sum(r.rate_base_inr for r in rs) / len(rs)
        out[kind] = {'latest': _d(latest.rate_base_inr), 'latestDate': latest.effective_date.isoformat(), 'latestVendor': latest.vendor.legal_name,
                     'min': _d(min(r.rate_base_inr for r in rs)), 'max': _d(max(r.rate_base_inr for r in rs)), 'avg': _d(avg), 'count': len(rs)}
    return out


@api_view(['GET'])
def report(request):
    authz, entity, project, item, vendor, f, qs = _load(request)
    rows = list(qs)
    items = defaultdict(list)
    for r in rows:items[r.item_id].append(r)
    summary = []
    for iid, rs in items.items():
        it = rs[0].item
        s = stats(rs)
        o, i = s.get('ordered'), s.get('invoiced')
        summary.append({'itemId': str(iid), 'itemCode': it.code, 'item': it.name, 'baseUom': it.base_uom.code, 'stats': s, 'entries': len(rs),
                        'vendors': len({r.vendor_id for r in rs}),
                        'invoiceVsOrderPct': _d((Decimal(i['latest']) - Decimal(o['latest'])) * 100 / Decimal(o['latest'])) if o and i and Decimal(o['latest']) else None})
    summary.sort(key=lambda x: x['item'])
    data = {'filters': f, 'generatedAt': timezone.now(), 'entity': {'id': str(entity.pk), 'name': entity.name}, 'visibleKinds': visible_kinds(authz, entity.pk),
            'items': summary, 'options': {'items': [{'value': s['itemId'], 'label': f"{s['itemCode']} — {s['item']}"} for s in summary],
                                          'vendors': sorted([{'value': str(v.pk), 'label': v.legal_name} for v in {r.vendor for r in rows}], key=lambda x: x['label'])},
            'permissions': {'export': authz.check('rate_history', 'export', entity_id=entity.pk, project_id=project.pk if project else None).allowed}}
    if item:
        mine = [r for r in rows if r.item_id == item.pk]
        ordered = ordered_for_invoices(mine)
        by_vendor = defaultdict(list)
        for r in mine:by_vendor[r.vendor_id].append(r)
        data['item'] = {'id': str(item.pk), 'code': item.code, 'name': item.name, 'baseUom': item.base_uom.code}
        data['stats'] = stats(mine)
        data['entries'] = [row(r, ordered.get(r.pk)) for r in mine]
        data['vendorComparison'] = sorted([{'vendorId': str(vid), 'vendor': rs[0].vendor.legal_name, 'stats': stats(rs)} for vid, rs in by_vendor.items()],
                                          key=lambda x: Decimal((x['stats'].get('ordered') or x['stats'].get('quoted') or {'latest': '0'})['latest']))
    return Response(data)


FIELDS = [('kindLabel', 'Rate type'), ('itemCode', 'Code'), ('item', 'Material'), ('vendor', 'Vendor'), ('project', 'Project'), ('documentNo', 'Source document'),
          ('revision', 'Revision'), ('date', 'Effective date'), ('currency', 'Currency'), ('fxRate', 'FX rate (INR)'), ('fxAt', 'FX fixed at'),
          ('sourceRate', 'Source rate'), ('sourceUom', 'Source UOM'), ('baseFactor', 'Base factor'), ('baseUom', 'Base UOM'), ('rateBase', 'Rate per base UOM (INR)'),
          ('qtyBase', 'Qty (base)'), ('taxPct', 'GST %'), ('freight', 'Freight (INR)'), ('orderedRate', 'PO rate per base (INR)'), ('varianceVsOrderPct', 'Invoice vs PO %'),
          ('basis', 'Commercial basis')]
NUM = {'revision', 'fxRate', 'sourceRate', 'baseFactor', 'rateBase', 'qtyBase', 'taxPct', 'freight', 'orderedRate', 'varianceVsOrderPct'}


@api_view(['GET'])
def export(request):
    authz, entity, project, item, vendor, f, qs = _load(request, 'export')
    rows = [r for r in qs if not item or r.item_id == item.pk]
    ordered = ordered_for_invoices(rows)
    audit('rate_history.export', entity, actor=request.user, data=f)

    def content():
        buf = io.StringIO();w = csv.writer(buf)
        for k, v in [('Report', 'Material rate history'), ('Entity', entity.name), ('Material', item.name if item else 'All materials'),
                     ('Basis', 'Rates before tax, INR per item base UOM; quoted rates appear only after bid opening; FX and conversion frozen when recorded'),
                     ('Generated', timezone.now().isoformat())]:
            w.writerow([csv_text(k), csv_text(v)])
        w.writerow([lbl for _, lbl in FIELDS])
        yield '﻿' + buf.getvalue();buf.seek(0);buf.truncate(0)
        for r in rows:
            d = row(r, ordered.get(r.pk))
            w.writerow([d.get(k) if k in NUM else csv_text(d.get(k)) for k, _ in FIELDS])
            yield buf.getvalue();buf.seek(0);buf.truncate(0)
    response = StreamingHttpResponse(content(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="rate-history-{business_date().isoformat()}.csv"';response['Cache-Control'] = 'private, no-store'
    return response
