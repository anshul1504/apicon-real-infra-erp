"""Reports module: audit-trail viewer (NFR-03) and the data-export log.

* Audit trail — read-only, filterable, CSV export; `audit_trail` grant (auditor, company admin, super admin), entity-scoped.
* Exports — every file a user downloads from the API (CSV / Excel / PDF attachment) is logged by `ExportAuditMiddleware`;
  browser print / Save-as-PDF of a printable record is logged by the web app. Users see their own; auditors see all.
"""
import csv
import io
import logging
from datetime import date, datetime, time, timedelta

from django.apps import apps
from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.models import AuditEvent
from core.services import DomainError
from iam.authz import Authz

log = logging.getLogger(__name__)
RESOURCES = {'audit_trail'}
EXPORT_ACTIONS = ('data.export', 'data.print')
FILE_TYPES = ('text/csv', 'application/pdf', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'application/vnd.ms-excel', 'application/zip',
              'application/xml', 'text/xml')


def extend_roles(roles):
    for code in ('AUDITOR', 'ORG_ADMIN'):
        cur = roles[code][4].get('audit_trail')
        roles[code][4]['audit_trail'] = ('entity', sorted(set((cur[1] if cur else []) + ['list', 'view', 'export'])))


def sync():
    from django.db import transaction
    from iam.catalogue import ROLES
    from iam.models import RoleGrant
    with transaction.atomic():
        for code, (_, _, _, _, grants) in ROLES.items():
            for resource, (scope, acts) in grants.items():
                if resource in RESOURCES:
                    for a in acts: RoleGrant.objects.update_or_create(role_id=code, resource=resource, action=a, defaults={'scope': scope})
        for r, a in RoleGrant.objects.filter(resource__in=RESOURCES).values_list('resource', 'action').distinct():
            RoleGrant.objects.update_or_create(role_id='SUPER_ADMIN', resource=r, action=a, defaults={'scope': 'entity'})


class ExportAuditMiddleware:
    """Log successful file downloads from the API. Never blocks or changes the response."""

    def __init__(self, get_response): self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        try:
            path = request.path
            if response.status_code == 200 and path.startswith('/api/v1/') and not path.startswith('/api/v1/files/'):
                ctype = (response.get('Content-Type') or '').split(';')[0].strip().lower()
                disp = response.get('Content-Disposition') or ''
                user = getattr(request, 'user', None)
                if (ctype in FILE_TYPES or 'attachment' in disp) and user is not None and user.is_authenticated:
                    name = disp.split('filename=')[-1].strip('"; ') if 'filename=' in disp else path.rstrip('/').rsplit('/', 1)[-1]
                    size = len(response.content) if not getattr(response, 'streaming', False) else None
                    AuditEvent.objects.create(org_id=user.org_id, actor=user, action='data.export', object_type='export', object_id=path[:64],
                                              data={'path': path[:300], 'query': request.META.get('QUERY_STRING', '')[:500], 'filename': name[:200],
                                                    'format': _fmt(ctype, name), 'bytes': size})
        except Exception:  # noqa: BLE001
            log.exception('export audit failed')
        return response


def _fmt(ctype, name):
    n = (name or '').lower()
    if 'pdf' in ctype or n.endswith('.pdf'): return 'PDF'
    if 'spreadsheet' in ctype or 'excel' in ctype or n.endswith('.xlsx'): return 'Excel'
    if 'xml' in ctype or n.endswith('.xml'): return 'XML'
    if 'zip' in ctype: return 'ZIP'
    return 'CSV'


def _link(object_type, object_id):
    try:
        from workflow.engine import RECORD_PATHS
        m = apps.get_model(object_type)
        res = getattr(m, 'RESOURCE', None)
        if res in RECORD_PATHS and RECORD_PATHS[res] != '/inbox': return RECORD_PATHS[res].format(object_id)
    except (LookupError, ValueError):
        pass
    return None


def _scope(user, act='view'):
    authz = Authz(user)
    ents = [e for e in {g.entity_id for g in authz.grantables} if authz.check('audit_trail', act, entity_id=e).allowed]
    if not ents: return None
    return Q(org_id=user.org_id) & (Q(entity_id__in=ents) | Q(entity_id__isnull=True))


def _date(v, end=False):
    if not v: return None
    try: d = date.fromisoformat(v)
    except ValueError: raise DomainError('Invalid date', field_errors={'from' if not end else 'to': ['Use YYYY-MM-DD']})
    return timezone.make_aware(datetime.combine(d + timedelta(days=1) if end else d, time.min))


def _filtered(qs, p):
    if p.get('from'): qs = qs.filter(at__gte=_date(p['from']))
    if p.get('to'): qs = qs.filter(at__lt=_date(p['to'], end=True))
    if p.get('actor'): qs = qs.filter(actor_id=p['actor'])
    if p.get('action'): qs = qs.filter(action__startswith=p['action'])
    if p.get('objectType'): qs = qs.filter(object_type=p['objectType'])
    if p.get('entity'): qs = qs.filter(entity_id=p['entity'])
    q = (p.get('q') or '').strip()
    if q: qs = qs.filter(Q(object_id__icontains=q) | Q(reason__icontains=q) | Q(action__icontains=q) | Q(actor__email__icontains=q) | Q(actor__first_name__icontains=q)
                         | Q(trace_id=q))
    return qs


