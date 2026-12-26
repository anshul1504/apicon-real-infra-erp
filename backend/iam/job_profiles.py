"""ORG-05 job profiles: the 42 technical roles bundled by the job people actually do at a bridge contractor.

HR / admin picks "Site In-charge" instead of five role codes. The profile is suggested from the employee's designation,
its roles are granted together (company-wide, all projects), and "who can do what" is shown in plain words.
Privileged roles (finance / HR / payroll / admin) are granted only by an organisation or super admin.
"""
from django.db import transaction
from django.db.models import F

from core.services import DomainError, audit, business_date

# key: (label, who it is for, designation keywords, roles, what they do in plain words)
PROFILES = [
    ('management', 'Director / MD / GM', 'Managing director, directors, general managers',
     ['managing director', 'director', 'general manager', 'gm ', 'ceo'],
     ['MANAGEMENT_VIEWER', 'FINANCE_CHECKER', 'PROCUREMENT_APPROVER', 'PAYROLL_CHECKER', 'EMPLOYEE_SELF'],
     'Sees every module and report; gives final approval for purchases, payments, salary and big decisions'),
    ('admin_hr_tender', 'Admin, HR & tendering head', 'Head of administration, HR and govt tendering (not management)', ['head - marketing', 'admin & hr', 'admin and hr', 'tender'],
     ['HR_ADMIN', 'BENEFITS_ADMIN', 'SECURITY_OFFICER', 'PMO_PLANNER', 'FACILITY_MANAGER', 'EMPLOYEE_SELF'],
     'Runs office admin and HR, and prepares govt tenders and bids'),
    ('lift_operator', 'Lift operator', 'Lift operator / liftman on FOB, skywalk or building', ['lift operator', 'liftman', 'lift man'],
     ['LIFT_OPERATOR', 'EMPLOYEE_SELF'], 'Lift logbook: shift checklist, trips, closes the shift; reports breakdowns'),
    ('ticket_collector', 'Ticket collector', 'Ticket counter on the facility', ['ticket collector', 'ticket clerk', 'booking clerk', 'cashier'],
     ['TICKET_COLLECTOR', 'EMPLOYEE_SELF'], 'Opens the counter with the first ticket no., closes with cash and UPI'),
    ('ticket_checker', 'Ticket checker', 'Checks tickets on the facility', ['ticket checker', 'ticket examiner', 'tte'],
     ['TICKET_CHECKER', 'EMPLOYEE_SELF'], 'Checks tickets, records passengers without ticket and fines'),
    ('maintenance', 'Maintenance engineer / technician', 'Lift, DG, electrical and facility maintenance',
     ['maintenance', 'electrician', 'technician', 'mechanic'],
     ['MAINTENANCE_TECH', 'MAINTENANCE_CHECKER', 'ASSET_CUSTODIAN', 'EMPLOYEE_SELF'], 'Attends breakdowns, keeps the lifts and machines running'),
    ('chef', 'Chef / mess in-charge', 'Chef, cook, mess or canteen in-charge', ['chef', 'cook', 'mess', 'canteen', 'kitchen'],
     ['MESS_INCHARGE', 'EMPLOYEE_SELF'], 'Daily menu, headcount and kitchen cost'),
    ('hr', 'HR manager', 'HR manager, HR executive, admin officer', ['hr manager', 'hr executive', 'human resource', 'admin officer', 'hr '],
     ['HR_ADMIN', 'PAYROLL_MAKER', 'BENEFITS_ADMIN', 'EMPLOYEE_SELF'],
     'Adds and updates employees, documents, attendance, leave and salary sheets; creates logins'),
    ('finance', 'Finance head', 'GM finance, senior account manager', ['finance', 'sr account manager', 'senior account', 'account manager', 'cfo'],
     ['FINANCE_CHECKER', 'ACCOUNTANT', 'PAYROLL_CHECKER', 'EMPLOYEE_SELF'],
     'Checks and approves payments, vouchers, GST and payroll; sees all accounts'),
    ('accounts', 'Accountant', 'Accountant, account executive, junior accountant', ['accountant', 'account executive', 'accounts'],
     ['ACCOUNTANT', 'AP_AR_MAKER', 'EMPLOYEE_SELF'],
     'Enters vendor bills, receipts, payments, vouchers and GST; prepares statements for approval'),
    ('purchase', 'Purchase manager', 'Purchase manager, procurement head', ['purchase', 'procurement'],
     ['PROCUREMENT_BUYER', 'VENDOR_ADMIN', 'EMPLOYEE_SELF'],
     'Adds vendors, asks quotations, compares rates and raises purchase orders'),
    ('stores', 'Store keeper', 'Store keeper, store in-charge', ['store'],
     ['STORE_KEEPER', 'ASSET_CUSTODIAN', 'EMPLOYEE_SELF'],
     'Receives material (GRN), issues to site, keeps stock and tools records'),
    ('project_incharge', 'Project / site in-charge', 'Project in-charge, site in-charge, project manager',
     ['project in-charge', 'project incharge', 'project manager', 'site in-charge', 'site incharge', 'in-charge', 'incharge'],
     ['PROJECT_MANAGER', 'LINE_MANAGER', 'LABOUR_SUPERVISOR', 'MEASUREMENT_CHECKER', 'EMPLOYEE_SELF'],
     'Runs the site: plans work, approves material requests, DPR, labour and measurements; approves team leave'),
    ('design_assistant', 'Assistant designer', 'Assistant structure / structural design engineer', ['assistant structure design', 'assistant structural design', 'assistant design'],
     ['ASSISTANT_STRUCTURAL_DESIGNER', 'EMPLOYEE_SELF'],
     'Prepares drawings and BBS for the design engineer to check; no design release'),
    ('design', 'Design engineer', 'Structure design engineer', ['design'],
     ['STRUCTURAL_DESIGN_ENGINEER', 'EMPLOYEE_SELF'],
     'Uploads drawings and BBS, answers site queries, revises designs'),
    ('billing', 'Billing engineer', 'Billing engineer, quantity surveyor', ['billing', 'quantity surveyor', 'qs '],
     ['BILLING_ENGINEER', 'EMPLOYEE_SELF'],
     'Prepares client RA bills and contractor bills from measurements'),
    ('quality', 'Quality engineer', 'QA / QC engineer', ['quality', 'qa', 'qc'],
     ['QA_INSPECTOR', 'EMPLOYEE_SELF'],
     'Does inspections and tests, raises and closes snags'),
    ('site_engineer', 'Site engineer', 'Site engineer, engineer', ['site engineer', 'engineer'],
     ['SITE_ENGINEER', 'LABOUR_SUPERVISOR', 'EMPLOYEE_SELF'],
     'Writes DPR, raises material requests, marks labour attendance, records measurements'),
    ('marketing', 'Marketing / BD', 'Marketing, business development', ['marketing', 'business development', 'bd '],
     ['SALES_EXECUTIVE', 'EMPLOYEE_SELF'],
     'Tracks tenders, clients and sales orders'),
    ('security', 'Security officer / guard', 'Security officer, security supervisor, guards', ['security', 'guard', 'watchman', 'chowkidar'],
     ['SECURITY_OFFICER', 'EMPLOYEE_SELF'],
     'Runs the gate: visitor and vehicle registers, guard roster and handover, patrol rounds and the incident book'),
    ('reception', 'Receptionist', 'Receptionist, front office / front desk executive', ['reception', 'front office', 'front desk'],
     ['RECEPTIONIST', 'EMPLOYEE_SELF'],
     'Front desk: expected and walk-in visitors, visitor pass, courier / dak inward and outward'),
    ('supervisor', 'Supervisor', 'Site / labour supervisor', ['supervisor', 'foreman'],
     ['LABOUR_SUPERVISOR', 'EMPLOYEE_SELF'],
     'Marks labour attendance and work done at site'),
    ('staff', 'Staff (self-service)', 'Operators, ticket staff, data entry, drivers, helpers', [],
     ['EMPLOYEE_SELF'],
     'Own attendance, leave, salary slips and documents only'),
]
BY_KEY = {p[0]: p for p in PROFILES}
ALL_PROJECT_PROFILES = {'management'}  # client rule: only management (and admins) see every project; others join project teams
ALL_PROJECT_ROLES = {'SUPER_ADMIN', 'ORG_ADMIN', 'MANAGEMENT_VIEWER', 'AUDITOR'}

