"""Role dashboards: one scoped section per module the signed-in user's roles can open.

Every number is a database aggregate over `Authz.scope_q(resource, 'view')`, so a role only ever sees totals of the
records it could open in the register itself; sections appear only for modules in `iam.modules.for_roles` and only when
the role holds a view grant on the underlying register. Money is summed only on commercial registers the role can view;
no payroll / CTC figure is aggregated here (HR MIS keeps its own payroll permission and small-group suppression).
"""
import datetime as dt
import logging
from decimal import Decimal

from django.apps import apps
from django.db.models import Count, F, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.conf import settings
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from iam.authz import Authz
from iam.modules import for_roles
from workflow import engine

log = logging.getLogger(__name__)

def ist(t=None):
    """Display time (Asia/Kolkata): server stores UTC (TIME_ZONE='UTC'), so wall-clock rules must convert first."""
    from zoneinfo import ZoneInfo
    return (t or timezone.now()).astimezone(ZoneInfo(settings.DISPLAY_TIME_ZONE))


# Primary focus per role: these modules lead the dashboard (and its headline KPIs) for that role; others follow.
FOCUS = {
    'SITE_ENGINEER': ['projects', 'quality', 'labour', 'procurement', 'plant'], 'PROJECT_MANAGER': ['projects', 'contracts', 'sales', 'quality', 'procurement'],
    'PMO_PLANNER': ['projects', 'contracts', 'labour'], 'QA_INSPECTOR': ['quality', 'procurement'], 'QA_LEAD': ['quality', 'vendors'],
    'PROCUREMENT_BUYER': ['procurement', 'vendors'], 'PROCUREMENT_APPROVER': ['procurement', 'vendors'], 'STORE_KEEPER': ['procurement', 'assets', 'plant'],
    'STORE_CHECKER': ['procurement'], 'GATE_OPERATOR': ['procurement'], 'VENDOR_ADMIN': ['vendors'], 'CONTRACTS_MAKER': ['contracts', 'projects'],
    'MEASUREMENT_CHECKER': ['contracts', 'sales'], 'BILLING_ENGINEER': ['sales', 'contracts'], 'SALES_EXECUTIVE': ['sales'],
    'ACCOUNTANT': ['accounts', 'sales', 'procurement'], 'AP_AR_MAKER': ['accounts', 'procurement', 'contracts'], 'FINANCE_CHECKER': ['accounts', 'sales', 'procurement'],
    'HR_ADMIN': ['hr', 'labour'], 'BENEFITS_ADMIN': ['hr'], 'PAYROLL_MAKER': ['hr', 'labour'], 'PAYROLL_CHECKER': ['hr', 'labour'], 'LINE_MANAGER': ['hr'],
    'EMPLOYEE_SELF': ['hr'], 'REDEVELOPMENT_OFFICER': ['hr'], 'PARKING_OPERATOR': ['hr'], 'LABOUR_SUPERVISOR': ['labour', 'contracts', 'quality'],
    'LABOUR_RATE_CHECKER': ['labour'], 'ASSET_CUSTODIAN': ['assets'], 'MAINTENANCE_CHECKER': ['plant', 'assets'], 'PLANT_DISPATCHER': ['plant'],
    'MACHINE_OPERATOR': ['plant'], 'IT_SUPPORT': ['helpdesk'], 'IT_LEAD': ['helpdesk'],
    'MANAGEMENT_VIEWER': ['projects', 'sales', 'accounts', 'procurement', 'contracts'], 'AUDITOR': ['accounts', 'procurement', 'sales'],
}
TITLES = {'projects': 'Projects & Planning', 'procurement': 'Procurement & Stores', 'vendors': 'Vendors', 'contracts': 'Work & Contractors', 'quality': 'QC & Snags',
          'sales': 'Sales & Billing', 'accounts': 'Accounts', 'hr': 'HR & People', 'labour': 'Labour', 'assets': 'Assets', 'plant': 'Plant & Machinery', 'helpdesk': 'IT Helpdesk'}
CLOSED = {'cancelled', 'rejected', 'superseded', 'withdrawn', 'void', 'reversed'}


def _n(v):
    return float(v or 0)


