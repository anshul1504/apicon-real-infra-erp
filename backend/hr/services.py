"""HR-01 / 02 / 04 / 14 services.

Lock order: employee → change / separation / transfer / document; vacancy → candidate.
Dated effects (changes, transfers, separations) are approved ahead and applied by `apply_due` on their effective date
(daily task + lazily on HR reads). Login access follows the assignment dates on RoleAssignment, so it closes or moves at the
effective date without waiting for the job.
"""
import hashlib
import hmac
import re
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.services import DomainError, Forbidden, audit, bump, business_date, check_version, emit, next_document_no
from iam.models import RoleAssignment, User
from workflow import engine
from . import access as acc
from .models import (Employee, EmployeeAssignment, EmployeeChange, Separation, EmployeeDocument, Transfer, Vacancy, Candidate, InterviewRound,
                     EMPLOYMENT_TYPES, DEPARTMENTS, GRADES, GENDERS, EXIT_TYPES, CHANGE_KINDS, CHANGE_FIELDS, DOC_TYPES, STAGES, SOURCES,
                     ROUND_RESULTS, ROUND_MODES)

Z = Decimal('0')
EDITABLE = ('draft', 'returned', 'rejected')
OPEN_TRANSFER = ('draft', 'returned', 'in_review', 'approved')
PF_CEILING = Decimal('15000')


def r2(v): return Decimal(v or 0).quantize(Decimal('0.01'))
def s(v): return f'{Decimal(v).quantize(Decimal("0.01"))}' if v is not None else None
def who(u): return (u.get_full_name() or u.username) if u else None
def bad(msg, field, code='VALIDATION', status=422): return DomainError(msg, code=code, status=status, field_errors={field: [msg]})