def _who(u): return (u.get_full_name() or u.email or u.username) if u else 'System'


def _out(e, detail=True):
    d = {'id': e.pk, 'at': e.at, 'actor': _who(e.actor), 'actorId': str(e.actor_id) if e.actor_id else None, 'role': e.effective_role,
         'onBehalfOf': _who(e.on_behalf_of) if e.on_behalf_of_id else None, 'action': e.action, 'objectType': e.object_type, 'objectId': e.object_id,
         'version': e.object_version, 'reason': e.reason, 'traceId': e.trace_id, 'link': _link(e.object_type, e.object_id)}
    if detail: d['data'] = e.data
    return d


class AuditViewSet(viewsets.ViewSet):
    def _qs(self, act='view'):
        s = _scope(self.request.user, act)
        if s is None: raise DomainError('You cannot view the audit trail', code='FORBIDDEN', status=403)
        return AuditEvent.objects.filter(s).select_related('actor', 'on_behalf_of')

    def list(self, request):
        p = request.query_params
        qs = _filtered(self._qs(), p).order_by('-at', '-id')
        try: before = int(p.get('cursor') or 0)
        except ValueError: before = 0
        if before: qs = qs.filter(id__lt=before)
        rows = list(qs[:101])
        return Response({'items': [_out(e) for e in rows[:100]], 'nextCursor': str(rows[99].pk) if len(rows) > 100 else None})

    @action(detail=False, methods=['get'])
    def facets(self, request):
        qs = self._qs()
        since = timezone.now() - timedelta(days=365)
        acts = sorted(set(a.split('.')[0] for a in qs.filter(at__gte=since).values_list('action', flat=True).distinct()[:2000]))
        types = sorted(set(qs.filter(at__gte=since).values_list('object_type', flat=True).distinct()[:500]))
        from iam.models import User
        actors = User.objects.filter(pk__in=qs.filter(at__gte=since).values('actor_id').distinct()).order_by('first_name')[:500]
        return Response({'actions': acts, 'objectTypes': [t for t in types if t], 'actors': [{'id': str(u.pk), 'name': _who(u)} for u in actors]})

    @action(detail=False, methods=['get'])
    def export(self, request):
        qs = _filtered(self._qs('export'), request.query_params).order_by('-at', '-id')[:50000]
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(['At (IST)', 'Actor', 'Role', 'On behalf of', 'Action', 'Object type', 'Object id', 'Version', 'Reason', 'Trace id'])
        for e in qs:
            w.writerow([timezone.localtime(e.at).strftime('%Y-%m-%d %H:%M:%S'), _who(e.actor), e.effective_role, _who(e.on_behalf_of) if e.on_behalf_of_id else '',
                        e.action, e.object_type, e.object_id, e.object_version or '', e.reason, e.trace_id])
        r = HttpResponse(buf.getvalue(), content_type='text/csv; charset=utf-8')
        r['Content-Disposition'] = f'attachment; filename="audit-trail-{date.today().isoformat()}.csv"'
        return r


class PrintIn(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    path = serializers.CharField(max_length=300)


class ExportLogViewSet(viewsets.ViewSet):
    def list(self, request):
        p = request.query_params
        qs = AuditEvent.objects.filter(org_id=request.user.org_id, action__in=EXPORT_ACTIONS).select_related('actor')
        everyone = p.get('scope') == 'all'
        if everyone:
            s = _scope(request.user)
            if s is None: raise DomainError('Only auditors and administrators can see everyone\'s exports', code='FORBIDDEN', status=403)
            qs = qs.filter(s)
            if p.get('actor'): qs = qs.filter(actor_id=p['actor'])
        else:
            qs = qs.filter(actor=request.user)
        qs = _filtered(qs.order_by('-at', '-id'), {k: v for k, v in p.items() if k in ('from', 'to')})
        rows = [{'id': e.pk, 'at': e.at, 'actor': _who(e.actor), 'kind': 'Print / PDF' if e.action == 'data.print' else (e.data or {}).get('format', 'CSV'),
                 'name': (e.data or {}).get('filename') or (e.data or {}).get('title') or e.object_id, 'path': (e.data or {}).get('path', ''),
                 'query': (e.data or {}).get('query', ''), 'bytes': (e.data or {}).get('bytes')} for e in qs[:300]]
        return Response({'items': rows, 'canSeeAll': _scope(request.user) is not None})

    @action(detail=False, methods=['post'])
    def printed(self, request):
        s = PrintIn(data=request.data); s.is_valid(raise_exception=True)
        path = s.validated_data['path']
        if not path.startswith('/'): raise DomainError('Invalid path', field_errors={'path': ['Must be an app path']})
        AuditEvent.objects.create(org_id=request.user.org_id, actor=request.user, action='data.print', object_type='print', object_id=path[:64],
                                  data={'title': s.validated_data['title'], 'path': path, 'format': 'PDF'})
        return Response({'logged': True}, status=201)