def _months(n=6):
    today = ist().date().replace(day=1)
    out = []
    for i in range(n - 1, -1, -1):
        y, m = today.year, today.month - i
        while m <= 0: y, m = y - 1, m + 12
        out.append(dt.date(y, m, 1))
    return out


class Ctx:
    def __init__(self, request, ctx):
        self.user, self.authz, self.ctx = request.user, Authz(request.user), ctx
        self.viewable = {r for (_role, r, a) in self.authz.grants if a == 'view'}

    def can(self, resource):
        return resource in self.viewable

    def qs(self, label, resource, *, project=True, extra=None):
        M = apps.get_model(label)
        q = self.authz.scope_q(resource, 'view')
        if extra is not None: q |= extra
        qs = M.objects.filter(q)
        names = {f.name for f in M._meta.fields}
        if self.ctx.get('entity') and 'entity' in names: qs = qs.filter(entity_id=self.ctx['entity'])
        if project and self.ctx.get('project') and 'project' in names: qs = qs.filter(project_id=self.ctx['project'])
        if project and self.ctx.get('site') and 'site' in names: qs = qs.filter(Q(site_id=self.ctx['site']) | Q(site_id__isnull=True))
        return qs


# ---- chart builders (all return plain lists the web draws as SVG) ----------------------------------------------------
def by_field(qs, field, top=8, exclude_closed=False):
    if exclude_closed: qs = qs.exclude(status__in=CLOSED)
    rows = list(qs.values(field).annotate(n=Count('pk')).order_by('-n')[:top + 1])
    out = [{'label': str(r[field]) if r[field] not in (None, '') else '—', 'value': r['n']} for r in rows[:top]]
    if len(rows) > top: out.append({'label': 'Other', 'value': qs.count() - sum(x['value'] for x in out)})
    return out


def monthly(qs, date_field, series, months=6):
    """series: [(key, label, amount_field or None, extra_filter Q or None)] -> {'months': [...], 'series': [{key,label,values}]}"""
    ms = _months(months)
    start = timezone.make_aware(dt.datetime.combine(ms[0], dt.time.min)) if date_field.endswith('_at') else ms[0]
    base = qs.filter(**{f'{date_field}__gte': start})
    out = []
    for key, label, amount, flt in series:
        q = base.filter(flt) if flt is not None else base
        agg = Sum(amount) if amount else Count('pk')
        got = {r['m'].date() if hasattr(r['m'], 'date') else r['m']: r['v'] for r in q.annotate(m=TruncMonth(date_field)).values('m').annotate(v=agg)}
        out.append({'key': key, 'label': label, 'money': bool(amount), 'values': [_n(got.get(m)) for m in ms]})
    return {'months': [m.strftime('%b %y') for m in ms], 'series': out}


def daily(qs, date_field, series, days=14):
    start = ist().date() - dt.timedelta(days=days - 1)
    ds = [start + dt.timedelta(days=i) for i in range(days)]
    out = []
    for key, label, agg_expr, base in series:
        q = (base if base is not None else qs).filter(**{f'{date_field}__gte': timezone.make_aware(dt.datetime.combine(start, dt.time.min)) if date_field.endswith('_at') else start})
        got = {r['d']: r['v'] for r in q.annotate(d=TruncDate(date_field) if date_field.endswith('_at') else F(date_field)).values('d').annotate(v=agg_expr)}
        out.append({'key': key, 'label': label, 'values': [_n(got.get(d)) for d in ds]})
    return {'days': [d.strftime('%d %b') for d in ds], 'series': out}


def kpi(label, value, *, money=False, hint=None, tone=None, link=None):
    return {'label': label, 'value': _n(value) if money else value, 'money': money, 'hint': hint, 'tone': tone, 'link': link}


