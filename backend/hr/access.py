"""HR record access on top of the shared RBAC resolver.

Adds the SELF scope (the signed-in employee's own records) and assignment access (an interviewer sees only candidates they
are assigned to interview). Field sections: roster (any viewer) · personal (`view_personal` or self) · pay (`view_pay` or self).
"""
from django.db.models import Q

from core.services import Forbidden
from iam.models import RoleGrant

# resource → path from the record to the employee's login user
SELF_PATH = {'employee': 'user', 'employee_change': 'employee__user', 'employee_document': 'employee__user',
             'employee_transfer': 'employee__user', 'employee_separation': 'employee__user', 'attendance': 'employee__user',
             'attendance_regularization': 'employee__user', 'leave_request': 'employee__user', 'overtime': 'employee__user',
             'employee_loan': 'employee__user', 'loan_revision': 'employee__user', 'expense_claim': 'employee__user', 'parking_allocation': 'employee__user'}


def _self_entities(authz, resource, action):
    out = set()
    for g in authz.grantables:
        grant = authz.grants.get((g.role, resource, action))
        if grant and grant.scope == RoleGrant.Scope.SELF: out.add(g.entity_id)
    return out


def self_user(obj, resource):
    path = SELF_PATH.get(resource)
    if not path: return None
    cur = obj
    for part in path.split('__'):
        cur = getattr(cur, part, None) if cur is not None else None
        if cur is None: return None
    return cur


def visible_q(authz, resource, action='view'):
    q = authz.scope_q(resource, action)
    eids = _self_entities(authz, resource, action)
    if eids and resource in SELF_PATH:
        q |= Q(entity_id__in=eids, **{SELF_PATH[resource]: authz.user})
    if resource == 'candidate' and action in ('view', 'list'):
        q |= Q(rounds__interviewer=authz.user)
    return q


def can(authz, resource, action, obj):
    if authz.can(resource, action, obj).allowed: return True
    if resource in SELF_PATH and str(obj.entity_id) in {str(e) for e in _self_entities(authz, resource, action)}:
        u = self_user(obj, resource)
        if u is not None and u.pk == authz.user.pk: return True
    return False


def need(authz, obj, action):
    if not can(authz, obj.RESOURCE, action, obj): raise Forbidden('Not permitted for this record')


def is_self(authz, emp): return bool(emp.user_id) and emp.user_id == authz.user.pk


def sections(authz, emp):
    """Which employee field sections the caller may read."""
    own = is_self(authz, emp)
    return {'roster': True,
            'personal': own or authz.can('employee', 'view_personal', emp).allowed,
            'pay': own or authz.can('employee', 'view_pay', emp).allowed}


HR_WIDE = ('view_personal', 'view_pay', 'edit_draft', 'approve')


def hr_wide_q(authz):
    """Employees the caller handles as HR / payroll (personal, pay, edit or approve rights) — not just a roster grant."""
    q = Q(pk__in=[])
    for a in HR_WIDE: q |= authz.scope_q('employee', a)
    return q


def is_hr_for(authz, emp):
    return any(authz.can('employee', a, emp).allowed for a in HR_WIDE)


def employee_q(authz):
    """Who a caller may see in the employee master. HR / payroll: their whole scope. Everyone else (site engineer, PM,
    line manager, management roster): own record + the people reporting to them (direct or indirect) — never the
    whole company's HR list."""
    from hr.models import Employee
    from hr.workreport_api import team_ids
    mine = Q(user=authz.user) | Q(pk__in=team_ids(authz.user))
    projects = [p for p in Employee.objects.filter(user=authz.user, status__in=['active', 'notice'], project_id__isnull=False).values_list('project_id', flat=True)]
    if projects: mine |= Q(project_id__in=projects, status__in=['active', 'notice'])  # colleagues on my own project
    return visible_q(authz, 'employee') & (hr_wide_q(authz) | mine)