MODULE = [  # resource prefix → module name (first match wins)
    (('facility', 'lift_log', 'lift_breakdown', 'ticket_shift', 'ticket_check', 'mess_entry'), 'Facility O&M'),
    (('employee', 'attendance', 'leave', 'overtime', 'payroll', 'salary', 'hr', 'vacancy', 'candidate', 'separation', 'transfer', 'expense', 'loan', 'insurance', 'tax', 'benefit', 'comp_off', 'holiday', 'shift'), 'HR & payroll'),
    (('labour',), 'Labour'), (('machine', 'plant', 'fuel'), 'Plant & machinery'), (('asset',), 'Assets'),
    (('material_issue', 'stock', 'grn', 'warehouse', 'item', 'uom', 'store'), 'Stores'),
    (('material_request', 'purchase', 'rfq', 'quotation', 'po', 'procurement', 'indent'), 'Purchase'), (('vendor',), 'Vendors'),
    (('work_order', 'wo_', 'contractor', 'contract', 'measurement', 'bbs'), 'Work & contractors'),
    (('qc', 'quality', 'snag', 'ie_', 'bridge_quality'), 'Quality'),
    (('security', 'guard', 'visitor', 'vehicle_entry', 'patrol', 'courier'), 'Security & reception'),
    (('project', 'site', 'wbs', 'schedule', 'dpr', 'drawing', 'estimate', 'bridge_register', 'completion'), 'Projects'),
    (('sales', 'ra_bill', 'client', 'tender', 'invoice'), 'Sales & billing'),
    (('account', 'voucher', 'journal', 'ledger', 'gst', 'tds', 'payment', 'receipt', 'bank', 'fiscal', 'tally', 'rcm', 'budget'), 'Accounts'),
]
# ⭐ Client rule (26 Dec 2026): each designation sees only the modules of its job — in the menu AND in the API (no data leak).
# Nav module keys (iam.modules). None = no limit (management). Admin roles are never limited.
PROFILE_MODULES = {
    'management': None,
    'hr': {'hr', 'labour', 'policies', 'settings'},
    'admin_hr_tender': {'projects', 'sales', 'hr', 'policies', 'settings', 'security', 'facility'},
    'lift_operator': {'facility', 'hr'}, 'ticket_collector': {'facility', 'hr'}, 'ticket_checker': {'facility', 'hr'},
    'maintenance': {'facility', 'plant', 'assets', 'hr'}, 'chef': {'facility', 'hr'},
    'finance': {'accounts', 'procurement', 'vendors', 'sales', 'assets', 'policies', 'hr'},
    'accounts': {'accounts', 'procurement', 'vendors', 'sales', 'hr'},
    'purchase': {'procurement', 'vendors', 'hr'},
    'stores': {'procurement', 'assets', 'plant', 'hr'},
    'project_incharge': {'projects', 'procurement', 'vendors', 'contracts', 'quality', 'labour', 'plant', 'assets', 'hr'},
    'design_assistant': {'projects', 'quality', 'hr'},
    'design': {'projects', 'quality', 'hr'},
    'billing': {'projects', 'contracts', 'sales', 'hr'},
    'quality': {'projects', 'quality', 'hr'},
    'site_engineer': {'projects', 'procurement', 'contracts', 'quality', 'labour', 'hr'},
    'marketing': {'sales', 'hr'},
    'security': {'security', 'hr'},
    'reception': {'security', 'hr'},
    'supervisor': {'labour', 'quality', 'hr'},
    'staff': {'hr'},
}
# nav module → resource groups (module_of) blocked in the API when the nav module is not allowed. Projects / HR stay open in the API
# (project lists feed every screen; HR carries self-service) — they are hidden from the menu only.
NAV_RESOURCES = {'facility': {'Facility O&M'}, 'labour': {'Labour'}, 'plant': {'Plant & machinery'}, 'assets': {'Assets'}, 'procurement': {'Stores', 'Purchase'},
                 'vendors': {'Vendors'}, 'contracts': {'Work & contractors'}, 'quality': {'Quality'}, 'security': {'Security & reception'},
                 'sales': {'Sales & billing'}, 'accounts': {'Accounts'}}
