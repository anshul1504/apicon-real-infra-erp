"""PR-21 procurement MIS API: live project dashboard, identical-basis CSV export and immutable dated snapshots."""
import csv
import io

from django.http import Http404, StreamingHttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.models import Project
from core.services import DomainError, audit, business_date, emit, next_document_no
from iam.authz import Authz
from . import mis as svc
from .models import MisSnapshot
from .stock_statement_api import csv_text


class FilterIn(serializers.Serializer):
    dateFrom = serializers.DateField(required=False, allow_null=True)
    dateTo = serializers.DateField(required=False, allow_null=True)


def _project(request, pk, action='view'):
    p = Project.objects.filter(pk=pk, org=request.user.org).select_related('entity').first()
    authz = Authz(request.user)
    if not p or not authz.check('procurement_mis', action, entity_id=p.entity_id, project_id=p.pk).allowed:raise Http404
    return authz, p


def _period(data, p):
    s = FilterIn(data=data);s.is_valid(raise_exception=True);d = s.validated_data
    today = business_date()
    end = min(d.get('dateTo') or today, today)
    start = d.get('dateFrom') if 'dateFrom' in data else svc.fy_start(end, p.entity.org.financial_year_start_month or 4)
    if start and start > end:
        raise DomainError('Start date must be on or before the end date', field_errors={'dateFrom': ['After end date']})
    return start, end


def _perms(authz, p):
    c = lambda a: authz.check('procurement_mis', a, entity_id=p.entity_id, project_id=p.pk).allowed
    return {'export': c('export'), 'publish': c('generate')}


@api_view(['GET'])
def dashboard(request, pk):
    authz, p = _project(request, pk)
    start, end = _period(request.query_params, p)
    data = svc.build(authz, p, start=start, end=end)
    return Response({'project': {'id': str(p.pk), 'code': p.code, 'name': p.name}, **data, 'refreshedAt': timezone.now(),
                     'permissions': _perms(authz, p)})


def _csv(p, kpis, meta, name):
    def content():
        buf = io.StringIO();w = csv.writer(buf)
        for k, v in [('Report', 'Procurement MIS'), ('Project', f'{p.code} · {p.name}'), *meta]:
            w.writerow([csv_text(k), csv_text(v)])
        w.writerow(['KPI', 'Value', 'Count', 'Unit', 'Basis', 'Definition', 'Source report', 'Drill-down'])
        yield '﻿' + buf.getvalue();buf.seek(0);buf.truncate(0)
        for k in kpis:
            w.writerow([csv_text(k['label']), k['value'] if k['visible'] else 'Not in your scope', k['count'], k['unit'], csv_text(k['basis']),
                        csv_text(k['definition']), csv_text(k['source']), csv_text(k['link'])])
            yield buf.getvalue();buf.seek(0);buf.truncate(0)
    r = StreamingHttpResponse(content(), content_type='text/csv; charset=utf-8')
    r['Content-Disposition'] = f'attachment; filename="{name}.csv"';r['Cache-Control'] = 'private, no-store'
    return r


@api_view(['GET'])
def export(request, pk):
    authz, p = _project(request, pk, 'export')
    start, end = _period(request.query_params, p)
    data = svc.build(authz, p, start=start, end=end)
    audit('procurement_mis.export', p, actor=request.user, data=data['period'])
    return _csv(p, data['kpis'], [('Period', f"{data['period']['from'] or 'start'} to {data['period']['to']}"),
                                  ('Refreshed', timezone.localtime().strftime('%d %b %Y %H:%M IST'))], f'mis-{p.code}-{end.isoformat()}')


def _snap_out(s, full=False):
    d = {'id': str(s.pk), 'documentNo': s.document_no, 'periodFrom': s.period_from.isoformat() if s.period_from else None, 'periodTo': s.period_to.isoformat(),
         'generatedAt': s.generated_at, 'generatedBy': s.created_by.get_full_name() or s.created_by.username, 'note': s.note,
         'fingerprint': s.fingerprint, 'projectId': str(s.project_id), 'project': s.project.code}
    if full:d['kpis'] = s.kpis
    return d


@idempotent
def _publish(_self, request, pk):
    authz, p = _project(request, pk, 'generate')
    start, end = _period(request.data, p)
    data = svc.build(authz, p, start=start, end=end)
    s = MisSnapshot.objects.create(org_id=p.org_id, entity_id=p.entity_id, project=p, created_by=request.user, updated_by=request.user,
                                   document_no=next_document_no(p.entity, MisSnapshot.DOC_TYPE), status='published', period_from=start, period_to=end,
                                   filters=data['period'], kpis=data['kpis'], fingerprint=svc.fingerprint(data['kpis']),
                                   note=str(request.data.get('note', ''))[:300], effective_date=business_date())
    audit('procurement_mis.publish', s, actor=request.user, data={'fingerprint': s.fingerprint, **data['period']})
    emit('procurement_mis.publish', f'mis:{s.pk}', {'id': str(s.pk), 'projectId': str(p.pk)})
    return Response(_snap_out(s, True), status=201)


@api_view(['GET', 'POST'])
def snapshots(request, pk):
    if request.method == 'POST':
        _project(request, pk, 'generate')
        return _publish(None, request, pk)
    _, p = _project(request, pk)
    return Response({'items': [_snap_out(s) for s in MisSnapshot.objects.filter(project=p).select_related('created_by', 'project').order_by('-generated_at')[:100]]})


def _snap(request, sid, action='view'):
    s = MisSnapshot.objects.filter(pk=sid, org=request.user.org).select_related('created_by', 'project').first()
    if not s or not Authz(request.user).check('procurement_mis', action, entity_id=s.entity_id, project_id=s.project_id).allowed:raise Http404
    return s


@api_view(['GET'])
def snapshot(request, sid):
    return Response(_snap_out(_snap(request, sid), True))


@api_view(['GET'])
def snapshot_export(request, sid):
    s = _snap(request, sid, 'export')
    audit('procurement_mis.snapshot_exported', s, actor=request.user)
    return _csv(s.project, s.kpis, [('Snapshot', s.document_no), ('Period', f"{s.period_from or 'start'} to {s.period_to}"),
                                    ('Published', timezone.localtime(s.generated_at).strftime('%d %b %Y %H:%M IST')),
                                    ('Published by', s.created_by.get_full_name() or s.created_by.username), ('Fingerprint', s.fingerprint)],
                s.document_no.replace('/', '-'))