# ---- module sections -------------------------------------------------------------------------------------------------
def projects(c):
    charts, kpis = [], []
    today = ist().date()
    if c.can('dpr'):
        dprs = c.qs('projects.Dpr', 'dpr')
        Res, Delay = apps.get_model('projects.DprResource'), apps.get_model('projects.DprDelay')
        recent = dprs.exclude(status__in=CLOSED)
        charts.append({'type': 'line', 'title': 'Daily progress reports & manpower (14 days)', 'link': '/projects/dpr',
                       **daily(recent, 'report_date', [('dpr', 'DPRs filed', Count('pk'), recent),
                                                       ('men', 'Manpower on DPR', Sum('resources__count', filter=Q(resources__kind='manpower')), recent)])})
        lost = list(Delay.objects.filter(dpr__in=recent.filter(report_date__gte=today - dt.timedelta(days=30))).values('category').annotate(v=Sum('hours_lost')).order_by('-v')[:8])
        charts.append({'type': 'donut', 'title': 'Hindrance hours by cause (30 days)', 'link': '/projects/dpr', 'unit': 'h',
                       'data': [{'label': r['category'], 'value': _n(r['v'])} for r in lost]})
        kpis.append(kpi('DPRs today', recent.filter(report_date=today).count(), hint='Filed for today', link='/projects/dpr'))
        kpis.append(kpi('DPRs in review', dprs.filter(status='in_review').count(), tone='amber', link='/projects/dpr'))
    if c.can('client_agreement'):
        ag = c.qs('projects.ClientAgreement', 'client_agreement').filter(status='approved')
        kpis.append(kpi('Contract value (approved LOAs)', ag.aggregate(v=Sum('contract_value'))['v'], money=True, link='/projects/agreements'))
    if c.can('contract_security'):
        sec = c.qs('projects.ContractSecurity', 'contract_security').filter(status='active')
        soon = sec.filter(expiry_date__lte=today + dt.timedelta(days=30))
        kpis.append(kpi('BG / EMD expiring ≤ 30 days', soon.count(), tone='red' if soon.exists() else None, hint='Active instruments', link='/projects/securities'))
        charts.append({'type': 'bar', 'title': 'Active securities by kind (₹)', 'link': '/projects/securities', 'money': True,
                       'data': [{'label': r['kind'], 'value': _n(r['v'])} for r in sec.values('kind').annotate(v=Sum('amount')).order_by('-v')]})
    if c.can('tender'):
        charts.append({'type': 'donut', 'title': 'Tenders by status', 'link': '/projects/tenders', 'data': by_field(c.qs('projects.Tender', 'tender'), 'status')})
    return kpis, charts


def procurement(c):
    charts, kpis = [], []
    if c.can('purchase_order'):
        po = c.qs('procurement.PurchaseOrder', 'purchase_order')
        live = po.filter(status__in=['released', 'acknowledged', 'part_received', 'received', 'closed', 'approved'])
        charts.append({'type': 'bar', 'title': 'Purchase orders released (₹, 6 months)', 'link': '/procurement/purchase-orders',
                       **monthly(live, 'effective_date', [('po', 'PO value', 'total', None)])})
        kpis.append(kpi('Open PO value', live.exclude(status__in=['received', 'closed']).aggregate(v=Sum('total'))['v'], money=True, link='/procurement/purchase-orders'))
    if c.can('material_request'):
        mr = c.qs('procurement.MaterialRequest', 'material_request')
        charts.append({'type': 'donut', 'title': 'Material requests by status', 'link': '/procurement/material-requests', 'data': by_field(mr, 'status')})
        kpis.append(kpi('Material requests pending', mr.filter(status__in=['draft', 'in_review', 'returned']).count(), tone='amber', link='/procurement/material-requests'))
    if c.can('goods_receipt'):
        kpis.append(kpi('GRNs in review', c.qs('procurement.GoodsReceipt', 'goods_receipt').filter(status='in_review').count(), link='/procurement/grn'))
    if c.can('material_bill'):
        mb = c.qs('procurement.MaterialBill', 'material_bill').exclude(status__in=CLOSED)
        charts.append({'type': 'bar', 'title': 'Supplier bills passed (₹, 6 months)', 'link': '/procurement/billing',
                       **monthly(mb, 'invoice_date', [('bill', 'Net payable', 'net_payable', None)])})
    return kpis, charts


