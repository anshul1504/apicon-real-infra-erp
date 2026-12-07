"""PR-18 material-wise report API: live scoped report (with movement drill for one material) and identical-filter CSV."""
import csv
import io

from django.http import Http404, StreamingHttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.models import LegalEntity, Project, Site
from core.services import DomainError, audit, business_date
from iam.authz import Authz
from masters.models import Item, ItemCategory
from . import material_report as svc
from .stock_statement_api import csv_text


class FilterIn(serializers.Serializer):
    entity = serializers.UUIDField()
    project = serializers.UUIDField(required=False, allow_null=True)
    sites = serializers.CharField(required=False, allow_blank=True)  # comma-separated site ids
    group = serializers.UUIDField(required=False, allow_null=True)
    item = serializers.UUIDField(required=False, allow_null=True)
    dateFrom = serializers.DateField(required=False, allow_null=True)
    dateTo = serializers.DateField(required=False, allow_null=True)


def _load(request, action='view'):
    s = FilterIn(data=request.query_params);s.is_valid(raise_exception=True);d = s.validated_data
    org = request.user.org
    entity = LegalEntity.objects.filter(pk=d['entity'], org=org).first()
    if not entity:raise Http404
    project = Project.objects.filter(pk=d['project'], entity=entity).first() if d.get('project') else None
    if d.get('project') and not project:raise Http404
    authz = Authz(request.user)
    if not authz.check('material_report', action, entity_id=entity.pk, project_id=project.pk if project else None).allowed:raise Http404
    site_ids = [x for x in (d.get('sites') or '').split(',') if x.strip()]
    sites = list(Site.objects.filter(pk__in=site_ids, project__entity=entity)) if site_ids else []
    if len(sites) != len(set(site_ids)):
        raise DomainError('Unknown site in filter', field_errors={'sites': ['Unknown site']})
    group = ItemCategory.objects.filter(pk=d['group'], org=org).first() if d.get('group') else None
    item = Item.objects.filter(pk=d['item'], org=org).first() if d.get('item') else None
    if (d.get('group') and not group) or (d.get('item') and not item):raise Http404
    today = business_date()
    start, end = d.get('dateFrom'), d.get('dateTo') or today
    if end > today:end = today
    if start and start > end:
        raise DomainError('Start date must be on or before the end date', field_errors={'dateFrom': ['After end date']})
    f = {'entity': str(entity.pk), 'project': str(project.pk) if project else None, 'sites': [str(x.pk) for x in sites],
         'group': str(group.pk) if group else None, 'item': str(item.pk) if item else None,
         'dateFrom': start.isoformat() if start else None, 'dateTo': end.isoformat()}
    kw = dict(project=project, sites=[x.pk for x in sites], category_id=group.pk if group else None, item=item, start=start, end=end)
    return authz, entity, project, item, f, kw


@api_view(['GET'])
def report(request):
    authz, entity, project, item, f, kw = _load(request)
    data = svc.build(authz, entity, with_movements=bool(item), **kw)
    # Option lists come from the same scoped lots so a filter never reveals materials or sites outside scope.
    all_rows = svc.build(authz, entity, project=project, start=kw['start'], end=kw['end'])['rows'] if (kw['category_id'] or item or kw['sites']) else data['rows']
    groups = sorted({(r['groupId'], r['group']) for r in all_rows if r['groupId']}, key=lambda x: x[1])
    items = sorted({(r['itemId'], r['itemCode'], r['item'], r['groupId']) for r in all_rows}, key=lambda x: x[2])
    sites = sorted({(r['siteId'], r['site'], r['siteName'], r['project']) for r in all_rows if r['siteId']}, key=lambda x: (x[3], x[1]))
    return Response({
        'filters': f, 'generatedAt': timezone.now(), 'entity': {'id': str(entity.pk), 'name': entity.name},
        'item': {'id': str(item.pk), 'code': item.code, 'name': item.name, 'baseUom': item.base_uom.code} if item else None,
        **data,
        'options': {'groups': [{'value': g, 'label': n} for g, n in groups],
                    'items': [{'value': i, 'label': f'{c} — {n}', 'groupId': g} for i, c, n, g in items],
                    'sites': [{'value': s, 'label': f'{p} · {c} {n}'} for s, c, n, p in sites]},
        'permissions': {'export': authz.check('material_report', 'export', entity_id=entity.pk, project_id=project.pk if project else None).allowed},
    })


FIELDS = [('group', 'Item group'), ('itemCode', 'Code'), ('item', 'Material'), ('uom', 'Base UOM'), ('project', 'Project'), ('site', 'Site'),
          ('opening', 'Opening')] + [(k, lbl) for k, lbl, _ in svc.COLUMNS] + [
          ('closing', 'Closing'), ('accepted', 'Accepted'), ('quarantine', 'Quarantine'), ('hold', 'Hold'), ('rejected', 'Rejected'),
          ('reserved', 'Reserved'), ('available', 'Available'), ('inTransitOut', 'In transit out'), ('purchaseValue', 'Purchase value (INR)'),
          ('issueValue', 'Issue value (INR)'), ('closingValue', 'Closing value (INR)')]
TEXT = {'group', 'itemCode', 'item', 'uom', 'project', 'site'}


@api_view(['GET'])
def export(request):
    authz, entity, project, item, f, kw = _load(request, 'export')
    data = svc.build(authz, entity, **kw)
    audit('material_report.export', entity, actor=request.user, data=f)

    def content():
        buf = io.StringIO();w = csv.writer(buf)
        for k, v in [('Report', 'Material-wise stock movement report'), ('Entity', entity.name), ('Project', project.code if project else 'All projects in scope'),
                     ('Material', item.name if item else 'All materials'), ('Period', f"{f['dateFrom'] or 'start'} to {f['dateTo']}"),
                     ('Basis', 'Posted movements only, base UOM; purchases use the conversion snapshot frozen on each GRN line; transfers kept separate'),
                     ('Generated', timezone.now().isoformat())]:
            w.writerow([csv_text(k), csv_text(v)])
        w.writerow([lbl for _, lbl in FIELDS])
        yield '﻿' + buf.getvalue();buf.seek(0);buf.truncate(0)
        for r in data['rows']:
            flat = {**r, **r['conditions']}
            w.writerow([csv_text(flat.get(k)) if k in TEXT else flat.get(k) for k, _ in FIELDS])
            yield buf.getvalue();buf.seek(0);buf.truncate(0)
    response = StreamingHttpResponse(content(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="material-report-{f["dateTo"]}.csv"';response['Cache-Control'] = 'private, no-store'
    return response