# ---- identity validation (Indian statutory formats) ----------------------------------------------------------------------
PAN_RE = re.compile(r'^[A-Z]{5}[0-9]{4}[A-Z]$')
IFSC_RE = re.compile(r'^[A-Z]{4}0[A-Z0-9]{6}$')
MOBILE_RE = re.compile(r'^[6-9][0-9]{9}$')
_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
      [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1], [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
      [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
      [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1], [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def verhoeff_ok(num):
    c = 0
    for i, ch in enumerate(reversed(num)): c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def aadhaar_hash(digits): return hmac.new(settings.SECRET_KEY.encode(), f'aadhaar:{digits}'.encode(), hashlib.sha256).hexdigest()


def take_aadhaar(emp, raw):
    """UIDAI: keep only the last 4 digits + keyed hash (duplicate check); the full number is never stored."""
    if raw is None: return
    digits = re.sub(r'\D', '', str(raw))
    if not digits:
        emp.aadhaar_last4 = emp.aadhaar_hash = ''
        return
    if len(digits) != 12 or digits[0] in '01' or not verhoeff_ok(digits): raise bad('Enter a valid 12-digit Aadhaar number', 'aadhaar')
    emp.aadhaar_last4, emp.aadhaar_hash = digits[-4:], aadhaar_hash(digits)


def mask_aadhaar(last4): return f'XXXX XXXX {last4}' if last4 else ''
def mask_tail(v, keep=4): return ('X' * max(len(v) - keep, 0) + v[-keep:]) if v else ''


def check_identity(e):
    e.pan = (e.pan or '').strip().upper()
    e.ifsc = (e.ifsc or '').strip().upper()
    if e.pan and not PAN_RE.match(e.pan): raise bad('PAN must look like ABCDE1234F', 'pan')
    if e.ifsc and not IFSC_RE.match(e.ifsc): raise bad('IFSC must look like SBIN0001234', 'ifsc')
    if e.mobile and not MOBILE_RE.match(e.mobile): raise bad('Enter a 10-digit Indian mobile number', 'mobile')
    if e.qualification_year and not 1950 <= e.qualification_year <= business_date().year + 1: raise bad('Enter a valid year of passing', 'qualificationYear')
    if e.emergency_phone and not MOBILE_RE.match(e.emergency_phone): raise bad('Enter a 10-digit Indian mobile number', 'emergencyPhone')
    if e.uan and not re.fullmatch(r'\d{12}', e.uan): raise bad('UAN is 12 digits', 'uan')
    if e.esic_no and not re.fullmatch(r'\d{10}|\d{17}', e.esic_no): raise bad('ESIC IP number is 10 or 17 digits', 'esicNo')
    if e.bank_account and not re.fullmatch(r'\d{9,18}', e.bank_account): raise bad('Bank account is 9–18 digits', 'bankAccount')


# ---- shared flow (self-aware) -------------------------------------------------------------------------------------------
def stamp(obj, user, action, note='', data=None):
    obj.save()
    bump(obj, user)
    audit(f'{obj.RESOURCE}.{action}', obj, actor=user, reason=note, data=data or {})
    emit(f'{obj.RESOURCE}.{action}', f'{obj.RESOURCE}:{obj.pk}:{obj.version}:{action}',
         {'id': str(obj.pk), 'entityId': str(obj.entity_id), 'projectId': str(obj.project_id) if obj.project_id else None, **(data or {})})
    return obj


def flow(user, authz, obj, action, note='', on_submit=None, on_approve=None, on_close=None, pre_approve=None, amount=None):
    if action == 'submit' and obj.status in EDITABLE:
        acc.need(authz, obj, 'submit')
        if obj.created_by_id != user.pk and not acc.can(authz, obj.RESOURCE, 'approve', obj): raise Forbidden('Only the maker can submit this draft')
        if on_submit: on_submit(obj)
        engine.submit(obj, user, amount=amount(obj) if callable(amount) else amount)
        obj.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and obj.status == 'in_review':
        if action != 'approve' and not (note or '').strip(): raise DomainError('Record the reason', field_errors={'note': ['Required']})
        if action == 'approve' and pre_approve: pre_approve(obj)
        outcome = engine.decide(obj, user, action, note, authz=authz)
        if outcome == 'approved':
            obj.approved_at = timezone.now()
            obj.status = 'approved'
            if on_approve: on_approve(obj)
        elif outcome in ('returned', 'rejected'):
            obj.status = outcome
            if on_close: on_close(obj, outcome)
    elif action == 'cancel' and obj.status in EDITABLE:
        acc.need(authz, obj, 'edit_draft')
        if obj.created_by_id != user.pk: raise Forbidden('Only the maker can cancel this draft')
        if not (note or '').strip(): raise DomainError('Record the cancellation reason', field_errors={'note': ['Required']})
        engine.cancel(obj)
        obj.status = 'cancelled'
        if on_close: on_close(obj, 'cancelled')
    else:
        raise DomainError(f'Cannot {action} a {obj.status.replace("_", " ")} record', code='INVALID_TRANSITION', status=409)
    return stamp(obj, user, action, note)


def transitions(obj, authz, user):
    out = []
    if obj.status in EDITABLE and obj.created_by_id == user.pk and acc.can(authz, obj.RESOURCE, 'submit', obj): out += ['submit', 'cancel']
    if obj.status == 'in_review' and engine.eligible_task(obj, user, authz)[0]: out += ['approve', 'return', 'reject']
    return out


def can_edit(obj, authz, user):
    return obj.status in EDITABLE and obj.created_by_id == user.pk and acc.can(authz, obj.RESOURCE, 'edit_draft', obj)


def editable(user, authz, obj, version):
    acc.need(authz, obj, 'edit_draft')
    check_version(obj, version)
    if obj.status not in EDITABLE: raise DomainError('Only drafts can be edited', code='INVALID_TRANSITION', status=409)
    if obj.created_by_id != user.pk: raise Forbidden('Only the maker can edit this draft')


def check_place(obj, project='project', site='site'):
    p, st = getattr(obj, project), getattr(obj, site)
    if st and (not p or st.project_id != p.pk): raise bad('Site does not belong to the chosen project', f'{site}Id')
    if p:
        if p.entity_id != obj.entity_id: raise bad('Project belongs to another company', f'{project}Id')
        if p.status == 'closed': raise DomainError('This project is closed', code='PROJECT_CLOSED', status=409)


def _save_unique(obj, msgs):
    try:
        with transaction.atomic(): obj.save()
    except IntegrityError as e:
        for name, (msg, field) in msgs.items():
            if name in str(e): raise bad(msg, field, 'DUPLICATE', 409)
        raise


def lock(obj): return type(obj).objects.select_for_update().get(pk=obj.pk)


def entity_employee(entity_id, pk, field, statuses=('active', 'notice')):
    if not pk: return None
    e = Employee.objects.filter(pk=pk, entity_id=entity_id, status__in=statuses).first()
    if not e: raise bad('Choose an active employee of this company', field)
    return e


# ---- HR-01 employee master -----------------------------------------------------------------------------------------------
TEXT = ['code', 'first_name', 'last_name', 'designation', 'work_location', 'mobile', 'official_email', 'personal_email', 'father_name', 'address',
        'emergency_name', 'emergency_phone', 'emergency_relation', 'qualification', 'pan', 'uan', 'esic_no', 'bank_name', 'bank_account', 'ifsc', 'notes', 'blood_group', 'marital_status']
FIELDS = TEXT + ['qualification_year', 'department', 'grade', 'employment_type', 'date_of_joining', 'probation_end', 'contract_end', 'supervisor', 'date_of_birth', 'gender',
                 'ctc_annual', 'basic_monthly', 'hra_monthly', 'conveyance_monthly', 'special_monthly', 'other_monthly', 'pf_applicable', 'pf_wage_ceiling',
                 'esi_applicable', 'project', 'site', 'user']
MONEY = ['ctc_annual', 'basic_monthly', 'hra_monthly', 'conveyance_monthly', 'special_monthly', 'other_monthly']


def _employee_fields(e, d):
    for k in FIELDS:
        if k in d:
            v = d[k]
            if k in TEXT: v = (v or '').strip()
            if k in MONEY: v = r2(v)
            setattr(e, k, v)
    if 'aadhaar' in d: take_aadhaar(e, d['aadhaar'])
    if not e.first_name: raise bad('Enter the first name', 'firstName')
    if not e.designation: raise bad('Enter the designation', 'designation')
    if e.department not in DEPARTMENTS: raise bad('Choose a department', 'department')
    if e.grade and e.grade not in GRADES: raise bad('Choose a grade', 'grade')
    if e.employment_type not in EMPLOYMENT_TYPES: raise bad('Choose an employment type', 'employmentType')
    if e.gender and e.gender not in GENDERS: raise bad('Choose a gender', 'gender')
    if not e.date_of_joining: raise bad('Enter the date of joining', 'dateOfJoining')
    if e.date_of_birth:
        age = (e.date_of_joining - e.date_of_birth).days / 365.25
        if age < 18: raise bad('Employee must be at least 18 on the joining date (bridge sites are hazardous work)', 'dateOfBirth')
    if e.probation_end and e.probation_end < e.date_of_joining: raise bad('Probation cannot end before joining', 'probationEnd')
    if e.employment_type in ('contract', 'fixed_term') and not e.contract_end: raise bad('Enter the contract end date', 'contractEnd')
    if e.contract_end and e.contract_end < e.date_of_joining: raise bad('Contract cannot end before joining', 'contractEnd')
    if e.supervisor_id:
        if e.supervisor.entity_id != e.entity_id or e.supervisor.status not in ('active', 'notice'): raise bad('Supervisor must be an active employee', 'supervisorId')
        cur, seen = e.supervisor, set()
        while cur:
            if e.pk and cur.pk == e.pk: raise bad('This creates a reporting loop', 'supervisorId')
            if cur.pk in seen: break
            seen.add(cur.pk)
            cur = cur.supervisor
    for k in MONEY:
        if getattr(e, k) < 0: raise bad('Amounts cannot be negative', k)
    check_identity(e)
    check_place(e)


def _employee_ready(e):
    _employee_fields(e, {})
    if e.basic_monthly <= 0: raise bad('Enter the monthly basic pay before activation', 'basicMonthly')
    if e.pf_applicable and not e.uan and e.date_of_joining < business_date() - timedelta(days=30):
        raise bad('UAN is required for PF members after the first month', 'uan')
    if e.user_id:
        other = Employee.objects.filter(user_id=e.user_id).exclude(pk=e.pk).exclude(status__in=['cancelled', 'rejected', 'separated']).first()
        if other: raise bad(f'This login is already linked to {other.code}', 'userId', 'DUPLICATE', 409)


UNIQUE = {'unique_employee_code': ('Employee ID already used', 'code'), 'unique_employee_aadhaar': ('This Aadhaar is already on another employee', 'aadhaar'),
          'unique_employee_pan': ('This PAN is already on another employee', 'pan'), 'one_employee_per_login': ('This login is already linked to another employee', 'userId')}


@transaction.atomic
def employee_create(user, authz, entity, d, candidate=None):
    e = Employee(org=entity.org, entity=entity, created_by=user, updated_by=user, effective_date=business_date(), source_candidate=candidate)
    for k in ('project', 'site'):
        if d.get(k): setattr(e, k, d[k])
    acc.need(authz, e, 'create_draft')
    _employee_fields(e, d)
    e.document_no = next_document_no(entity, e.DOC_TYPE)
    if not e.code: e.code = next_employee_code(entity.org)
    _save_unique(e, UNIQUE)
    return stamp(e, user, 'create')


def next_employee_code(org):
    """Org-wide 5-digit employee ID (10001, 10002 …): next after the highest numeric ID across every company, never reused."""
    type(org).objects.select_for_update().filter(pk=org.pk).first()  # serialise concurrent creates
    top = max((int(c) for c in Employee.objects.filter(org=org, code__regex=r'^[0-9]{5,}$').values_list('code', flat=True)), default=10000)
    return str(top + 1)


@transaction.atomic
def employee_update(user, authz, e, version, d):
    e = lock(e)
    editable(user, authz, e, version)
    _employee_fields(e, d)
    _save_unique(e, UNIQUE)
    return stamp(e, user, 'update')


PERSONAL_FIELDS = {'personal_email', 'date_of_birth', 'gender', 'marital_status', 'blood_group', 'father_name', 'address', 'emergency_name', 'emergency_phone', 'emergency_relation', 'qualification', 'qualification_year', 'pan', 'aadhaar'}
PAY_FIELDS = {'uan', 'esic_no', 'bank_name', 'bank_account', 'ifsc', 'pf_applicable', 'pf_wage_ceiling', 'esi_applicable', *MONEY}
SENSITIVE = {'pan', 'aadhaar', 'bank_account', 'ifsc', 'uan', 'esic_no', *MONEY}


def can_correct(authz, e):
    return e.status in ('active', 'notice', 'separated') and acc.can(authz, 'employee', 'approve', e)


@transaction.atomic
def employee_correct(user, authz, e, version, d, reason=''):
    """HR admin corrects the master record of a current (or separated) employee in place — data-entry fixes such as a joining
    date, name spelling or bank details. Placement moves stay with transfers; only changed field names are audited for
    identity / pay fields, never their values."""
    e = lock(e)
    check_version(e, version)
    if not can_correct(authz, e): raise Forbidden('Only HR admin can correct employee details')
    for k in ('project', 'site', 'user', 'code'): d.pop(k, None)
    sec = acc.sections(authz, e)
    if not sec['personal'] and PERSONAL_FIELDS & set(d): raise Forbidden('You cannot edit personal details of this employee')
    if not sec['pay'] and PAY_FIELDS & set(d): raise Forbidden('You cannot edit pay details of this employee')
    before = {k: getattr(e, k) for k in FIELDS if k in d}
    old_aadhaar = e.aadhaar_hash
    _employee_fields(e, d)
    _save_unique(e, UNIQUE)
    changed = {k: (None if k in SENSITIVE else [str(v), str(getattr(e, k))]) for k, v in before.items() if v != getattr(e, k)}
    if e.aadhaar_hash != old_aadhaar: changed['aadhaar'] = None
    if not changed: return e
    return stamp(e, user, 'correct', note=(reason or '').strip()[:500], data={'fields': changed})


def _grant_self_service(e, user, on):
    """Activation gives the linked login the employee self-service role (from the joining date)."""
    if not e.user_id: return
    if RoleAssignment.objects.filter(user_id=e.user_id, role_id='EMPLOYEE_SELF', entity=e.entity, is_revoked=False).filter(RoleAssignment.active_q(on)).exists(): return
    RoleAssignment.objects.create(user_id=e.user_id, role_id='EMPLOYEE_SELF', org=e.org, entity=e.entity, all_projects=False,
                                  valid_from=min(on, e.date_of_joining), granted_by=user)


@transaction.atomic
def employee_transition(user, authz, e, version, action, note):
    e = lock(e)
    check_version(e, version)

    def activate(o):
        o.status = 'active'
        EmployeeAssignment.objects.create(employee=o, project=o.project, site=o.site, department=o.department, supervisor=o.supervisor,
                                          valid_from=o.date_of_joining, source=o.document_no)
        _grant_self_service(o, user, business_date())
    flow(user, authz, e, action, note, on_submit=_employee_ready, on_approve=activate, pre_approve=_employee_ready)
    return e


@transaction.atomic
def employee_link_user(user, authz, e, version, user_id):
    e = lock(e)
    acc.need(authz, e, 'link_user')
    check_version(e, version)
    if e.status not in ('active', 'notice'): raise DomainError('Link a login only to an active employee', code='INVALID_TRANSITION', status=409)
    u = User.objects.filter(pk=user_id, org_id=e.org_id, is_active=True, party_id__isnull=True).first() if user_id else None
    if user_id and not u: raise bad('Choose an active internal login', 'userId')
    if u:
        other = Employee.objects.filter(user=u).exclude(pk=e.pk).exclude(status__in=['cancelled', 'rejected', 'separated']).first()
        if other: raise bad(f'This login is already linked to {other.code}', 'userId', 'DUPLICATE', 409)
    old = e.user_id
    e.user = u
    _save_unique(e, UNIQUE)
    _grant_self_service(e, user, business_date())
    return stamp(e, user, 'link_user', data={'from': str(old or ''), 'to': str(u.pk) if u else ''})


# ---- effective-dated changes -------------------------------------------------------------------------------------------
def _coerce(e, field, v):
    f = Employee._meta.get_field(field)
    if field == 'supervisor':
        sup = entity_employee(e.entity_id, v, 'changes')
        if sup and sup.pk == e.pk: raise bad('An employee cannot report to themself', 'changes')
        return str(sup.pk) if sup else None
    if f.get_internal_type() == 'DecimalField':
        try: v = r2(v)
        except Exception: raise bad(f'{field} must be a number', 'changes')
        if v < 0: raise bad('Amounts cannot be negative', 'changes')
        return str(v)
    if f.get_internal_type() == 'BooleanField': return bool(v)
    if f.get_internal_type() == 'DateField': return str(v) if v else None
    return (str(v) if v is not None else '').strip()


def _change_validate(c):
    e = c.employee
    if c.kind not in CHANGE_KINDS: raise bad('Choose what is changing', 'kind')
    allowed = CHANGE_FIELDS[c.kind]
    if not c.changes: raise bad('Enter at least one new value', 'changes')
    clean = {}
    for k, v in c.changes.items():
        if k not in allowed: raise bad(f'{k} cannot be changed under {c.kind}', 'changes')
        clean[k] = _coerce(e, k, v)
    c.changes = clean
    probe = Employee.objects.get(pk=e.pk)
    for k, v in clean.items():
        setattr(probe, k if k != 'supervisor' else 'supervisor_id', v)
    if c.kind == 'designation' and not clean.get('designation'): raise bad('Enter the new designation', 'changes')
    if c.kind == 'department' and clean.get('department') not in DEPARTMENTS: raise bad('Choose a department', 'changes')
    if c.kind == 'grade' and clean.get('grade') not in GRADES: raise bad('Choose a grade', 'changes')
    if c.kind == 'employment' and clean.get('employment_type') and clean['employment_type'] not in EMPLOYMENT_TYPES: raise bad('Choose an employment type', 'changes')
    check_identity(probe)
    if not (c.reason or '').strip(): raise bad('Record the reason', 'reason')
    if not c.effective_date: raise bad('Enter the effective date', 'effectiveDate')
    if c.effective_date < e.date_of_joining: raise bad('Effective date is before joining', 'effectiveDate')
    if c.kind == 'pay' and c.effective_date < business_date().replace(day=1) - timedelta(days=62):
        raise bad('Pay changes can be back-dated at most two months (arrears go through payroll)', 'effectiveDate')


@transaction.atomic
def change_create(user, authz, e, d):
    if e.status not in ('active', 'notice'): raise DomainError('Changes apply only to active employees', code='INVALID_TRANSITION', status=409)
    c = EmployeeChange(org=e.org, entity=e.entity, project=e.project, site=e.site, employee=e, created_by=user, updated_by=user,
                       kind=d.get('kind') or '', changes=d.get('changes') or {}, reason=(d.get('reason') or '').strip(), effective_date=d.get('effective_date'))
    acc.need(authz, c, 'create_draft')
    if acc.is_self(authz, e) and not authz.can('employee_change', 'create_draft', c).allowed and c.kind not in ('personal', 'bank'):
        raise Forbidden('Employees can request only personal-detail and bank changes')
    _change_validate(c)
    c.document_no = next_document_no(e.entity, c.DOC_TYPE)
    c.save()
    return stamp(c, user, 'create', data={'employee': str(e.pk), 'kind': c.kind})


@transaction.atomic
def change_update(user, authz, c, version, d):
    c = lock(c)
    editable(user, authz, c, version)
    for k in ('kind', 'changes', 'reason', 'effective_date'):
        if k in d: setattr(c, k, d[k])
    _change_validate(c)
    return stamp(c, user, 'update')


def _apply_change(c, user):
    e = Employee.objects.select_for_update().get(pk=c.employee_id)
    prev = {}
    for k, v in c.changes.items():
        if k == 'supervisor':
            prev[k] = str(e.supervisor_id) if e.supervisor_id else None
            e.supervisor_id = v
        else:
            cur = getattr(e, k)
            prev[k] = str(cur) if cur is not None and not isinstance(cur, bool) else cur
            setattr(e, k, Decimal(v) if Employee._meta.get_field(k).get_internal_type() == 'DecimalField' else v)
    e.save()
    if c.kind in ('department', 'supervisor'): _reassign(e, c.effective_date, c.document_no)
    bump(e, user)
    c.previous, c.applied_at, c.status = prev, timezone.now(), 'applied'
    c.save(update_fields=['previous', 'applied_at', 'status'])
    audit('employee.change_applied', e, actor=user, data={'change': c.document_no, 'kind': c.kind, 'from': prev, 'to': c.changes})


def _reassign(e, on, source, project=None, site=None, move=False):
    """Close the open assignment the day before `on` and open the current one — history keeps the earlier attribution."""
    cur = e.assignments.filter(valid_to__isnull=True).first()
    if cur:
        if cur.valid_from >= on: cur.delete()
        else:
            cur.valid_to = on - timedelta(days=1)
            cur.save(update_fields=['valid_to'])
    EmployeeAssignment.objects.create(employee=e, project=project if move else e.project, site=site if move else e.site, department=e.department,
                                      supervisor=e.supervisor, valid_from=on, source=source)


@transaction.atomic
def change_transition(user, authz, c, version, action, note):
    c = lock(c)
    check_version(c, version)

    def approve(o):
        if o.effective_date <= business_date(): _apply_change(o, user)
    flow(user, authz, c, action, note, on_submit=_change_validate, on_approve=approve, pre_approve=_change_validate)
    return c


# ---- HR-01 offboarding -------------------------------------------------------------------------------------------------
def open_custody(e):
    if not e.user_id: return []
    from assets.models import AssetIssue, OPEN_CUSTODY
    return list(AssetIssue.objects.filter(recipient_id=e.user_id, status__in=OPEN_CUSTODY).select_related('asset'))


def _separation_validate(x):
    e = x.employee
    if x.exit_type not in EXIT_TYPES: raise bad('Choose the exit type', 'exitType')
    if not x.effective_date: raise bad('Enter the last working day', 'effectiveDate')
    if x.effective_date < e.date_of_joining: raise bad('Last working day is before joining', 'effectiveDate')
    if not (x.reason or '').strip(): raise bad('Record the reason', 'reason')
    if x.exit_type == 'resignation':
        if not x.resignation_date: raise bad('Enter the resignation date', 'resignationDate')
        if x.effective_date < x.resignation_date: raise bad('Last working day cannot be before resignation', 'effectiveDate')
        served = (x.effective_date - x.resignation_date).days
        x.notice_shortfall_days = max(x.notice_days_required - served, 0)
    else:
        x.notice_shortfall_days = 0


def _separation_ready(x):
    _separation_validate(x)
    items = open_custody(x.employee)
    if items:
        raise DomainError(f'Company assets still with {x.employee.name}: ' + ', '.join(f'{i.asset.tag} ({i.document_no})' for i in items[:5]) +
                          ' — return them before approving the exit', code='ASSETS_NOT_RETURNED', status=409)


@transaction.atomic
def separation_create(user, authz, e, d):
    if e.status != 'active': raise DomainError('Only an active employee can be offboarded', code='INVALID_TRANSITION', status=409)
    x = Separation(org=e.org, entity=e.entity, project=e.project, site=e.site, employee=e, created_by=user, updated_by=user,
                   exit_type=d.get('exit_type') or '', resignation_date=d.get('resignation_date'), effective_date=d.get('effective_date'),
                   notice_days_required=d.get('notice_days_required') or 30, reason=(d.get('reason') or '').strip(),
                   rehire_eligible=d.get('rehire_eligible', True), clearance=d.get('clearance') or {})
    acc.need(authz, x, 'create_draft')
    if acc.is_self(authz, e) and not authz.can('employee_separation', 'create_draft', x).allowed and x.exit_type != 'resignation':
        raise Forbidden('Employees can submit only a resignation')
    _separation_validate(x)
    x.document_no = next_document_no(e.entity, x.DOC_TYPE)
    try:
        with transaction.atomic(): x.save()
    except IntegrityError: raise DomainError(f'{e.code} already has an open exit', code='DUPLICATE', status=409)
    return stamp(x, user, 'create', data={'employee': str(e.pk)})


@transaction.atomic
def separation_update(user, authz, x, version, d):
    x = lock(x)
    editable(user, authz, x, version)
    for k in ('exit_type', 'resignation_date', 'effective_date', 'notice_days_required', 'reason', 'rehire_eligible', 'clearance'):
        if k in d: setattr(x, k, d[k])
    _separation_validate(x)
    return stamp(x, user, 'update')


def _close_access(e, lwd, user, source):
    """Login access ends after the last working day (RoleAssignment valid_to) — Authz honours it at the effective date."""
    if not e.user_id: return 0
    n = 0
    for a in RoleAssignment.objects.filter(user_id=e.user_id, entity=e.entity, is_revoked=False).filter(RoleAssignment.active_q(business_date()) | RoleAssignment.active_q(lwd)):
        if a.valid_to is None or a.valid_to > lwd:
            a.valid_to = lwd
            a.version += 1
            a.save(update_fields=['valid_to', 'version'])
            n += 1
    for a in RoleAssignment.objects.filter(user_id=e.user_id, entity=e.entity, is_revoked=False, valid_from__gt=lwd):
        a.is_revoked = True
        a.save(update_fields=['is_revoked'])
    audit('employee.access_closed', e, actor=user, data={'lastDay': str(lwd), 'source': source, 'assignments': n})
    return n


@transaction.atomic
def separation_transition(user, authz, x, version, action, note):
    x = lock(x)
    check_version(x, version)

    def approve(o):
        e = Employee.objects.select_for_update().get(pk=o.employee_id)
        e.exit_type, e.exit_date, e.exit_reason = o.exit_type, o.effective_date, o.reason
        e.exit_approved_by, e.exit_approved_at = user, timezone.now()
        if e.status == 'active': e.status = 'notice'
        e.save()
        bump(e, user)
        _close_access(e, o.effective_date, user, o.document_no)
        if o.effective_date < business_date(): _apply_separation(o, user)
    flow(user, authz, x, action, note, on_submit=_separation_ready, on_approve=approve, pre_approve=_separation_ready)
    return x


def _apply_separation(x, user):
    e = Employee.objects.select_for_update().get(pk=x.employee_id)
    e.status, e.separated_at = 'separated', timezone.now()
    e.save(update_fields=['status', 'separated_at', 'updated_at'])
    cur = e.assignments.filter(valid_to__isnull=True).first()
    if cur:
        cur.valid_to = max(x.effective_date, cur.valid_from)
        cur.save(update_fields=['valid_to'])
    after = max(business_date(), x.effective_date + timedelta(days=1))
    if e.user_id and not RoleAssignment.objects.filter(user_id=e.user_id, is_revoked=False).filter(RoleAssignment.active_q(after)).exists():
        User.objects.filter(pk=e.user_id).update(is_active=False)
    x.status, x.applied_at = 'completed', timezone.now()
    x.save(update_fields=['status', 'applied_at'])
    audit('employee.separated', e, actor=user, data={'separation': x.document_no, 'lastDay': str(x.effective_date)})
    emit('employee.separated', f'employee:{e.pk}:separated', {'id': str(e.pk), 'entityId': str(e.entity_id), 'lastDay': str(x.effective_date)})


# ---- HR-04 transfers ---------------------------------------------------------------------------------------------------
def _transfer_validate(t):
    e = t.employee
    if t.kind not in ('transfer', 'deputation'): raise bad('Choose transfer or deputation', 'kind')
    if not t.effective_date: raise bad('Enter the effective date', 'effectiveDate')
    if t.to_department not in DEPARTMENTS: raise bad('Choose the receiving department', 'toDepartment')
    check_place(t, 'to_project', 'to_site')
    if t.to_supervisor_id and t.to_supervisor_id == e.pk: raise bad('An employee cannot report to themself', 'toSupervisorId')
    if (t.to_project_id, t.to_site_id, t.to_department, t.to_supervisor_id) == (e.project_id, e.site_id, e.department, e.supervisor_id):
        raise bad('The new assignment is the same as the current one', 'toProjectId')
    if not (t.reason or '').strip(): raise bad('Record the reason', 'reason')
    cur = e.assignments.filter(valid_to__isnull=True).first()
    if cur and t.effective_date <= cur.valid_from:
        raise bad(f'Effective date must be after the current assignment started ({cur.valid_from:%d %b %Y}) — history is never rewritten', 'effectiveDate')
    if t.retain_old_access and t.retain_until and t.retain_until < t.effective_date: raise bad('Retain-until must be on or after the effective date', 'retainUntil')
    clash = Transfer.objects.filter(employee=e, status__in=OPEN_TRANSFER, applied_at__isnull=True).exclude(pk=t.pk).first()
    if clash: raise DomainError(f'{e.code} already has an open transfer {clash.document_no} (effective {clash.effective_date:%d %b %Y})',
                                code='OVERLAPPING_TRANSFER', status=409, field_errors={'effectiveDate': ['Overlaps another transfer']})
    sep = e.separations.filter(status__in=['in_review', 'approved']).first()
    if sep and sep.effective_date and t.effective_date > sep.effective_date:
        raise DomainError(f'{e.code} leaves on {sep.effective_date:%d %b %Y} ({sep.document_no})', code='EMPLOYEE_EXITING', status=409)


@transaction.atomic
def transfer_create(user, authz, e, d):
    if e.status not in ('active', 'notice'): raise DomainError('Only an active employee can be transferred', code='INVALID_TRANSITION', status=409)
    t = Transfer(org=e.org, entity=e.entity, project=e.project, site=e.site, employee=e, created_by=user, updated_by=user,
                 from_department=e.department, from_supervisor=e.supervisor, kind=d.get('kind') or 'transfer',
                 to_project=d.get('to_project'), to_site=d.get('to_site'), to_department=d.get('to_department') or e.department,
                 to_supervisor=d.get('to_supervisor'), retain_old_access=bool(d.get('retain_old_access')), retain_until=d.get('retain_until'),
                 reason=(d.get('reason') or '').strip(), effective_date=d.get('effective_date'))
    acc.need(authz, t, 'create_draft')
    _transfer_validate(t)
    t.document_no = next_document_no(e.entity, t.DOC_TYPE)
    t.save()
    return stamp(t, user, 'create', data={'employee': str(e.pk)})


@transaction.atomic
def transfer_update(user, authz, t, version, d):
    t = lock(t)
    editable(user, authz, t, version)
    for k in ('kind', 'to_project', 'to_site', 'to_department', 'to_supervisor', 'retain_old_access', 'retain_until', 'reason', 'effective_date'):
        if k in d: setattr(t, k, d[k])
    _transfer_validate(t)
    return stamp(t, user, 'update')


def _move_access(t, user):
    """Project access moves at the effective date: old project rows end the day before (or at retain-until), new rows start."""
    e = t.employee
    if not e.user_id or t.project_id == t.to_project_id: return
    on = t.effective_date
    old_end = (t.retain_until or None) if t.retain_old_access else on - timedelta(days=1)
    for a in RoleAssignment.objects.filter(user_id=e.user_id, entity=e.entity, is_revoked=False, all_projects=False).filter(
            RoleAssignment.active_q(on) | RoleAssignment.active_q(business_date())).prefetch_related('projects', 'sites'):
        pids = {p.pk for p in a.projects.all()}
        if a.role_id == 'EMPLOYEE_SELF' or (t.project_id and t.project_id not in pids): continue
        keep = pids - {t.project_id}
        if t.to_project_id: keep.add(t.to_project_id)
        new = RoleAssignment.objects.create(user_id=a.user_id, role_id=a.role_id, org=a.org, entity=a.entity, all_projects=False,
                                            valid_from=max(on, a.valid_from), valid_to=a.valid_to, amount_ceiling=a.amount_ceiling, granted_by=user)
        new.projects.set(keep)
        if t.to_site_id: new.sites.set([t.to_site_id])
        if old_end is not None and (a.valid_to is None or a.valid_to > old_end):
            a.valid_to = old_end
            a.version += 1
            a.save(update_fields=['valid_to', 'version'])
    audit('employee.access_moved', e, actor=user, data={'transfer': t.document_no, 'from': str(t.project_id or ''), 'to': str(t.to_project_id or ''),
                                                          'effective': str(on), 'retainedUntil': str(old_end) if t.retain_old_access else ''})


def _apply_transfer(t, user):
    e = Employee.objects.select_for_update().get(pk=t.employee_id)
    e.project_id, e.site_id, e.department, e.supervisor_id = t.to_project_id, t.to_site_id, t.to_department, t.to_supervisor_id
    e.save()
    _reassign(e, t.effective_date, t.document_no)
    bump(e, user)
    t.applied_at, t.status = timezone.now(), 'applied'
    t.save(update_fields=['applied_at', 'status'])
    audit('employee.transferred', e, actor=user, data={'transfer': t.document_no})


@transaction.atomic
def transfer_transition(user, authz, t, version, action, note):
    t = lock(t)
    check_version(t, version)

    def approve(o):
        _move_access(o, user)
        if o.effective_date <= business_date(): _apply_transfer(o, user)
    flow(user, authz, t, action, note, on_submit=_transfer_validate, on_approve=approve, pre_approve=_transfer_validate)
    return t


# ---- dated effects -------------------------------------------------------------------------------------------------------
def apply_due(today=None, user=None):
    """Apply approved changes / transfers whose date has come and complete exits after the last working day. Idempotent."""
    today = today or business_date()
    n = 0
    for c in EmployeeChange.objects.filter(status='approved', applied_at__isnull=True, effective_date__lte=today).select_related('employee'):
        with transaction.atomic():
            c = EmployeeChange.objects.select_for_update().get(pk=c.pk)
            if c.applied_at: continue
            _apply_change(c, user or c.updated_by); n += 1
    for t in Transfer.objects.filter(status='approved', applied_at__isnull=True, effective_date__lte=today):
        with transaction.atomic():
            t = Transfer.objects.select_for_update().get(pk=t.pk)
            if t.applied_at: continue
            _apply_transfer(t, user or t.updated_by); n += 1
    for x in Separation.objects.filter(status='approved', applied_at__isnull=True, effective_date__lt=today):
        with transaction.atomic():
            x = Separation.objects.select_for_update().get(pk=x.pk)
            if x.applied_at: continue
            _apply_separation(x, user or x.updated_by); n += 1
    return n


# ---- HR-14 documents ---------------------------------------------------------------------------------------------------
def doc_state(d, today=None):
    today = today or business_date()
    if d.status != 'verified' or not d.valid_to: return 'ok'
    if d.valid_to < today: return 'expired'
    if d.valid_to <= today + timedelta(days=30): return 'expiring'
    return 'ok'


def _doc_validate(x):
    if x.doc_type not in DOC_TYPES: raise bad('Choose the document type', 'docType')
    info = DOC_TYPES[x.doc_type]
    x.confidential = x.confidential or info[1]
    if info[2] and not x.valid_to: raise bad(f'{info[0]} needs a valid-to date', 'validTo')
    if x.valid_to and x.issued_on and x.valid_to < x.issued_on: raise bad('Valid-to is before issue date', 'validTo')
    if x.doc_type == 'aadhaar' and x.doc_number and not re.fullmatch(r'X{4} ?X{4} ?\d{4}', x.doc_number.upper()):
        raise bad('Record only the masked Aadhaar (XXXX XXXX 1234)', 'docNumber')
    if x.doc_type == 'pan' and x.doc_number and not PAN_RE.match(x.doc_number.upper()): raise bad('PAN must look like ABCDE1234F', 'docNumber')


def _doc_ready(x):
    _doc_validate(x)
    from files.models import FileObject
    if not FileObject.objects.filter(owner_type='hr.employeedocument', owner_id=x.pk, status='complete', is_removed=False, is_current=True).exists():
        raise DomainError('Attach the scanned document before sending it for verification', code='EVIDENCE_REQUIRED', status=422)


DOC_FIELDS = ['doc_type', 'title', 'doc_number', 'issued_by', 'issued_on', 'valid_to', 'confidential', 'notes']


@transaction.atomic
def document_create(user, authz, e, d, supersedes=None):
    if e.status in ('cancelled', 'rejected'): raise DomainError('Employee record is closed', code='INVALID_TRANSITION', status=409)
    x = EmployeeDocument(org=e.org, entity=e.entity, project=e.project, site=e.site, employee=e, created_by=user, updated_by=user, effective_date=business_date())
    acc.need(authz, x, 'create_draft')
    for k in DOC_FIELDS:
        if k in d: setattr(x, k, d[k] if not isinstance(d[k], str) else d[k].strip())
    if supersedes:
        if supersedes.employee_id != e.pk or supersedes.status != 'verified': raise DomainError('Only a verified document can be revised', code='INVALID_TRANSITION', status=409)
        if EmployeeDocument.objects.filter(supersedes=supersedes).exclude(status__in=['cancelled', 'rejected']).exists():
            raise DomainError('A revision of this document is already in progress', code='DUPLICATE', status=409)
        x.doc_type, x.supersedes, x.revision = supersedes.doc_type, supersedes, supersedes.revision + 1
    _doc_validate(x)
    x.document_no = next_document_no(e.entity, x.DOC_TYPE)
    x.save()
    return stamp(x, user, 'create', data={'employee': str(e.pk), 'docType': x.doc_type})


@transaction.atomic
def document_update(user, authz, x, version, d):
    x = lock(x)
    editable(user, authz, x, version)
    for k in DOC_FIELDS:
        if k in d and not (k == 'doc_type' and x.supersedes_id): setattr(x, k, d[k] if not isinstance(d[k], str) else d[k].strip())
    _doc_validate(x)
    return stamp(x, user, 'update')


@transaction.atomic
def document_transition(user, authz, x, version, action, note):
    x = lock(x)
    check_version(x, version)

    def verify(o):
        o.status = 'verified'
        if o.supersedes_id:
            EmployeeDocument.objects.filter(pk=o.supersedes_id, status='verified').update(status='superseded', superseded_at=timezone.now())
    flow(user, authz, x, action, note, on_submit=_doc_ready, on_approve=verify, pre_approve=_doc_validate)
    return x


def expiring_documents(qs, today=None, days=30):
    today = today or business_date()
    return qs.filter(status='verified', valid_to__isnull=False, valid_to__lte=today + timedelta(days=days))


# ---- HR-02 recruitment -------------------------------------------------------------------------------------------------
VAC_FIELDS = ['title', 'designation', 'department', 'grade', 'employment_type', 'positions', 'min_experience', 'qualification', 'budget_ctc', 'required_by',
              'justification', 'website_text', 'project', 'site', 'skills', 'match_min', 'round_plan']


def _vacancy_validate(v):
    if not (v.title or '').strip(): raise bad('Enter the vacancy title', 'title')
    if not (v.designation or '').strip(): raise bad('Enter the designation', 'designation')
    if v.department not in DEPARTMENTS: raise bad('Choose a department', 'department')
    if v.grade and v.grade not in GRADES: raise bad('Choose a grade', 'grade')
    if v.employment_type not in EMPLOYMENT_TYPES: raise bad('Choose an employment type', 'employmentType')
    if not v.positions or v.positions < 1: raise bad('At least one position', 'positions')
    check_place(v)


@transaction.atomic
def vacancy_create(user, authz, entity, d):
    v = Vacancy(org=entity.org, entity=entity, created_by=user, updated_by=user, effective_date=business_date())
    for k in VAC_FIELDS:
        if k in d: setattr(v, k, d[k])
    acc.need(authz, v, 'create_draft')
    _vacancy_validate(v)
    v.document_no = next_document_no(entity, v.DOC_TYPE)
    v.save()
    return stamp(v, user, 'create')


@transaction.atomic
def vacancy_update(user, authz, v, version, d):
    v = lock(v)
    editable(user, authz, v, version)
    for k in VAC_FIELDS:
        if k in d: setattr(v, k, d[k])
    _vacancy_validate(v)
    return stamp(v, user, 'update')


def filled(v): return v.candidates.filter(stage='joined').count()


@transaction.atomic
def vacancy_screening(user, authz, v, version, d):
    """HR may tune the resume screening of an open vacancy (skills, minimum match, interview rounds) without a new approval."""
    v = lock(v)
    acc.need(authz, v, 'manage')
    check_version(v, version)
    if v.status in ('closed', 'filled', 'cancelled', 'rejected'): raise DomainError('This vacancy is closed', code='INVALID_TRANSITION', status=409)
    for k in ('skills', 'match_min', 'round_plan'):
        if k in d: setattr(v, k, d[k])
    v.round_plan = [' '.join(str(x).split())[:80] for x in (v.round_plan or []) if str(x).strip()][:8]
    return stamp(v, user, 'screening_rules', data={'matchMin': v.match_min})


@transaction.atomic
def vacancy_transition(user, authz, v, version, action, note):
    v = lock(v)
    check_version(v, version)
    if action in ('publish', 'unpublish'):
        acc.need(authz, v, 'manage')
        if action == 'publish' and v.status != 'open': raise DomainError('Only an open vacancy can be shown on the website', code='INVALID_TRANSITION', status=409)
        v.on_website = action == 'publish'
        return stamp(v, user, action, note)
    if action in ('hold', 'reopen', 'close'):
        acc.need(authz, v, 'manage')
        nxt = {('open', 'hold'): 'on_hold', ('on_hold', 'reopen'): 'open', ('open', 'close'): 'closed', ('on_hold', 'close'): 'closed'}.get((v.status, action))
        if not nxt: raise DomainError(f'Cannot {action} a {v.status.replace("_", " ")} vacancy', code='INVALID_TRANSITION', status=409)
        if action != 'reopen' and not (note or '').strip(): raise DomainError('Record the reason', field_errors={'note': ['Required']})
        v.status = nxt
        if nxt == 'closed': v.closed_at = timezone.now()
        return stamp(v, user, action, note)

    def approve(o): o.status = 'open'
    flow(user, authz, v, action, note, on_submit=_vacancy_validate, on_approve=approve)
    return v


def vacancy_transitions(v, authz, user):
    out = transitions(v, authz, user)
    if acc.can(authz, 'vacancy', 'manage', v):
        if v.status == 'open': out += ['unpublish' if v.on_website else 'publish']
        out += {'open': ['hold', 'close'], 'on_hold': ['reopen', 'close']}.get(v.status, [])
    return out


def dedupe_key(email, mobile):
    m = re.sub(r'\D', '', mobile or '')[-10:]
    return (email or '').strip().lower() or (f'm:{m}' if m else '')


def find_duplicate(org_id, email, mobile, exclude=None):
    email, m = (email or '').strip().lower(), re.sub(r'\D', '', mobile or '')[-10:]
    from django.db.models import Q
    q = Q()
    if email: q |= Q(email__iexact=email)
    if m: q |= Q(mobile__endswith=m)
    if not q: return None, None
    c = Candidate.objects.filter(q, org_id=org_id).exclude(stage='withdrawn').exclude(pk=exclude).order_by('created_at').first()
    eq = Q()
    if email: eq |= Q(personal_email__iexact=email) | Q(official_email__iexact=email)
    if m: eq |= Q(mobile=m)
    emp = Employee.objects.filter(eq, org_id=org_id).exclude(status__in=['cancelled', 'rejected']).first()
    return c, emp


CAND_FIELDS = ['first_name', 'last_name', 'email', 'mobile', 'source', 'current_company', 'current_designation', 'experience_years', 'current_ctc',
               'expected_ctc', 'notice_days', 'qualification', 'skills', 'notes', 'vacancy', 'offer_designation', 'offer_grade', 'offer_ctc', 'offer_basic',
               'joining_date', 'project', 'site']


def _cand_validate(c):
    if not (c.first_name or '').strip(): raise bad('Enter the first name', 'firstName')
    c.email = (c.email or '').strip().lower()
    c.mobile = re.sub(r'\D', '', c.mobile or '')[-10:]
    if not c.email and not c.mobile: raise bad('Enter an email or mobile so duplicates can be found', 'email')
    if c.mobile and not MOBILE_RE.match(c.mobile): raise bad('Enter a 10-digit Indian mobile number', 'mobile')
    if c.source not in SOURCES: raise bad('Choose the source', 'source')
    if c.vacancy_id:
        if c.vacancy.entity_id != c.entity_id: raise bad('Vacancy belongs to another company', 'vacancyId')
        if not c.project_id: c.project, c.site = c.vacancy.project, c.vacancy.site
    if c.offer_grade and c.offer_grade not in GRADES: raise bad('Choose a grade', 'offerGrade')
    c.dedupe_key = dedupe_key(c.email, c.mobile)
    check_place(c)


@transaction.atomic
def candidate_create(user, authz, entity, d, allow_duplicate=False):
    c = Candidate(org=entity.org, entity=entity, created_by=user, updated_by=user, effective_date=business_date())
    for k in CAND_FIELDS:
        if k in d: setattr(c, k, d[k])
    acc.need(authz, c, 'create_draft')
    _cand_validate(c)
    if c.vacancy_id and c.vacancy.status != 'open': raise DomainError('This vacancy is not open', code='VACANCY_CLOSED', status=409)
    dup, emp = find_duplicate(entity.org_id, c.email, c.mobile)
    if dup and not allow_duplicate:
        raise DomainError(f'Same candidate already exists: {dup.name} ({dup.document_no}, {dup.stage.replace("_", " ")})', code='DUPLICATE_CANDIDATE', status=409,
                          field_errors={'email': ['Duplicate']})
    c.duplicate_of = dup
    if emp: c.notes = (c.notes + f' · Matches existing employee {emp.code}').strip(' ·')
    c.document_no = next_document_no(entity, c.DOC_TYPE)
    c.save()
    return stamp(c, user, 'create', data={'vacancy': str(c.vacancy_id or '')})


@transaction.atomic
def candidate_update(user, authz, c, version, d):
    c = lock(c)
    acc.need(authz, c, 'edit_draft')
    check_version(c, version)
    if c.status not in EDITABLE or c.stage in ('joined', 'rejected', 'withdrawn'):
        raise DomainError('This candidate can no longer be edited', code='INVALID_TRANSITION', status=409)
    for k in CAND_FIELDS:
        if k in d: setattr(c, k, d[k])
    _cand_validate(c)
    dup, _ = find_duplicate(c.org_id, c.email, c.mobile, exclude=c.pk)
    if dup and dup.pk != c.duplicate_of_id: raise DomainError(f'Same candidate already exists: {dup.name} ({dup.document_no})', code='DUPLICATE_CANDIDATE', status=409)
    return stamp(c, user, 'update')


def import_candidates(user, authz, entity, rows, vacancy=None):
    """CSV import — each row is deduped against existing candidates and earlier rows; duplicates are reported, not created."""
    created, dups, errors, seen = [], [], [], set()
    for i, r in enumerate(rows, start=2):
        key = dedupe_key(r.get('email'), r.get('mobile'))
        if key and key in seen:
            dups.append({'row': i, 'name': r.get('first_name', ''), 'reason': 'Repeated in this file'}); continue
        try:
            with transaction.atomic():
                c = candidate_create(user, authz, entity, {**r, 'vacancy': vacancy, 'source': r.get('source') or 'portal'})
            created.append(c.document_no)
        except DomainError as e:
            if getattr(e, 'code', '') == 'DUPLICATE_CANDIDATE': dups.append({'row': i, 'name': r.get('first_name', ''), 'reason': str(e)})
            else: errors.append({'row': i, 'error': str(e)})
        if key: seen.add(key)
    return {'created': created, 'duplicates': dups, 'errors': errors}


NEXT_STAGE = {'applied': ['screening', 'rejected', 'withdrawn'], 'screening': ['interview', 'rejected', 'withdrawn'],
              'interview': ['rejected', 'withdrawn'], 'offer': ['offer_accepted', 'withdrawn'], 'offer_accepted': ['joined', 'withdrawn']}


@transaction.atomic
def candidate_stage(user, authz, c, version, stage, note, email=True):
    c = lock(c)
    acc.need(authz, c, 'manage')
    check_version(c, version)
    if stage not in NEXT_STAGE.get(c.stage, []): raise DomainError(f'Cannot move from {c.stage.replace("_", " ")} to {stage.replace("_", " ")}', code='INVALID_TRANSITION', status=409)
    if stage in ('rejected', 'withdrawn') and not (note or '').strip(): raise DomainError('Record the reason', field_errors={'note': ['Required']})
    if stage == 'offer_accepted' and c.status != 'approved': raise DomainError('The offer is not approved yet', code='OFFER_NOT_APPROVED', status=409)
    if stage == 'joined' and not c.joining_date: raise bad('Enter the joining date', 'joiningDate')
    if stage == 'joined' and c.bgv_status in ('pending', 'submitted'): raise DomainError('Finish the background verification first', code='BGV_INCOMPLETE', status=409)
    prev = c.stage
    c.stage = stage
    if stage in ('rejected', 'withdrawn'):
        c.rejected_reason = note
        if c.status == 'in_review': engine.cancel(c); c.status = 'cancelled'
    stamp(c, user, f'stage_{stage}', note, data={'from': prev})
    if email:
        from .hiring import on_stage
        on_stage(c, stage, prev)
    return c


def _offer_ready(c):
    if c.stage not in ('interview', 'offer'): raise DomainError('Move the candidate to interview first', code='INVALID_TRANSITION', status=409)
    if not c.rounds.filter(result='selected').exists(): raise DomainError('At least one interview round must be marked selected', code='NO_SELECTION', status=409)
    if c.rounds.filter(result='pending').exists(): raise DomainError('Close all pending interview rounds first', code='ROUND_PENDING', status=409)
    if not c.offer_designation: raise bad('Enter the offered designation', 'offerDesignation')
    if not c.offer_ctc or c.offer_ctc <= 0: raise bad('Enter the offered CTC', 'offerCtc')
    if not c.offer_basic or c.offer_basic <= 0 or c.offer_basic * 12 > c.offer_ctc: raise bad('Enter a monthly basic within the CTC', 'offerBasic')
    if not c.joining_date: raise bad('Enter the proposed joining date', 'joiningDate')
    if c.vacancy_id and c.vacancy.status not in ('open', 'on_hold'): raise DomainError('This vacancy is closed', code='VACANCY_CLOSED', status=409)
    if c.vacancy_id and c.vacancy.budget_ctc and c.offer_ctc > c.vacancy.budget_ctc and not c.notes:
        raise bad('Offer is above the vacancy budget — record the justification in notes', 'notes')


@transaction.atomic
def candidate_transition(user, authz, c, version, action, note):
    """Offer approval (submit → approve). Stage moves through candidate_stage."""
    c = lock(c)
    check_version(c, version)

    def approve(o): o.stage = 'offer'
    flow(user, authz, c, action, note, on_submit=_offer_ready, on_approve=approve, pre_approve=_offer_ready)
    return c


def candidate_transitions(c, authz, user):
    if c.stage in ('rejected', 'withdrawn', 'joined'): return []
    out = []
    if c.status in EDITABLE and c.stage == 'interview' and acc.can(authz, 'candidate', 'submit', c): out += ['submit']
    if c.status == 'in_review' and engine.eligible_task(c, user, authz)[0]: out += ['approve', 'return', 'reject']
    return out


@transaction.atomic
def round_schedule(user, authz, c, d):
    acc.need(authz, c, 'manage')
    if c.stage not in ('screening', 'interview'): raise DomainError('Schedule interviews after screening', code='INVALID_TRANSITION', status=409)
    iv = User.objects.filter(pk=d.get('interviewer_id'), org_id=c.org_id, is_active=True, party_id__isnull=True).first()
    if not iv: raise bad('Choose the interviewer', 'interviewerId')
    if not d.get('scheduled_at'): raise bad('Enter the date and time', 'scheduledAt')
    if d.get('mode', 'in_person') not in ROUND_MODES: raise bad('Choose the mode', 'mode')
    seq = (c.rounds.order_by('-sequence').values_list('sequence', flat=True).first() or 0) + 1
    r = InterviewRound.objects.create(candidate=c, sequence=seq, name=(d.get('name') or f'Round {seq}').strip(), created_by=user)
    from .hiring import schedule_round
    return schedule_round(user, authz, c, r.pk, d)


@transaction.atomic
def round_result(user, authz, c, round_id, d):
    r = c.rounds.select_for_update().filter(pk=round_id).first()
    if not r: raise bad('Unknown round', 'roundId')
    if r.interviewer_id != user.pk and not acc.can(authz, 'candidate', 'manage', c): raise Forbidden('Only the assigned interviewer records this result')
    if r.result != 'pending' and not acc.can(authz, 'candidate', 'manage', c): raise DomainError('Result already recorded', code='INVALID_TRANSITION', status=409)
    if c.stage != 'interview': raise DomainError('Candidate is not in interview', code='INVALID_TRANSITION', status=409)
    if not r.scheduled_at: raise DomainError('Schedule this round first', code='INVALID_TRANSITION', status=409)
    res = d.get('result')
    if res not in ROUND_RESULTS or res == 'pending': raise bad('Choose the result', 'result')
    score = d.get('score')
    if score is not None and not 0 <= int(score) <= 10: raise bad('Score is out of 10', 'score')
    if not (d.get('feedback') or '').strip(): raise bad('Record the feedback', 'feedback')
    r.result, r.score, r.feedback, r.decided_at = res, score, d['feedback'].strip(), timezone.now()
    r.save()
    audit('candidate.round_result', c, actor=user, data={'round': r.sequence, 'result': res})
    return r


@transaction.atomic
def candidate_convert(user, authz, c):
    """Convert a joined candidate into a draft employee. Repeating returns the existing employee (no second record)."""
    c = lock(c)
    acc.need(authz, c, 'convert')
    existing = Employee.objects.filter(source_candidate=c).first()
    if existing: return existing, False
    if c.stage != 'joined': raise DomainError('Mark the candidate as joined first', code='INVALID_TRANSITION', status=409)
    v = c.vacancy
    e = employee_create(user, authz, c.entity, {
        'first_name': c.first_name, 'last_name': c.last_name, 'personal_email': c.email, 'mobile': c.mobile, 'designation': c.offer_designation,
        'grade': c.offer_grade, 'department': v.department if v else 'execution', 'employment_type': v.employment_type if v else 'permanent',
        'date_of_joining': c.joining_date, 'ctc_annual': c.offer_ctc, 'basic_monthly': c.offer_basic, 'project': c.project, 'site': c.site,
        'notes': f'Converted from candidate {c.document_no}'}, candidate=c)
    audit('candidate.converted', c, actor=user, data={'employee': str(e.pk)})
    if v and v.status == 'open' and filled(v) >= v.positions:
        v.status, v.closed_at = 'filled', timezone.now()
        stamp(v, user, 'filled')
    return e, True


@transaction.atomic
def employee_create_login(user, authz, e, version, email='', profile='', _for_project=False):
    """HR gives an active employee a BridgeLink login (only people added inside the ERP can sign in; there is no sign-up).
    The account starts without a usable password: the employee sets one through Forgot password from the welcome mail."""
    e = lock(e)
    if not _for_project:  # project team (PM / admin picks the person): access is added only on that project by the caller
        acc.need(authz, e, 'link_user')
        check_version(e, version)
    if e.status not in ('active', 'notice'): raise DomainError('Create a login only for an active employee', code='INVALID_TRANSITION', status=409)
    if e.user_id: raise DomainError('This employee already has a login', code='DUPLICATE', status=409)
    email = (email or e.official_email or e.personal_email or '').strip().lower()  # site staff often have only a personal email
    if not email or '@' not in email: raise bad('Add the official or personal email first (the login uses it)', 'email')
    if User.objects.filter(email__iexact=email).exists(): raise bad('A login with this email already exists — use Link login', 'email', 'DUPLICATE', 409)
    base = email.split('@')[0][:120] or e.code.lower()
    username, n = base, 1
    while User.objects.filter(username__iexact=username).exists():
        n += 1; username = f'{base}{n}'
    u = User(username=username, email=email, first_name=e.first_name[:150], last_name=e.last_name[:150], org_id=e.org_id,
             mobile=(getattr(e, 'mobile', '') or '')[:15])
    u.set_unusable_password()
    u.save()
    from iam import temp_password as tp
    e._temp_password = tp.issue(u, user, 'employee login created')  # shown once to HR; works even when the welcome mail cannot reach the person
    e.user = u
    _save_unique(e, UNIQUE)
    _grant_self_service(e, user, business_date())
    if profile and profile != 'staff':  # ORG-05: job profile roles (privileged ones only when HR is also an admin)
        from iam import job_profiles as jp
        e._access = jp.apply(user, u, e.entity, profile, reason='Login created with job profile')
    stamp(e, user, 'create_login', data={'user': str(u.pk), 'email': email, 'profile': profile})
    transaction.on_commit(lambda: _welcome_mail(u, e))
    return e


def _welcome_mail(u, e):
    from django.conf import settings as dj
    from notify.services import mailable_address, send_branded
    if not mailable_address(u.email): return
    try:
        send_branded(u.email, e.name, 'Your BridgeLink login',
                     'HR has created your BridgeLink ERP login.',
                     [('Login email', u.email, ''), ('Password', 'HR will give you a temporary password (or use “Forgot password”). You will set your own at first sign-in.', '')],
                     'If you did not expect this mail, please tell HR.', eyebrow='Welcome', heading='Your ERP login is ready',
                     cta=('Set my password', f"{dj.WEB_APP_URL.rstrip('/')}/login"))
    except Exception:  # noqa: BLE001 — mail failure must not undo the login
        import logging; logging.getLogger(__name__).exception('welcome mail failed')