def vendors(c):
    charts, kpis = [], []
    if c.can('vendor'):
        v = c.qs('vendors.Vendor', 'vendor', project=False)
        charts.append({'type': 'donut', 'title': 'Vendors by status', 'link': '/vendors/list', 'data': by_field(v, 'status')})
        kpis.append(kpi('Approved vendors', v.filter(status='approved').count(), link='/vendors/list'))
    if c.can('vendor_document'):
        d = c.qs('vendors.VendorComplianceDocument', 'vendor_document', project=False).filter(status='approved')
        kpis.append(kpi('Compliance docs expiring ≤ 30 days', d.filter(expires_on__lte=ist().date() + dt.timedelta(days=30)).count(), tone='amber', link='/vendors/documents'))
    return kpis, charts


def contracts(c):
    charts, kpis = [], []
    if c.can('work_order'):
        wo = c.qs('contracts.WorkOrder', 'work_order')
        charts.append({'type': 'donut', 'title': 'Work orders by status', 'link': '/contracts/work-orders', 'data': by_field(wo, 'status')})
        kpis.append(kpi('Active work orders', wo.filter(status='approved').count(), link='/contracts/work-orders'))
    if c.can('measurement'):
        m = c.qs('contracts.Measurement', 'measurement').exclude(status__in=CLOSED)
        charts.append({'type': 'bar', 'title': 'Measured work value (₹, 6 months)', 'link': '/contracts/measurements',
                       **monthly(m, 'measured_on', [('mb', 'Measured', 'amount', Q(status='approved')), ('pend', 'Awaiting check', 'amount', Q(status='in_review'))])})
        kpis.append(kpi('Measurements to check', m.filter(status='in_review').count(), tone='amber', link='/contracts/measurements'))
    if c.can('contractor_bill'):
        b = c.qs('contracts.ContractorBill', 'contractor_bill').exclude(status__in=CLOSED)
        charts.append({'type': 'bar', 'title': 'Contractor bills: payable vs paid (₹)', 'link': '/contracts/invoices',
                       **monthly(b, 'bill_date', [('net', 'Net payable', 'net_payable', None), ('paid', 'Paid', 'paid_amount', None)])})
        kpis.append(kpi('Contractor dues outstanding', _n(b.aggregate(v=Sum('net_payable'))['v']) - _n(b.aggregate(v=Sum('paid_amount'))['v']), money=True, link='/contracts/invoices'))
    return kpis, charts


def quality(c):
    charts, kpis = [], []
    if c.can('qc_inspection'):
        i = c.qs('quality.Inspection', 'qc_inspection').exclude(status__in=CLOSED)
        done = i.exclude(passed__isnull=True)
        charts.append({'type': 'donut', 'title': 'Inspection results', 'link': '/quality/checklists',
                       'data': [{'label': 'Passed', 'value': done.filter(passed=True).count()}, {'label': 'Failed', 'value': done.filter(passed=False).count()},
                                {'label': 'Pending', 'value': i.filter(passed__isnull=True).count()}]})
        kpis.append(kpi('Inspections pending', i.filter(passed__isnull=True).count(), tone='amber', link='/quality/checklists'))
    if c.can('quality_snag'):
        s = c.qs('snags.Snag', 'quality_snag')
        open_ = s.exclude(status__in=CLOSED | {'closed', 'verified'})
        charts.append({'type': 'bar', 'title': 'Open snags by severity', 'link': '/quality/snags', 'data': by_field(open_, 'severity')})
        charts.append({'type': 'donut', 'title': 'Snags by status', 'link': '/quality/snags', 'data': by_field(s, 'status')})
        kpis.append(kpi('Open snags', open_.count(), link='/quality/snags'))
        kpis.append(kpi('Overdue snags', open_.filter(due_at__lt=timezone.now()).count(), tone='red', link='/quality/snags'))
    return kpis, charts


