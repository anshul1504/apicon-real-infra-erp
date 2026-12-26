"""ORG-05 "Who does what" + company progression (setup roadmap) + apply a job profile to a login."""
from django.apps import apps
from django.http import Http404
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.models import LegalEntity
from core.services import DomainError, Forbidden
from . import job_profiles as jp


def _count(label, org, **f):
    m = apps.get_model(label)
    names = {x.name for x in m._meta.get_fields()}
    qs = m._base_manager.all()
    if 'org' in names: qs = qs.filter(org=org)
    elif 'entity' in names: qs = qs.filter(entity__org=org)
    elif 'project' in names: qs = qs.filter(project__org=org)
    return qs.filter(**f).count()


@api_view(['GET'])
def job_profiles(request):
    """Every job profile with what it can do, plus the people it fits (by designation) and whether they already have a login."""
    from hr.models import Employee
    from iam.models import RoleAssignment
    people = {}
    # the list of people (names, codes, designations) is only for admins / HR — an employee sees just the profiles
    see_people = request.user.is_superuser or jp.is_admin(request.user) or RoleAssignment.objects.filter(
        RoleAssignment.active_q(), user=request.user, role_id='HR_ADMIN').exists()
    for e in (Employee.objects.filter(org=request.user.org, status__in=['active', 'notice']).select_related('user').order_by('code') if see_people else []):
        key = jp.suggest(e.designation, e.org_id)
        roles = set(RoleAssignment.objects.filter(RoleAssignment.active_q(), user_id=e.user_id).values_list('role_id', flat=True)) if e.user_id else set()
        need = set(jp.BY_KEY[key][4])
        people.setdefault(key, []).append({'id': str(e.pk), 'code': e.code, 'name': f'{e.first_name} {e.last_name}'.strip(), 'designation': e.designation,
                                           'userId': str(e.user_id) if e.user_id else None, 'hasAccess': bool(e.user_id) and need <= roles,
                                           'missing': sorted(need - roles) if e.user_id else []})
    return Response({'items': [{**p, 'people': people.get(p['key'], [])} for p in jp.catalogue()], 'canApply': jp.is_admin(request.user)})


@api_view(['POST'])
def apply_profile(request, pk):
    from iam.models import User
    u = User.objects.filter(pk=pk, org=request.user.org, is_active=True).first()
    if not u: raise Http404
    if not jp.is_admin(request.user): raise Forbidden('Only an organisation admin can give access.')
    ent = LegalEntity.objects.filter(pk=request.data.get('entityId'), org=request.user.org, is_active=True).first()
    if not ent:
        from hr.models import Employee
        e = Employee.objects.filter(user=u).first()
        ent = e.entity if e else LegalEntity.objects.filter(org=request.user.org, is_active=True).order_by('code').first()
    if not ent: raise DomainError('Add a company first')
    return Response(jp.apply(request.user, u, ent, request.data.get('profile', ''), reason=str(request.data.get('reason') or 'Job profile')))


ROADMAP = [  # key, step, owner profile, data needed (plain words), link
    ('company', 'Company details', 'management', 'GSTIN, PAN, CIN, address, email, phone of every company', '/settings/company'),
    ('employees', 'Employee master', 'hr', 'Name, designation, joining date, mobile, PAN, Aadhaar, bank, documents', '/hr/employees'),
    ('logins', 'Logins & job profiles', 'hr', 'Official email of each person who will use the ERP; job profile decides what they can do', '/settings/access'),
    ('hr_rules', 'Shifts, leave & salary rules', 'hr', 'Office timing, leave quota, holiday list, PF / ESI / PT rules', '/hr/time-setup'),
    ('projects', 'Projects & sites', 'project_incharge', 'Each bridge project: client, contract value, location, sites / piers', '/settings/projects'),
    ('masters', 'Vendors, items & stores', 'purchase', 'Vendor GSTIN & bank, item list with units, store locations', '/vendors/list'),
    ('opening_stock', 'Opening stock', 'stores', 'Quantity and rate of material lying at each store today', '/settings/go-live-data'),
    ('accounts', 'Accounts opening', 'accounts', 'Chart of accounts, bank accounts, opening balances, pending bills', '/accounts/coa'),
    ('resources', 'Labour, machines & assets', 'project_incharge', 'Labour contractors & workers, machines with operators, company assets', '/plant/machines'),
    ('daily', 'Daily work running', 'site_engineer', 'DPR, material requests, purchase orders and bills entered every day', '/projects/dpr'),
]


