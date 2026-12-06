"""PR-16 project pending transactions: live scoped report, identical-filter CSV export and immutable dated snapshots."""
from core.services import business_date
import csv
import io
from datetime import date, timedelta

from django.http import Http404, StreamingHttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.models import Project
from core.services import DomainError, audit, emit, next_document_no
from iam.authz import Authz
from . import pending as svc
from .models import PendingSnapshot
from .stock_statement_api import csv_text

CSV_FIELDS = [('stageLabel', 'Stage'), ('documentNo', 'Document'), ('status', 'Status'), ('description', 'Description'), ('action', 'Pending action'),
              ('owner', 'Current owner'), ('qty', 'Open qty'), ('uom', 'UOM'), ('value', 'Value (INR)'), ('basis', 'Ageing basis'),
              ('basisDate', 'Basis date'), ('ageDays', 'Age (days)'), ('bandLabel', 'Ageing band')]


class FilterIn(serializers.Serializer):
    asOf = serializers.DateField(required=False)
    stage = serializers.ChoiceField(choices=[k for k, _ in svc.STAGES], required=False, allow_blank=True)
    band = serializers.ChoiceField(choices=[k for k, _ in svc.BANDS], required=False, allow_blank=True)
    overdue = serializers.BooleanField(required=False, default=False)


def _project(request, pk, action='view'):
    authz = Authz(request.user)
    p = Project.objects.filter(pk=pk, org=request.user.org).first()
    if not p or not authz.check('pending_report', action, entity_id=p.entity_id, project_id=p.pk).allowed:raise Http404
    return authz, p


def _filters(data):
    s = FilterIn(data=data);s.is_valid(raise_exception=True);d = s.validated_data
    today = business_date();as_of = d.get('asOf') or today
    if abs((as_of - today).days) > 366:raise DomainError('Choose a cutoff within one year of today', field_errors={'asOf': ['Out of range']})
    return {'asOf': as_of.isoformat(), 'stage': d.get('stage') or None, 'band': d.get('band') or None, 'overdue': bool(d.get('overdue'))}


def _rows(authz, project, f):
    from datetime import date
    rows = svc.build(authz, project, date.fromisoformat(f['asOf']))
    return rows, svc.apply_filters(rows, stage=f['stage'], band_key=f['band'], overdue=f['overdue'])