def sales(c):
    charts, kpis = [], []
    series, sources = [], []
    if c.can('ra_bill'):
        ra = c.qs('sales.RaBill', 'ra_bill').exclude(status__in=CLOSED)
        sources.append(('billed', 'Billed (RA)', ra, 'bill_date', 'invoice_total'))
        kpis.append(kpi('RA bills in review', ra.filter(status='in_review').count(), tone='amber', link='/sales/running-bills'))
    if c.can('client_certificate'):
        ce = c.qs('sales.ClientCertificate', 'client_certificate').filter(status='approved')
        sources.append(('certified', 'Certified', ce, 'cert_date', 'net_certified'))
        kpis.append(kpi('Certified (approved)', ce.aggregate(v=Sum('net_certified'))['v'], money=True, link='/sales/certified'))
    if c.can('client_receipt'):
        rc = c.qs('sales.ClientReceipt', 'client_receipt').filter(status__in=['approved', 'reconciled', 'posted'])
        sources.append(('received', 'Received', rc, 'received_on', 'amount'))
        kpis.append(kpi('Received (approved)', rc.aggregate(v=Sum('amount'))['v'], money=True, link='/sales/collections'))
    if sources:
        ms = _months()
        for key, label, qs, df, amt in sources:
            s = monthly(qs, df, [(key, label, amt, None)])['series'][0]
            series.append(s)
        charts.append({'type': 'bar', 'title': 'Billed vs certified vs received (₹, 6 months)', 'link': '/sales/running-bills', 'months': [m.strftime('%b %y') for m in ms], 'series': series})
    if c.can('client_certificate') and c.can('client_receipt'):
        kpis.append(kpi('Receivable (certified − received)', _n(kpis[-2]['value']) - _n(kpis[-1]['value']), money=True, tone='amber', link='/sales/collections'))
    return kpis, charts


def accounts(c):
    charts, kpis = [], []
    today = ist().date()
    if c.can('vendor_payment'):
        vp = c.qs('accounting.VendorPayment', 'vendor_payment').exclude(status__in=CLOSED)
        charts.append({'type': 'bar', 'title': 'Payments released (₹, 6 months)', 'link': '/accounts/vendor-payments',
                       **monthly(vp, 'pay_date', [('paid', 'Released', 'amount', Q(status__in=['released', 'cleared', 'posted', 'reconciled'])), ('pipe', 'In approval', 'amount', Q(status__in=['draft', 'in_review', 'approved']))])})
        kpis.append(kpi('Payments awaiting approval', vp.filter(status='in_review').count(), tone='amber', link='/accounts/vendor-payments'))
    dues = []
    if c.can('material_bill'):
        dues.append(c.qs('procurement.MaterialBill', 'material_bill').filter(status__in=['approved', 'posted']).values_list('due_date', 'net_payable'))
    if c.can('contractor_bill'):
        cb = c.qs('contracts.ContractorBill', 'contractor_bill').filter(status__in=['approved', 'posted'])
        dues.append([(d, _n(n) - _n(p)) for d, n, p in cb.values_list('due_date', 'net_payable', 'paid_amount')])
    if dues:
        buckets = {'Not due': 0.0, '0–30 days': 0.0, '31–60 days': 0.0, '61–90 days': 0.0, '> 90 days': 0.0}
        for rows in dues:
            for due, amt in rows:
                if not amt: continue
                late = (today - due).days if due else 0
                key = 'Not due' if late <= 0 else '0–30 days' if late <= 30 else '31–60 days' if late <= 60 else '61–90 days' if late <= 90 else '> 90 days'
                buckets[key] += _n(amt)
        charts.append({'type': 'bar', 'title': 'Payables ageing (₹)', 'link': '/accounts/vendor-payments', 'money': True, 'data': [{'label': k, 'value': v} for k, v in buckets.items()]})
        kpis.append(kpi('Payables overdue', sum(v for k, v in buckets.items() if k != 'Not due'), money=True, tone='red', link='/accounts/vendor-payments'))
    if c.can('journal'):
        j = c.qs('accounting.Voucher', 'journal')
        charts.append({'type': 'donut', 'title': 'Vouchers by status', 'link': '/accounts/journals', 'data': by_field(j, 'status')})
        kpis.append(kpi('Vouchers to check', j.filter(status='in_review').count(), tone='amber', link='/accounts/journals'))
    return kpis, charts