@api_view(['GET'])
def roadmap(request):
    """Company progression: what data each step needs, who gives it, and how far it has come (live counts)."""
    org = request.user.org
    ents = LegalEntity.objects.filter(org=org, is_active=True)
    from hr.models import Employee
    emp = Employee.objects.filter(org=org, status__in=['active', 'notice'])
    n_emp, n_login = emp.count(), emp.exclude(user=None).count()
    full = [e for e in ents if e.gstin and e.pan and e.address and e.pincode]
    c = lambda label, **f: _count(label, org, **f)
    status = {
        'company': (len(full), ents.count(), f'{len(full)} of {ents.count()} companies complete'),
        'employees': (n_emp, max(n_emp, 1), f'{n_emp} active employees · {emp.filter(basic_monthly__gt=0).count()} with salary'),
        'logins': (n_login, max(n_emp, 1), f'{n_login} of {n_emp} employees can log in'),
        'hr_rules': (sum(bool(x) for x in [c('hr.LeaveType'), c('hr.Shift'), c('hr.Holiday'), c('hr.PayrollConfig', status='approved')]), 4,
                     f"{c('hr.LeaveType')} leave types · {c('hr.Holiday')} holidays · payroll rules {'approved' if c('hr.PayrollConfig', status='approved') else 'pending'}"),
        'projects': (min(c('core.Project'), 1) + min(c('core.Site'), 1), 2, f"{c('core.Project')} projects · {c('core.Site')} sites"),
        'masters': (sum(bool(x) for x in [c('vendors.Vendor'), c('masters.Item'), c('masters.Warehouse')]), 3,
                    f"{c('vendors.Vendor')} vendors · {c('masters.Item')} items · {c('masters.Warehouse')} stores"),
        'opening_stock': (min(c('procurement.StockLot'), 1), 1, f"{c('procurement.StockLot')} stock lots"),
        'accounts': (min(c('masters.Account'), 1), 1, f"{c('masters.Account')} ledger accounts"),
        'resources': (sum(bool(x) for x in [c('labour.LabourWorker'), c('plant.Machine'), c('assets.Asset')]), 3,
                      f"{c('labour.LabourWorker')} workers · {c('plant.Machine')} machines · {c('assets.Asset')} assets"),
        'daily': (sum(bool(x) for x in [c('projects.Dpr'), c('procurement.MaterialRequest'), c('procurement.PurchaseOrder')]), 3,
                  f"{c('projects.Dpr')} DPRs · {c('procurement.MaterialRequest')} material requests · {c('procurement.PurchaseOrder')} POs"),
    }
    steps = []
    for key, title, owner, data, link in ROADMAP:
        done, total, text = status[key]
        steps.append({'key': key, 'title': title, 'owner': jp.BY_KEY[owner][1], 'ownerKey': owner, 'data': data, 'link': link,
                      'done': done, 'total': total, 'percent': round(100 * min(done, total) / total) if total else 0, 'status': text})
    first = next((s for s in steps if s['percent'] < 100), None)
    return Response({'steps': steps, 'next': first['key'] if first else None,
                     'percent': round(sum(s['percent'] for s in steps) / len(steps))})


