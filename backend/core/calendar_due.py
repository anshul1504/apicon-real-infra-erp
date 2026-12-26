"""⭐ CAL-02 Everything due, on the calendar.

Each source is a dated field on a register (BG expiry, licence expiry, calibration, machine fitness, bill due …). A user sees a
source only for records their role may view (the same RBAC scope as the register itself), so a store keeper never sees salary or
BG dates and an employee sees none. Items are date-only, coloured by group, and open the record."""
from datetime import timedelta

from django.db.models import Q

LIMIT = 300
SKIP = ['cancelled', 'rejected', 'superseded', 'closed', 'disposed', 'retired', 'archived', 'returned', 'invoked', 'separated']


def _src(group, label, model, field, resource, title, link, *, status=None, extra=None, via=''):
    return dict(group=group, label=label, model=model, field=field, resource=resource, title=title, link=link, status=status, extra=extra, via=via)


def sources():
    from assets.models import Asset, MaintenanceJob
    from contracts.models import WorkOrder, WorkOrderMilestone
    from hr.models import Employee, EmployeeDocument
    from labour.models import LabourWorker
    from plant.models import Machine, MachineRental, ServiceRecord
    from procurement.models import PurchaseOrderSchedule
    from projects.models import ClientAgreement, ContractSecurity
    from sales.models import ClientCertificate
    from vendors.models import VendorComplianceDocument
    a = lambda o: f'{o.tag} {o.name}'
    m = lambda o: f'{o.code} {o.name}'
    return [
        _src('contract', 'BG / EMD expiry', ContractSecurity, 'expiry_date', 'contract_security',
             lambda o: f'BG/EMD expires — {o.get_kind_display() if hasattr(o, "get_kind_display") else o.kind} {o.instrument_no} {o.bank}'.strip(), lambda o: f'/projects/securities/{o.pk}', status=['active']),
        _src('contract', 'Security return due', ContractSecurity, 'return_due_date', 'contract_security',
             lambda o: f'Security return due — {o.instrument_no or o.document_no}', lambda o: f'/projects/securities/{o.pk}', status=['active']),
        _src('contract', 'Contract completion', ClientAgreement, 'completion_date', 'client_agreement',
             lambda o: f'Contract completion — {o.agreement_no or o.document_no}', lambda o: f'/projects/agreements/{o.pk}'),
        _src('contract', 'Work order end', WorkOrder, 'end_date', 'work_order',
             lambda o: f'Work order ends — {o.title}', lambda o: f'/contracts/work-orders/{o.pk}'),
        _src('contract', 'WO milestone', WorkOrderMilestone, 'due_date', 'work_order',
             lambda o: f'WO milestone due — {o.name} · {o.wo.title}', lambda o: f'/contracts/work-orders/{o.wo_id}', extra=Q(achieved_on__isnull=True), via='wo__'),
        _src('purchase', 'PO delivery', PurchaseOrderSchedule, 'due_date', 'purchase_order',
             lambda o: f'PO delivery due — {o.line.po.document_no} · {o.line.item.name}', lambda o: f'/procurement/purchase-orders/{o.line.po_id}', via='line__po__'),
        _src('purchase', 'Vendor document expiry', VendorComplianceDocument, 'expires_on', 'vendor_document',
             lambda o: f'Vendor document expires — {o.document_type} · {o.vendor.legal_name}', lambda o: f'/vendors/documents/{o.pk}', status=['approved']),
        _src('asset', 'Calibration due', Asset, 'calibration_valid_to', 'asset', lambda o: f'Calibration due — {a(o)}', lambda o: f'/assets/register/{o.pk}'),
        _src('asset', 'Asset insurance expiry', Asset, 'insurance_valid_to', 'asset', lambda o: f'Asset insurance expires — {a(o)}', lambda o: f'/assets/register/{o.pk}'),
        _src('asset', 'Asset service due', Asset, 'next_service_due', 'asset', lambda o: f'Service due — {a(o)}', lambda o: f'/assets/register/{o.pk}'),
        _src('asset', 'Maintenance job due', MaintenanceJob, 'due_date', 'asset_maintenance',
             lambda o: f'Maintenance due — {o.document_no} · {o.asset.tag}', lambda o: f'/assets/maintenance/{o.pk}', extra=~Q(status__in=['verified'])),
        _src('plant', 'Load test expiry', Machine, 'load_test_valid_to', 'machine', lambda o: f'Load test expires — {m(o)}', lambda o: f'/plant/machines/{o.pk}'),
        _src('plant', 'Fitness expiry', Machine, 'fitness_valid_to', 'machine', lambda o: f'RTO fitness expires — {m(o)}', lambda o: f'/plant/machines/{o.pk}'),
        _src('plant', 'Machine insurance expiry', Machine, 'insurance_valid_to', 'machine', lambda o: f'Machine insurance expires — {m(o)}', lambda o: f'/plant/machines/{o.pk}'),
        _src('plant', 'Hire agreement end', MachineRental, 'valid_to', 'machine',
             lambda o: f'Hire agreement ends — {m(o.machine)}', lambda o: f'/plant/machines/{o.machine_id}', via='machine__', status=False),
        _src('plant', 'Machine service due', ServiceRecord, 'due_on', 'machine_service',
             lambda o: f'Machine service due — {o.document_no} · {o.machine.code}', lambda o: f'/plant/servicing/{o.pk}'),
        _src('people', 'Licence / document expiry', EmployeeDocument, 'valid_to', 'employee_document',
             lambda o: f'Licence expires — {o.title} · {o.employee.name}', lambda o: f'/hr/documents/{o.pk}'),
        _src('people', 'Probation end', Employee, 'probation_end', 'employee', lambda o: f'Probation ends — {o.name}', lambda o: f'/hr/employees/{o.pk}', status=['active', 'notice']),
        _src('people', 'Contract end', Employee, 'contract_end', 'employee', lambda o: f'Employment contract ends — {o.name}', lambda o: f'/hr/employees/{o.pk}', status=['active', 'notice']),
        _src('people', 'BOCW card expiry', LabourWorker, 'bocw_valid_to', 'labour_worker', lambda o: f'BOCW card expires — {o.name}', lambda o: f'/labour/master/{o.pk}'),
        _src('people', 'Safety induction expiry', LabourWorker, 'induction_valid_to', 'labour_worker', lambda o: f'Safety induction expires — {o.name}', lambda o: f'/labour/master/{o.pk}'),
        _src('finance', 'Client payment due', ClientCertificate, 'due_date', 'client_certificate',
             lambda o: f'Client payment due — {o.document_no}', lambda o: f'/sales/certified/{o.pk}'),
    ]


