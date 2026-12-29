"""PR-15 procurement document register: every scoped attachment revision, linked to its owning record.

Access is always derived from the owning record: a file is listed only when the user can view that record,
and downloads still go through files.api.download (no access by attachment ID alone).
"""
from django.db.models import Q
from rest_framework.decorators import api_view
from rest_framework.response import Response
from core.services import DomainError
from iam.authz import Authz
from procurement.purchase_return_api import page
from workflow.engine import record_link
from .api import DOC_TYPES, _owner_models, _out
from .models import FileObject

LABELS = {
    'procurement.materialrequest': 'Material request', 'procurement.purchaseorder': 'Purchase order', 'procurement.gateentry': 'MIN / gate arrival',
    'procurement.goodsreceipt': 'Goods receipt (GRN)', 'procurement.qualityinspection': 'Raw material QC', 'procurement.thirdpartyinspection': 'Third-party inspection', 'procurement.materialbill': 'Supplier invoice',
    'procurement.purchasereturn': 'Purchase return', 'procurement.purchasereturnpass': 'Return outward pass', 'procurement.purchasereturncredit': 'Vendor credit',
    'procurement.materialtransfer': 'Material transfer', 'procurement.transferreceipt': 'Transfer receipt', 'procurement.transferdiscrepancy': 'Transit investigation',
    'procurement.materialgatepass': 'Gate pass',
}
# Owners whose attachments belong to other registers (vendor compliance is VN-05).
EXCLUDED = {'vendors.vendor', 'hr.workreport'}  # EOD photos stay inside the report (employee + managers)


def _visible(authz, project=None, owner_type=None):
    """{owner_type: scoped owner queryset} the user may view (RBAC scope_q), optionally narrowed to a project."""
    out = {}
    for label, (model, _) in _owner_models().items():
        if label in EXCLUDED or (owner_type and label != owner_type):continue
        qs = model.objects.filter(org=authz.user.org).filter(authz.scope_q(model.RESOURCE, 'view'))
        if project:qs = qs.filter(project_id=project)
        out[label] = qs
    return out


@api_view(['GET'])
def register(request):
    p = request.query_params; authz = Authz(request.user)
    owner_type = p.get('ownerType') or None
    if owner_type and (owner_type not in LABELS):raise DomainError('Unknown owning record type', code='INVALID_FILTER')
    if p.get('docType') and p['docType'] not in DOC_TYPES:raise DomainError('Unknown document type', code='INVALID_FILTER')
    visible = _visible(authz, p.get('project') or None, owner_type)
    scope = Q(pk__in=[])
    for label, owners in visible.items():scope |= Q(owner_type=label, owner_id__in=owners.values('pk'))
    qs = FileObject.objects.filter(org=request.user.org, status='complete', is_removed=False).filter(scope).select_related('uploaded_by')
    if p.get('docType'):qs = qs.filter(doc_type=p['docType'])
    if p.get('history') != '1':qs = qs.filter(is_current=True)
    if p.get('q'):
        text = p['q'][:100]; owners = Q(pk__in=[])
        for label, scoped in visible.items():owners |= Q(owner_type=label, owner_id__in=scoped.filter(document_no__icontains=text).values('pk'))
        qs = qs.filter(Q(filename__icontains=text) | owners)
    summary = {'documents': qs.filter(is_current=True).count(), 'signedCopies': qs.filter(is_current=True, doc_type='signed_copy').count(),
               'superseded': FileObject.objects.filter(org=request.user.org, status='complete', is_removed=False, is_current=False).filter(scope).count(),
               'approvalEvidence': qs.filter(approval_links__isnull=False).distinct().count()}

    cache = {}

    def row(f):
        key = (f.owner_type, f.owner_id)
        if key not in cache:cache[key] = visible[f.owner_type].get(pk=f.owner_id)
        o = cache[key]
        return {**_out(f), 'ownerType': f.owner_type, 'ownerLabel': LABELS.get(f.owner_type, f.owner_type), 'ownerId': str(f.owner_id),
                'ownerNo': o.document_no or 'Draft', 'ownerStatus': o.status, 'projectId': str(o.project_id) if o.project_id else None,
                'link': record_link(o.RESOURCE, o.pk)}
    response = page(qs, request, row)
    response.data['summary'] = summary
    response.data['docTypes'] = [{'value': k, 'label': v} for k, v in DOC_TYPES.items()]
    response.data['ownerTypes'] = [{'value': k, 'label': v} for k, v in LABELS.items()]
    return response