def hr(c):
    charts, kpis = [], []
    if c.can('employee'):
        e = c.qs('hr.Employee', 'employee', project=False)
        active = e.filter(status__in=['active', 'approved', 'confirmed', 'probation'])
        charts.append({'type': 'bar', 'title': 'Headcount by department', 'link': '/hr/employees', 'data': by_field(active, 'department', top=10)})
        charts.append({'type': 'donut', 'title': 'Employment type', 'link': '/hr/employees', 'data': by_field(active, 'employment_type')})
        kpis.append(kpi('Active employees', active.count(), link='/hr/employees'))
        kpis.append(kpi('Joined this month', active.filter(date_of_joining__gte=ist().date().replace(day=1)).count(), link='/hr/employees'))
    if c.can('leave_request'):
        lv = c.qs('hr.LeaveRequest', 'leave_request', project=False)
        charts.append({'type': 'bar', 'title': 'Leave requests (6 months)', 'link': '/hr/leaves',
                       **monthly(lv.exclude(status__in=CLOSED), 'from_date', [('ok', 'Approved', None, Q(status='approved')), ('pend', 'Pending', None, Q(status='in_review'))])})
        kpis.append(kpi('Leave awaiting decision', lv.filter(status='in_review').count(), tone='amber', link='/hr/leaves'))
    if c.can('tenant_case'):
        tc = c.qs('hr.TenantCase', 'tenant_case')
        charts.append({'type': 'donut', 'title': 'R&R tenant cases by status', 'link': '/hr/tenants', 'data': by_field(tc, 'status')})
        kpis.append(kpi('R&R cases open', tc.exclude(status__in=CLOSED | {'closed', 'allotted'}).count(), link='/hr/tenants'))
    if c.can('parking_allocation'):
        pk = c.qs('hr.ParkingAllocation', 'parking_allocation')
        charts.append({'type': 'donut', 'title': 'Parking allocations by status', 'link': '/hr/parking', 'data': by_field(pk, 'status')})
        kpis.append(kpi('Active parking bays', pk.filter(status='approved', end_date__gte=ist().date()).count(), link='/hr/parking'))
    if c.can('expense_claim'):
        kpis.append(kpi('Claims in review', c.qs('hr.ExpenseClaim', 'expense_claim', project=False).filter(status='in_review').count(), link='/hr/claims'))
    return kpis, charts


def labour(c):
    charts, kpis = [], []
    if c.can('labour_attendance'):
        sh = c.qs('labour.AttendanceSheet', 'labour_attendance').exclude(status__in=CLOSED)
        charts.append({'type': 'line', 'title': 'Labour on site (14 days)', 'link': '/labour/attendance',
                       **daily(sh, 'work_date', [('present', 'Present', Sum('lines__headcount', filter=Q(lines__present=True)), sh), ('ot', 'OT hours', Sum('lines__ot_hours'), sh)])})
        today = sh.filter(work_date=ist().date())
        kpis.append(kpi('Labour present today', today.aggregate(v=Sum('lines__headcount', filter=Q(lines__present=True)))['v'] or 0, link='/labour/attendance'))
        Line = apps.get_model('labour.AttendanceLine')
        trades = Line.objects.filter(sheet__in=sh.filter(work_date__gte=ist().date() - dt.timedelta(days=6)), present=True).values('trade_name').annotate(v=Sum('headcount')).order_by('-v')[:8]
        charts.append({'type': 'bar', 'title': 'Man-days by trade (7 days)', 'link': '/labour/attendance', 'data': [{'label': r['trade_name'] or '—', 'value': _n(r['v'])} for r in trades]})
    if c.can('labour_worker'):
        kpis.append(kpi('Registered workers', c.qs('labour.LabourWorker', 'labour_worker').filter(status='approved').count(), link='/labour/master'))
    if c.can('labour_wage'):
        w = c.qs('labour.WageRun', 'labour_wage').exclude(status__in=CLOSED)
        charts.append({'type': 'bar', 'title': 'Labour wages (₹, 6 months)', 'link': '/labour/wages', **monthly(w, 'period_to', [('net', 'Net wages', 'net', None)])})
    return kpis, charts