UNLIMITED_ROLES = {'SUPER_ADMIN', 'ORG_ADMIN', 'MANAGEMENT_VIEWER', 'AUDITOR'}


def allowed_modules(user, roles):
    """Nav modules this login may use by its designation, or None for no limit (admins, management, logins without an employee record)."""
    if getattr(user, 'is_superuser', False) or set(roles) & UNLIMITED_ROLES: return None
    from hr.models import Employee
    d = Employee.objects.filter(user=user).exclude(status__in=['cancelled', 'rejected']).values_list('designation', flat=True).first()
    if d is None: return None
    return set(PROFILE_MODULES.get(suggest(d, user.org_id), {'hr'})) | set(getattr(user, 'extra_modules', None) or [])


def blocked_resource_groups(allowed):
    if allowed is None: return set()
    return set().union(*(g for m, g in NAV_RESOURCES.items() if m not in allowed))


CREATE = {'create_draft', 'edit_draft', 'submit', 'receive', 'dispatch', 'mark', 'work', 'progress', 'execute', 'handover', 'generate', 'respond'}
APPROVE = {'approve', 'verify', 'approve_hr', 'approve_attendance', 'release', 'close', 'reverse', 'reconcile', 'publish'}


def module_of(resource):
    for prefixes, name in MODULE:
        if resource.startswith(prefixes): return name
    return 'Other'


