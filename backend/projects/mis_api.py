"""PL-12 Projects MIS API (portfolio roll-up + CSV)."""
import csv
from datetime import date

from django.http import HttpResponse
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.services import DomainError
from iam.authz import Authz

from . import mis
from .budgets import _plain


def _args(request):
    p = request.query_params
    try:
        as_of = date.fromisoformat(p['asOf']) if p.get('asOf') else None
    except ValueError:
        raise DomainError('Invalid date', field_errors={'asOf': ['Invalid']})
    return p.get('entity') or None, p.get('includeClosed') in ('1', 'true'), as_of


@api_view(['GET'])
def portfolio(request):
    entity, closed, as_of = _args(request)
    return Response(_plain(mis.portfolio(Authz(request.user), request.user, entity, closed, as_of)))


@api_view(['GET'])
def export(request):
    entity, closed, as_of = _args(request)
    data = mis.portfolio(Authz(request.user), request.user, entity, closed, as_of)
    resp = HttpResponse(content_type='text/csv')
    resp['Content-Disposition'] = f'attachment; filename="projects-mis-{data["asOf"]}.csv"'
    w = csv.writer(resp)
    w.writerow(['Project', 'Name', 'Status', 'Entity', 'Client', 'Contract value (INR)', 'Contract completion', 'Baseline finish', 'Current finish', 'Slip (days)',
                '% complete', 'Late milestones', 'Budget (INR)', 'Actual (INR)', 'Committed (INR)', 'EAC (INR)', 'Exposure (INR)', 'Last DPR', 'Pending approvals', 'Flags'])
    for r in data['rows']:
        w.writerow([r['code'], r['name'], r['status'], r['entity'], r['client'], r['contractValue'] or '', r['contractCompletion'] or '', r['baselineFinish'] or '',
                    r['currentFinish'] or '', '' if r['slipDays'] is None else r['slipDays'], '' if r['percentComplete'] is None else r['percentComplete'],
                    r['lateMilestones'], r['budget'], r['actual'], r['committed'], r['eac'], r['exposure'], r['lastDpr'] or '', r['pendingApprovals'], '; '.join(r['flags'])])
    return resp