def assets(c):
    charts, kpis = [], []
    if c.can('asset'):
        a = c.qs('assets.Asset', 'asset')
        live = a.filter(status__in=['approved', 'active', 'commissioned', 'in_use'])
        charts.append({'type': 'donut', 'title': 'Assets by category', 'link': '/assets/register', 'data': by_field(live, 'category')})
        charts.append({'type': 'bar', 'title': 'Assets by availability', 'link': '/assets/register', 'data': by_field(live, 'availability')})
        kpis.append(kpi('Assets in register', live.count(), link='/assets/register'))
        kpis.append(kpi('Calibration due ≤ 30 days', live.filter(calibration_required=True, calibration_valid_to__lte=ist().date() + dt.timedelta(days=30)).count(), tone='amber', link='/assets/register'))
    if c.can('asset_maintenance'):
        m = c.qs('assets.MaintenanceJob', 'asset_maintenance')
        kpis.append(kpi('Open maintenance jobs', m.exclude(status__in=CLOSED | {'completed', 'closed'}).count(), link='/assets/maintenance'))
    return kpis, charts


def plant(c):
    charts, kpis = [], []
    if c.can('machine'):
        m = c.qs('plant.Machine', 'machine').exclude(status__in=CLOSED | {'retired'})
        charts.append({'type': 'donut', 'title': 'Fleet availability', 'link': '/plant/machines', 'data': by_field(m, 'availability')})
        kpis.append(kpi('Machines in fleet', m.count(), link='/plant/machines'))
        kpis.append(kpi('Under breakdown', m.filter(availability__in=['breakdown', 'under_repair', 'down']).count(), tone='red', link='/plant/machines'))
    if c.can('machine_log'):
        lg = c.qs('plant.MachineLog', 'machine_log').exclude(status__in=CLOSED)
        charts.append({'type': 'line', 'title': 'Machine working vs idle hours (14 days)', 'link': '/plant/fuel',
                       **daily(lg, 'log_date', [('work', 'Working h', Sum('hours'), lg), ('idle', 'Idle h', Sum('idle_hours'), lg)])})
    if c.can('machine_fuel'):
        f = c.qs('plant.FuelIssue', 'machine_fuel').exclude(status__in=CLOSED)
        charts.append({'type': 'bar', 'title': 'Diesel issued (litres, 6 months)', 'link': '/plant/fuel', **monthly(f, 'issue_date', [('l', 'Litres', 'qty', None)])})
        for s in charts[-1]['series']: s['money'] = False
    if c.can('machine_downtime'):
        kpis.append(kpi('Open breakdowns', c.qs('plant.MachineDowntime', 'machine_downtime').filter(end_at__isnull=True).exclude(status__in=CLOSED).count(), tone='red', link='/plant/downtime'))
    return kpis, charts


def helpdesk(c):
    t = c.qs('helpdesk.Ticket', 'it_ticket', project=False, extra=Q(created_by=c.user))
    open_ = t.exclude(status__in=['closed', 'cancelled', 'resolved'])
    kpis = [kpi('Open tickets', open_.count(), link='/helpdesk/tickets'), kpi('SLA breached', open_.filter(resolve_due_at__lt=timezone.now()).count(), tone='red', link='/helpdesk/tickets')]
    charts = [{'type': 'donut', 'title': 'Open tickets by priority', 'link': '/helpdesk/tickets', 'data': by_field(open_, 'priority')},
              {'type': 'bar', 'title': 'Tickets raised (6 months)', 'link': '/helpdesk/tickets', **monthly(t, 'created_at', [('n', 'Raised', None, None), ('done', 'Resolved', None, Q(status__in=['resolved', 'closed']))])}]
    return kpis, charts