def norm(designation): return ' '.join((designation or '').lower().split())


def suggest(designation, org_id=None):
    """Admin's mapping for this designation (ORG-07) first, else the keyword match."""
    if org_id and designation:
        from iam.models import DesignationProfile
        o = DesignationProfile.objects.filter(org_id=org_id, designation=norm(designation)).values_list('profile', flat=True).first()
        if o in BY_KEY: return o
    return auto(designation)


def auto(designation):
    d = f" {(designation or '').lower()} "
    first = [x for x in PROFILES if x[0] == 'security']  # "Security in-charge / supervisor" is security, not project in-charge
    for key, _l, _w, words, _r, _s in first + [x for x in PROFILES if x[0] != 'security']:
        if any(w in d for w in words): return key
    return 'staff'


def can_do(roles):
    """Module → view / create / approve from the union of the roles' grants."""
    from iam.models import RoleGrant
    out = {}
    for res, act in RoleGrant.objects.filter(role_id__in=roles).values_list('resource', 'action'):
        m = out.setdefault(module_of(res), {'view': False, 'create': False, 'approve': False})
        if act in ('view', 'list'): m['view'] = True
        if act in CREATE: m['create'] = True
        if act in APPROVE: m['approve'] = True
    order = [n for _, n in MODULE] + ['Other']
    return [{'module': k, **v} for k, v in sorted(out.items(), key=lambda kv: order.index(kv[0])) if k != 'Other' or len(out) == 1]


def mine(roles):
    """ORG-06: the job profiles a login works as, from its roles (a profile counts when its lead role is held).
    Admins get 'admin' (every screen); a login with no lead role is 'staff'."""
    roles = set(roles)
    if roles & {'SUPER_ADMIN', 'ORG_ADMIN'}: return ['admin']
    out = [k for k, _l, _w, _words, r, _s in PROFILES if k != 'staff' and r[0] in roles]
    return out or ['staff']


def privileged(roles):
    from iam.models import Role
    return set(Role.objects.filter(code__in=roles, is_privileged=True).values_list('code', flat=True))


def is_admin(user, entity_id=None):
    from iam.models import RoleAssignment
    q = RoleAssignment.objects.filter(RoleAssignment.active_q(), user=user, role_id__in=['SUPER_ADMIN', 'ORG_ADMIN'])
    return q.filter(entity_id=entity_id).exists() if entity_id else q.exists()


def catalogue():
    return [{'key': k, 'label': l, 'who': w, 'roles': r, 'summary': s, 'privileged': sorted(privileged(r)), 'canDo': can_do(r)}
            for k, l, w, _words, r, s in PROFILES]


@transaction.atomic
def apply(actor, user, entity, key, reason='Job profile'):
    """Grant the profile's roles to the login. Only management (Director / MD / GM) gets every project; everyone else gets the company
    roles with no project — the project manager / admin adds them to project teams. Non-admins can grant only non-privileged roles;
    the privileged rest is returned as pending so the admin can give it."""
    from iam.models import RoleAssignment, TrustedDevice, User
    if key not in BY_KEY: raise DomainError('Choose a job profile', field_errors={'profile': ['Unknown profile']})
    roles = BY_KEY[key][4]
    priv = privileged(roles)
    admin = is_admin(actor, entity.pk)
    granted, pending = [], []
    for code in roles:
        if code in priv and not admin: pending.append(code); continue
        if RoleAssignment.objects.filter(RoleAssignment.active_q(), user=user, role_id=code, entity=entity).exists(): continue
        RoleAssignment.objects.create(user=user, role_id=code, org_id=entity.org_id, entity=entity, all_projects=key in ALL_PROJECT_PROFILES,
                                      valid_from=business_date(), granted_by=actor)
        granted.append(code)
    if set(granted) & priv:
        User.objects.filter(pk=user.pk).update(security_version=F('security_version') + 1, version=F('version') + 1)
        TrustedDevice.objects.filter(user=user).delete()
    audit('iam.job_profile_applied', user, actor=actor, reason=reason, data={'profile': key, 'granted': granted, 'pending': pending},
          object_type='iam.user', object_id=str(user.pk), org_id=entity.org_id)
    return {'profile': key, 'label': BY_KEY[key][1], 'granted': granted, 'pending': pending}