def _csv(rows, name, meta):
    def content():
        buf = io.StringIO();w = csv.writer(buf)
        for k, v in meta:w.writerow([csv_text(k), csv_text(v)])
        w.writerow([label for _, label in CSV_FIELDS])
        yield '﻿' + buf.getvalue();buf.seek(0);buf.truncate(0)
        for r in rows:
            r = {**r, 'owner': ', '.join(filter(None, [*r['ownerRoles'], r['ownerUser']]))}
            w.writerow([r.get(k) if k in ('qty', 'value', 'ageDays') and r.get(k) is not None else csv_text(r.get(k)) for k, _ in CSV_FIELDS])
            yield buf.getvalue();buf.seek(0);buf.truncate(0)
    response = StreamingHttpResponse(content(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{name}.csv"';response['Cache-Control'] = 'private, no-store'
    return response


@api_view(['GET'])
def report(request, pk):
    authz, p = _project(request, pk)
    f = _filters(request.query_params);all_rows, rows = _rows(authz, p, f)
    return Response({'project': {'id': str(p.pk), 'code': p.code, 'name': p.name}, 'filters': f, 'generatedAt': timezone.now(),
                     'summary': svc.summarize(all_rows), 'filteredCount': len(rows), 'items': rows,
                     'stages': [{'value': k, 'label': v} for k, v in svc.STAGES], 'bands': [{'value': k, 'label': v} for k, v in svc.BANDS],
                     'permissions': {'snapshot': authz.check('pending_report', 'generate', entity_id=p.entity_id, project_id=p.pk).allowed,
                                     'export': authz.check('pending_report', 'export', entity_id=p.entity_id, project_id=p.pk).allowed}})


@api_view(['GET'])
def export(request, pk):
    authz, p = _project(request, pk, 'export')
    f = _filters(request.query_params);_, rows = _rows(authz, p, f)
    audit('pending_report.exported', actor=request.user, object_type='core.project', object_id=p.pk, org_id=p.org_id, data={**f, 'rows': len(rows)})
    return _csv(rows, f'pending-{p.code}-{f["asOf"]}', [('Project', f'{p.code} — {p.name}'), ('Cutoff', f['asOf']), ('Stage', f['stage'] or 'All'),
                                                       ('Ageing band', f['band'] or 'All'), ('Overdue only', 'Yes' if f['overdue'] else 'No'),
                                                       ('Generated', timezone.localtime().strftime('%d %b %Y %H:%M IST'))])


def _visible_rows(authz, snap):
    """Saved rows are re-scoped to the reader's current permissions (revocation applies to history too)."""
    return [r for r in snap.rows if authz.check(r['resource'], 'view', entity_id=r['entityId'], project_id=r['projectId'], site_id=r['siteId']).allowed]


def _snap_out(s, authz, rows=None):
    d = {'id': str(s.pk), 'documentNo': s.document_no, 'asOf': s.as_of_date.isoformat(), 'generatedAt': s.generated_at.isoformat(),
         'generatedBy': s.created_by.get_full_name() or s.created_by.username, 'filters': s.filters, 'rowCount': s.row_count,
         'fingerprint': s.fingerprint, 'note': s.note, 'projectId': str(s.project_id)}
    if rows is not None:
        d.update(items=rows, visibleCount=len(rows), summary=svc.summarize(rows))
    return d


@api_view(['GET', 'POST'])
def snapshots(request, pk):
    if request.method == 'POST':return _create_snapshot(request, pk)
    authz, p = _project(request, pk)
    qs = PendingSnapshot.objects.filter(project=p).select_related('created_by').order_by('-generated_at')[:100]
    return Response({'items': [_snap_out(s, authz) for s in qs]})


@idempotent
def _create_snapshot_inner(_self, request, pk):
    authz, p = _project(request, pk, 'generate')
    note = str(request.data.get('note', ''))[:300]
    f = _filters(request.data);_, rows = _rows(authz, p, f)
    s = PendingSnapshot.objects.create(org_id=p.org_id, entity_id=p.entity_id, project=p, created_by=request.user, updated_by=request.user,
                                       document_no=next_document_no(p.entity, PendingSnapshot.DOC_TYPE), status='published',
                                       as_of_date=date.fromisoformat(f['asOf']), filters=f, summary=svc.summarize(rows), rows=rows, row_count=len(rows),
                                       fingerprint=svc.fingerprint(rows), note=note, effective_date=business_date())
    audit('pending_report.snapshot', s, actor=request.user, data={'rows': len(rows), 'fingerprint': s.fingerprint})
    emit('pending_report.snapshot', f'pts:{s.pk}', {'id': str(s.pk), 'projectId': str(p.pk)})
    return Response(_snap_out(s, authz), status=201)


def _create_snapshot(request, pk):
    _project(request, pk, 'generate')  # replays also require current authority
    return _create_snapshot_inner(None, request, pk)


def _snap(request, sid, action='view'):
    s = PendingSnapshot.objects.filter(pk=sid, org=request.user.org).select_related('created_by', 'project').first()
    if not s:raise Http404
    authz = Authz(request.user)
    if not authz.check('pending_report', action, entity_id=s.entity_id, project_id=s.project_id).allowed:raise Http404
    return authz, s


@api_view(['GET'])
def snapshot(request, sid):
    authz, s = _snap(request, sid)
    return Response(_snap_out(s, authz, _visible_rows(authz, s)))


@api_view(['GET'])
def snapshot_export(request, sid):
    authz, s = _snap(request, sid, 'export')
    rows = _visible_rows(authz, s)
    audit('pending_report.snapshot_exported', s, actor=request.user, data={'rows': len(rows)})
    return _csv(rows, s.document_no.replace('/', '-'), [('Snapshot', s.document_no), ('Project', s.project.code), ('Cutoff', s.as_of_date.isoformat()),
                                                       ('Generated', timezone.localtime(s.generated_at).strftime('%d %b %Y %H:%M IST')),
                                                       ('Fingerprint', s.fingerprint)])