def me(c):
    """The signed-in employee's own month: attendance, leave and claims (own records only, never anyone else's)."""
    E = apps.get_model('hr.Employee')
    emp = E.objects.filter(user=c.user).exclude(status__in=CLOSED).order_by('-effective_date').first()
    if not emp: return [], []
    first = ist().date().replace(day=1)
    days = apps.get_model('hr.AttendanceDay').objects.filter(employee=emp, date__gte=first, date__lte=ist().date())
    att = by_field(days, 'status')
    lv = apps.get_model('hr.LeaveRequest').objects.filter(employee=emp)
    cl = apps.get_model('hr.ExpenseClaim').objects.filter(employee=emp) if 'employee' in {f.name for f in apps.get_model('hr.ExpenseClaim')._meta.fields} else apps.get_model('hr.ExpenseClaim').objects.none()
    kpis = [kpi('Days present (this month)', _n(days.aggregate(v=Sum('present_units'))['v']), link='/hr/attendance'),
            kpi('Leave days taken (this month)', _n(days.aggregate(v=Sum('leave_units'))['v']), link='/hr/leaves'),
            kpi('My leave requests pending', lv.filter(status='in_review').count(), tone='amber', link='/hr/leaves'),
            kpi('My claims pending', cl.filter(status__in=['in_review', 'approved']).count(), link='/hr/claims')]
    charts = [{'type': 'donut', 'title': f'My attendance · {first:%B %Y}', 'link': '/hr/attendance', 'data': att},
              {'type': 'bar', 'title': 'My leave requests (6 months)', 'link': '/hr/leaves', **monthly(lv.exclude(status__in=CLOSED), 'from_date', [('n', 'Requests', None, None)])}]
    return kpis, charts


TITLES['me'] = 'My workspace'
SECTIONS = {'me': me, 'projects': projects, 'procurement': procurement, 'vendors': vendors, 'contracts': contracts, 'quality': quality, 'sales': sales,
            'accounts': accounts, 'hr': hr, 'labour': labour, 'assets': assets, 'plant': plant, 'helpdesk': helpdesk}


def approvals(user, ctx):
    now, by_reg, ageing = timezone.now(), {}, {'Due later': 0, 'Due ≤ 24 h': 0, 'Overdue 1–3 days': 0, 'Overdue > 3 days': 0}
    total = overdue = 0
    for task, doc in engine.inbox(user):
        if ctx.get('entity') and doc.entity_id != ctx['entity']: continue
        if ctx.get('project') and getattr(doc, 'project_id', None) and doc.project_id != ctx['project']: continue
        total += 1
        overdue += bool(task.due_at and task.due_at < now)
        label = doc._meta.verbose_name.title()
        by_reg[label] = by_reg.get(label, 0) + 1
        h = (task.due_at - now).total_seconds() / 3600 if task.due_at else 999
        ageing['Due later' if h > 24 else 'Due ≤ 24 h' if h >= 0 else 'Overdue 1–3 days' if h >= -72 else 'Overdue > 3 days'] += 1
    return {'total': total, 'overdue': overdue, 'byRegister': sorted([{'label': k, 'value': v} for k, v in by_reg.items()], key=lambda x: -x['value'])[:8],
            'ageing': [{'label': k, 'value': v} for k, v in ageing.items()]}


@api_view(['GET'])
def role_dashboard(request):
    class P(serializers.Serializer):
        entity = serializers.UUIDField(required=False)
        project = serializers.UUIDField(required=False)
        site = serializers.UUIDField(required=False)
    p = P(data=request.query_params); p.is_valid(raise_exception=True)
    c = Ctx(request, p.validated_data)
    roles = sorted(c.authz.roles())
    modules = for_roles(roles)
    focus = []
    for r in roles:
        for m in FOCUS.get(r, []):
            if m not in focus: focus.append(m)
    order = [m for m in focus if m in modules] + [m for m in modules if m not in focus]
    if c.user.party_id is None: order = (['me'] + order) if 'EMPLOYEE_SELF' in roles else (order + ['me'])
    sections = []
    for m in order:
        fn = SECTIONS.get(m)
        if not fn: continue
        try:
            kpis, charts = fn(c)
        except Exception:  # one broken widget must not blank the whole dashboard; it is logged with the trace for IT
            log.exception('dashboard section %s failed', m)
            continue
        if kpis or charts:
            sections.append({'module': m, 'title': TITLES[m], 'focus': m in focus or (m == 'me' and 'EMPLOYEE_SELF' in roles), 'kpis': kpis, 'charts': charts})
    headline = [k for s in sections if s['focus'] for k in s['kpis']][:6] or [k for s in sections for k in s['kpis']][:6]
    return Response({'generatedAt': timezone.now().isoformat(), 'roles': roles, 'approvals': approvals(request.user, p.validated_data),
                     'headline': headline, 'sections': sections})