# ---- ⭐ ORG-07 roles by designation ------------------------------------------------------------------------------------
def _by_designation(org):
    from collections import defaultdict
    from hr.models import Employee
    from iam.models import DesignationProfile, RoleAssignment
    over = dict(DesignationProfile.objects.filter(org=org).values_list('designation', 'profile'))
    groups = defaultdict(list)
    for e in Employee.objects.filter(org=org, status__in=['active', 'notice']).select_related('user', 'entity').order_by('code'):
        groups[jp.norm(e.designation)].append(e)
    rows = []
    for d, emps in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        key = over.get(d) if over.get(d) in jp.BY_KEY else jp.auto(emps[0].designation)
        need = set(jp.BY_KEY[key][4])
        logins = [e for e in emps if e.user_id]
        missing = [e for e in logins if not need <= set(RoleAssignment.objects.filter(RoleAssignment.active_q(), user_id=e.user_id).values_list('role_id', flat=True))]
        rows.append({'designation': emps[0].designation.strip(), 'key': d, 'count': len(emps), 'withLogin': len(logins), 'needAccess': len(missing),
                     'noLogin': len(emps) - len(logins), 'profile': key, 'auto': jp.auto(emps[0].designation), 'overridden': d in over,
                     'label': jp.BY_KEY[key][1], 'roles': jp.BY_KEY[key][4],
                     'people': [{'id': str(e.pk), 'code': e.code, 'name': e.name, 'hasLogin': bool(e.user_id), 'ready': bool(e.user_id) and e not in missing} for e in emps]})
    return rows, groups, over


@api_view(['GET', 'POST'])
def designation_roles(request):
    """GET: every designation in HR with its job profile (admin's choice or the suggestion), how many have a login and still miss roles.
    POST {designation, profile}: an admin sets the profile for that designation ('' = back to the suggestion)."""
    from iam.models import DesignationProfile, RoleAssignment
    see = request.user.is_superuser or jp.is_admin(request.user) or RoleAssignment.objects.filter(RoleAssignment.active_q(), user=request.user, role_id='HR_ADMIN').exists()
    if not see: raise Forbidden('Only HR or an admin can see this')
    if request.method == 'POST':
        if not jp.is_admin(request.user): raise Forbidden('Only an organisation admin can change roles by designation')
        d, p = jp.norm(request.data.get('designation')), str(request.data.get('profile') or '')
        if not d: raise DomainError('Choose a designation', field_errors={'designation': ['Required']})
        if p and p not in jp.BY_KEY: raise DomainError('Choose a job profile', field_errors={'profile': ['Unknown']})
        if p: DesignationProfile.objects.update_or_create(org=request.user.org, designation=d, defaults={'profile': p, 'updated_by': request.user})
        else: DesignationProfile.objects.filter(org=request.user.org, designation=d).delete()
        from core.services import audit
        audit('iam.designation_profile', actor=request.user, org_id=request.user.org_id, object_type='iam.designation', object_id=d[:60], data={'designation': d, 'profile': p or 'suggested'})
    rows, _g, _o = _by_designation(request.user.org)
    return Response({'items': rows, 'profiles': [{'value': k, 'label': l, 'roles': r} for k, l, _w, _words, r, _s in jp.PROFILES], 'canEdit': jp.is_admin(request.user)})


@api_view(['POST'])
def designation_roles_apply(request):
    """Give every employee who has a login the roles of their designation's profile ({designation} for one, else all). Adds roles only —
    roles given by hand stay. Employees without a login get the same profile when HR creates their login."""
    if not jp.is_admin(request.user): raise Forbidden('Only an organisation admin can give access')
    rows, groups, _o = _by_designation(request.user.org)
    only = jp.norm(request.data.get('designation')) if request.data.get('designation') else None
    done, people, pending = 0, 0, set()
    for r in rows:
        if only and r['key'] != only: continue
        for e in groups[r['key']]:
            if not e.user_id or not e.user.is_active: continue
            res = jp.apply(request.user, e.user, e.entity, r['profile'], reason=f"Roles by designation: {r['designation']}")
            people += 1; done += len(res['granted']); pending |= set(res['pending'])
    return Response({'people': people, 'rolesGiven': done, 'pending': sorted(pending)})
