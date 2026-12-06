"""PR-17 vendor-wise report API: live scoped report and identical-filter CSV export."""
import csv
import io

from django.http import Http404, StreamingHttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.models import LegalEntity, Project
from core.services import DomainError, audit, business_date
from iam.authz import Authz
from vendors.models import Vendor
from . import vendor_report as svc
from .stock_statement_api import csv_text


class FilterIn(serializers.Serializer):
    entity = serializers.UUIDField()
    vendor = serializers.UUIDField(required=False, allow_null=True)
    project = serializers.UUIDField(required=False, allow_null=True)
    dateFrom = serializers.DateField(required=False, allow_null=True)
    dateTo = serializers.DateField(required=False, allow_null=True)
    status = serializers.ChoiceField(choices=['all', 'open', 'closed'], required=False, default='all')
    metric = serializers.ChoiceField(choices=list(svc.METRICS), required=False, allow_blank=True)


def _load(request, action='view'):
    s = FilterIn(data=request.query_params);s.is_valid(raise_exception=True);d = s.validated_data
    entity = LegalEntity.objects.filter(pk=d['entity'], org=request.user.org).first()
    if not entity:raise Http404
    project = None
    if d.get('project'):
        project = Project.objects.filter(pk=d['project'], entity=entity).first()
        if not project:raise Http404
    authz = Authz(request.user)
    if not authz.check('vendor_report', action, entity_id=entity.pk, project_id=project.pk if project else None).allowed:raise Http404
    vendor = None
    if d.get('vendor'):
        vendor = Vendor.objects.filter(pk=d['vendor'], org=request.user.org).first()
        if not vendor:raise Http404
    start, end = d.get('dateFrom'), d.get('dateTo')
    if start and end and start > end:
        raise DomainError('Start date must be on or before the end date', field_errors={'dateFrom': ['After end date']})
    if end and end > business_date():end = business_date()
    f = {'entity': str(entity.pk), 'vendor': str(vendor.pk) if vendor else None, 'project': str(project.pk) if project else None,
         'dateFrom': start.isoformat() if start else None, 'dateTo': end.isoformat() if end else None, 'status': d.get('status') or 'all',
         'metric': d.get('metric') or None}
    # Build entity-wide once: the vendor list is the scoped activity of every vendor; the detail narrows in memory.
    data = svc.build(authz, entity, project=project, start=start, end=end, po_status=f['status'])
    return authz, entity, project, vendor, f, data


def _narrow(data, vendor, metric):
    rows = {k: [r for r in v if (not vendor or r['vendorId'] == str(vendor.pk)) and (not metric or metric in r['metrics'])]
            for k, v in data['rows'].items()}
    if metric and svc.METRICS[metric][2] == 'quality':
        # Rejected QC drill: keep the receipts of those lots visible alongside.
        rows['receipts'] = [r for r in data['rows']['receipts'] if not vendor or r['vendorId'] == str(vendor.pk)]
    return rows


@api_view(['GET'])
def report(request):
    authz, entity, project, vendor, f, data = _load(request)
    vendor_rows = _narrow(data, vendor, None)
    rows = _narrow(data, vendor, f['metric'])
    flat = [r for v in vendor_rows.values() for r in v]
    return Response({
        'filters': f, 'generatedAt': timezone.now(), 'baseCurrency': svc.BASE_CURRENCY,
        'entity': {'id': str(entity.pk), 'name': entity.name},
        'vendor': next(({k: v for k, v in s.items()} for s in data['vendors'] if vendor and s['vendorId'] == str(vendor.pk)), None)
                  or ({'vendorId': str(vendor.pk), 'vendor': vendor.legal_name, 'gstin': vendor.gstin, 'code': vendor.document_no, 'records': 0} if vendor else None),
        'totals': svc.totals(flat),
        'metrics': [{'key': k, 'label': lbl, 'unit': unit, 'section': sec} for k, (lbl, unit, sec) in svc.METRICS.items()],
        'sections': [{**s, 'count': len(rows[s['key']])} for s in data['sections']],
        'rows': rows,
        'qualityByItem': [q for q in data['qualityByItem'] if not vendor or q['vendorId'] == str(vendor.pk)],
        'vendors': data['vendors'],
        'permissions': {'export': authz.check('vendor_report', 'export', entity_id=entity.pk, project_id=project.pk if project else None).allowed},
    })


CSV_FIELDS = [('sectionLabel', 'Section'), ('vendor', 'Vendor'), ('documentNo', 'Document'), ('status', 'Status'), ('project', 'Project'),
              ('date', 'Date'), ('description', 'Description'), ('currency', 'PO / quote currency'), ('fxRate', 'Stored FX rate (INR)'),
              ('sourceValue', 'Value in source currency')] + [(k, f'{lbl} (INR)' if unit == 'money' else lbl) for k, (lbl, unit, _) in svc.METRICS.items()]
NUMERIC = {'fxRate', 'sourceValue', *svc.METRICS}


@api_view(['GET'])
def export(request):
    authz, entity, project, vendor, f, data = _load(request, 'export')
    rows = _narrow(data, vendor, f['metric'])
    labels = {k: lbl for k, lbl, _ in svc.SECTIONS}
    audit('vendor_report.export', entity, actor=request.user, data=f)

    def content():
        buf = io.StringIO();w = csv.writer(buf)
        for k, v in [('Report', 'Vendor-wise procurement report'), ('Entity', entity.name), ('Vendor', vendor.legal_name if vendor else 'All vendors in scope'),
                     ('Project', project.code if project else 'All projects in scope'), ('Period', f"{f['dateFrom'] or 'start'} to {f['dateTo'] or 'today'}"),
                     ('PO status', f['status']), ('Base currency', svc.BASE_CURRENCY), ('Generated', timezone.now().isoformat())]:
            w.writerow([csv_text(k), csv_text(v)])
        w.writerow([lbl for _, lbl in CSV_FIELDS])
        yield '﻿' + buf.getvalue();buf.seek(0);buf.truncate(0)
        for key, section in rows.items():
            for r in section:
                cur = r.get('currency') or {}
                flat = {**r, 'sectionLabel': labels[key], 'currency': cur.get('code', ''), 'fxRate': cur.get('fxRate'), 'sourceValue': cur.get('sourceValue'),
                        **{k: (r['values'].get(k) if svc.METRICS[k][1] == 'money' else 1) if k in r['metrics'] else None for k in svc.METRICS}}
                w.writerow([flat.get(k) if k in NUMERIC else csv_text(flat.get(k)) for k, _ in CSV_FIELDS])
                yield buf.getvalue();buf.seek(0);buf.truncate(0)
    name = f"vendor-report-{(vendor.document_no or 'vendor') if vendor else 'all'}-{business_date().isoformat()}".replace('/', '-')
    response = StreamingHttpResponse(content(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{name}.csv"';response['Cache-Control'] = 'private, no-store'
    return response
