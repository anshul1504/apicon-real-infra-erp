"""Global record search for the ⌘K palette: document numbers, names, codes and summaries across every register
the user can view. Each register is filtered by `Authz.scope_q(resource, 'view')`, so a search can never reveal a
record (or its existence) outside the user's role / project scope."""
from django.apps import apps
from django.db.models import CharField, Q
from rest_framework.decorators import api_view
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from iam.authz import Authz
from workflow.engine import RECORD_PATHS

# resource -> model; every resource here has a record path and a view grant in the RBAC catalogue.
MODELS = {
    'material_request': 'procurement.materialrequest', 'indent': 'procurement.indent', 'rfq': 'procurement.rfq', 'award': 'procurement.award',
    'purchase_order': 'procurement.purchaseorder', 'goods_receipt': 'procurement.goodsreceipt', 'raw_material_qc': 'procurement.qualityinspection',
    'material_bill': 'procurement.materialbill', 'gate_pass': 'procurement.materialgatepass', 'material_transfer': 'procurement.materialtransfer',
    'purchase_return': 'procurement.purchasereturn', 'stock_adjustment': 'procurement.stockadjustment', 'material_estimate': 'procurement.materialestimate',
    'vendor': 'vendors.vendor', 'vendor_assessment': 'vendors.vendorassessment',
    'tender': 'projects.tender', 'client_agreement': 'projects.clientagreement', 'contract_security': 'projects.contractsecurity', 'client_boq': 'projects.billofquantities',
    'dpr': 'projects.dpr', 'schedule': 'projects.schedule', 'budget': 'projects.budget', 'estimate': 'projects.projectestimate', 'drawing': 'projects.drawingrevision',
    'bbs': 'projects.bbs', 'work_catalogue': 'projects.workitem',
    'work_order': 'contracts.workorder', 'wo_variation': 'contracts.workordervariation', 'measurement': 'contracts.measurement', 'labour_report': 'contracts.labourreport',
    'contractor_bill': 'contracts.contractorbill', 'completion_certificate': 'contracts.completioncertificate',
    'qc_inspection': 'quality.inspection', 'quality_snag': 'snags.snag',
    'sales_order': 'sales.salesorder', 'client_measurement': 'sales.clientmeasurement', 'ra_bill': 'sales.rabill', 'client_certificate': 'sales.clientcertificate', 'client_receipt': 'sales.clientreceipt',
    'journal': 'accounting.voucher', 'vendor_payment': 'accounting.vendorpayment', 'bank_reconciliation': 'accounting.bankreconciliation',
    'employee': 'hr.employee', 'leave_request': 'hr.leaverequest', 'expense_claim': 'hr.expenseclaim', 'candidate': 'hr.candidate', 'vacancy': 'hr.vacancy',
    'labour_worker': 'labour.labourworker', 'labour_attendance': 'labour.attendancesheet', 'labour_wage': 'labour.wagerun',
    'asset': 'assets.asset', 'asset_maintenance': 'assets.maintenancejob', 'machine': 'plant.machine', 'machine_repair': 'plant.repairjob', 'machine_log': 'plant.machinelog',
    'it_ticket': 'helpdesk.ticket',
}
TEXT = ('document_no', 'name', 'code', 'summary', 'title', 'invoice_no', 'cert_no', 'instrument_no', 'tag', 'registration_no', 'first_name', 'last_name', 'legal_name', 'purpose', 'reference')
TITLE = ('name', 'legal_name', 'summary', 'title', 'purpose', 'invoice_no', 'cert_no', 'instrument_no', 'code', 'tag')
REL_TITLE = ('vendor', 'project')  # descriptive fallback: "Vendor · Project"


@api_view(['GET'])
def search(request):
    q = (request.query_params.get('q') or '').strip()
    if len(q) < 2: raise ValidationError({'q': 'Type at least 2 characters.'})
    if len(q) > 80: raise ValidationError({'q': 'Search text is too long.'})
    authz = Authz(request.user)
    viewable = {r for (_role, r, a) in authz.grants if a == 'view'}
    entity = request.query_params.get('entity')
    terms = q.split()
    out = []
    for resource, label in MODELS.items():
        if resource not in viewable and resource != 'it_ticket': continue
        M = apps.get_model(label)
        names = {f.name for f in M._meta.fields}
        cols = [f.name for f in M._meta.fields if f.name in TEXT and isinstance(f, CharField)]
        if not cols: continue
        scope = authz.scope_q(resource, 'view')
        if resource == 'it_ticket': scope |= Q(created_by=request.user)  # requesters always find their own tickets
        qs = M.objects.filter(scope)
        if entity and 'entity' in names: qs = qs.filter(entity_id=entity)
        for t in terms:  # every word must match some text column
            cond = Q()
            for c in cols: cond |= Q(**{f'{c}__icontains': t})
            qs = qs.filter(cond)
        rel = [r for r in REL_TITLE if r in names]
        path = RECORD_PATHS.get(resource, '')
        for o in qs.select_related(*rel).order_by('-updated_at')[:6] if 'updated_at' in names else qs.select_related(*rel)[:6]:
            title = next((str(getattr(o, f)) for f in TITLE if f in names and getattr(o, f, None)), '')
            if resource == 'employee': title = f'{o.first_name} {o.last_name}'.strip()
            extra = ' · '.join(str(getattr(o, r)) for r in rel if getattr(o, r + '_id', None))
            doc = getattr(o, 'document_no', '') or ''
            exact = q.lower() == doc.lower()
            out.append({'resource': resource, 'id': str(o.pk), 'register': M._meta.verbose_name.title(), 'documentNo': doc or title, 'title': title if title != doc else '',
                        'sub': extra, 'status': getattr(o, 'status', ''), 'link': path.format(o.pk) if '{}' in path else path,
                        'updatedAt': getattr(o, 'updated_at', None), '_rank': (0 if exact else 1 if doc.lower().startswith(q.lower()) else 2)})
    out.sort(key=lambda r: (r['_rank'], -(r['updatedAt'].timestamp() if r['updatedAt'] else 0)))
    for r in out: r.pop('_rank')
    return Response({'q': q, 'items': out[:40], 'total': len(out)})