def items(user, d0, d1, today=None):
    """Due items in [d0, d1) the user may see."""
    from iam.authz import Authz
    from core.services import business_date
    if getattr(user, 'party_id', None): return []
    az, today = Authz(user), today or business_date()
    granted = {r for (_ro, r, a) in az.grants if a in ('view', 'list')}
    out = []
    for s in sources():
        if s['resource'] not in granted: continue
        v = s['via']
        q = az.scope_q(s['resource'], 'view', entity_field=f'{v}entity_id', project_field=f'{v}project_id', site_field=f'{v}site_id', owner_field=f'{v}created_by_id')
        qs = s['model'].objects.filter(q, **{f'{s["field"]}__gte': d0, f'{s["field"]}__lt': d1})
        if s['status'] is not False:
            qs = qs.filter(**{f'{v}status__in': s['status']}) if s['status'] else qs.exclude(**{f'{v}status__in': SKIP})
        if s['extra'] is not None: qs = qs.filter(s['extra'])
        for o in qs[:LIMIT]:
            d = getattr(o, s['field'])
            try: title = s['title'](o)
            except Exception: title = s['label']
            out.append({'id': str(o.pk), 'kind': 'due', 'group': s['group'], 'key': f"due:{s['label']}:{o.pk}", 'title': title, 'start': d.isoformat(), 'end': d.isoformat(),
                        'allDay': True, 'link': s['link'](o), 'label': s['label'], 'overdue': d < today})
    out += _finance(az, user, d0, d1, today, granted)
    return out


def _finance(az, user, d0, d1, today, granted):
    """Statutory filings (GST, TDS, PF/ESI …) and supplier / contractor payments due, from the Accounts compliance calendar."""
    from accounting import compliance as cmp
    from core.models import LegalEntity
    rows = []
    for e in LegalEntity.objects.filter(org=user.org, is_active=True):
        tax = 'tax_working' in granted and az.check('tax_working', 'view', entity_id=e.pk).allowed
        pay = 'material_bill' in granted and az.check('material_bill', 'view', entity_id=e.pk).allowed
        if tax:
            for r in cmp.calendar_for(e, d0, d1 - timedelta(days=1), today):
                if r['state'] == 'filed': continue
                rows.append({'id': f"{e.pk}:{r['form']}:{r['period']}", 'kind': 'due', 'group': 'finance', 'key': f"tax:{e.pk}:{r['form']}:{r['period']}",
                             'title': f"{r['label']} — {r['periodLabel']}", 'start': r['due'].isoformat(), 'end': r['due'].isoformat(), 'allDay': True,
                             'link': '/accounts/compliance', 'label': 'Statutory filing', 'overdue': r['state'] == 'overdue'})
        if pay:
            for r in cmp.payments_due(e, d0, d1 - timedelta(days=1), today):
                if r['due'] < d0: continue
                rows.append({'id': f"{e.pk}:{r['link']}", 'kind': 'due', 'group': 'finance', 'key': f"pay:{r['link']}", 'title': f"{r['label']} · ₹{r['amount']}",
                             'start': r['due'].isoformat(), 'end': r['due'].isoformat(), 'allDay': True, 'link': r['link'] or '/accounts/compliance',
                             'label': 'Vendor payment due', 'overdue': r['state'] == 'overdue'})
    return rows
