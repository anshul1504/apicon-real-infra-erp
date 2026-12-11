"""HR-03 / 06 claims · HR-07 insurance · HR-09 evaluation services.

Acceptance anchors: an already paid expense item cannot be paid again (unique PaidExpense fingerprint per company);
a rejected / partly approved line keeps its submitted amount and needs a note, and is excluded from payment; dependants
and claim references are visible to the benefits role and the employee only — expired coverage flags members without
exposing them; an evaluation keeps the reviewer who scored it when the manager changes, and only the current reviewer
can open it.
"""
import hashlib
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from core.services import DomainError, Forbidden, audit, business_date, check_version, emit, next_document_no
from workflow import engine
from . import access as acc
from .models import Employee
from .services import EDITABLE, bad, editable, flow, lock, stamp, transitions as base_transitions
from .time_services import has_role, manager_guard
from .benefits_models import (ExpenseCategory, ExpenseClaim, ExpenseLine, PaidExpense, InsurancePolicy, InsuranceEnrollment, InsuranceClaimRef,
                              ReviewCycle, Evaluation, CAP_BASIS, CHANNELS, CITY_CLASSES, CLAIM_KINDS, INS_CLAIM_STATUS, POLICY_KINDS, RELATIONS)

Z = Decimal('0')
def r2(v): return Decimal(v or 0).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
def s2(v): return f'{r2(v)}'


# ---- expense policy ------------------------------------------------------------------------------------------------------
# code, name, travel, general, basis, cap, city caps, receipt above
DEFAULT_CATEGORIES = [
    ('FARE', 'Travel fare (train / bus / air)', True, False, 'none', '0', {}, '0'),
    ('HOTEL', 'Hotel / lodging', True, False, 'per_day', '3000', {'A': '4500', 'B': '3000', 'C': '2000'}, '0'),
    ('DA', 'Daily allowance (food & incidentals)', True, False, 'per_day', '600', {'A': '900', 'B': '700', 'C': '500'}, '100000'),
    ('LOCAL', 'Local conveyance (auto / taxi)', True, True, 'per_claim', '0', {}, '300'),
    ('MILEAGE', 'Own vehicle mileage (per km)', True, True, 'per_km', '9', {}, '100000'),
    ('POUR', 'Site refreshment during night pour', False, True, 'per_day', '300', {}, '500'),
    ('MOBILE', 'Mobile / data recharge', False, True, 'per_claim', '1000', {}, '0'),
    ('MEDICAL', 'First aid / medical (site)', False, True, 'per_claim', '0', {}, '0'),
    ('OTHER', 'Other business expense', True, True, 'none', '0', {}, '500'),
]


def ensure_categories(entity):
    for code, name, tr, gen, basis, cap, city, rec in DEFAULT_CATEGORIES:
        ExpenseCategory.objects.get_or_create(entity=entity, code=code, defaults={'org_id': entity.org_id, 'name': name, 'travel': tr, 'general': gen,
                                                                                  'cap_basis': basis, 'cap': Decimal(cap), 'city_caps': city, 'receipt_above': Decimal(rec)})


def cap_for(cat, emp, city_class):
    v = cat.grade_caps.get(emp.grade) if emp.grade else None
    if v is None and city_class: v = cat.city_caps.get(city_class)
    return Decimal(v if v is not None else cat.cap)


def eligible_amount(cat, emp, city_class, amount, days, km):
    """Policy-eligible amount for a line (0 cap = no cap)."""
    amount = r2(amount)
    if cat.cap_basis == 'none': return amount
    cap = cap_for(cat, emp, city_class)
    if cat.cap_basis == 'per_km': return r2(Decimal(km or 0) * cap)
    if not cap: return amount
    limit = cap * (Decimal(days or 1) if cat.cap_basis == 'per_day' else 1)
    return min(amount, r2(limit))


def fingerprint(entity_id, emp_id, cat_code, vendor, receipt_no, d, amount):
    if (receipt_no or '').strip():
        key = f'{entity_id}|R|{(vendor or "").strip().lower()}|{receipt_no.strip().lower()}|{d}|{r2(amount)}'
    else:
        key = f'{entity_id}|E|{emp_id}|{cat_code}|{d}|{r2(amount)}'
    return hashlib.sha256(key.encode()).hexdigest()


# ---- HR-03 / HR-06 expense claims ----------------------------------------------------------------------------------------
HEAD = ['kind', 'purpose', 'trip_from', 'trip_to', 'start_date', 'end_date', 'city_class', 'channel']
OPEN = ('draft', 'returned', 'in_review', 'approved')


def _header(c):
    if c.kind not in CLAIM_KINDS: raise bad('Choose travel or general', 'kind')
    if c.employee.status not in ('active', 'notice'): raise bad('Claims are for active employees', 'employeeId')
    c.purpose = (c.purpose or '').strip()
    if not c.purpose: raise bad('State the business purpose', 'purpose')
    if not c.start_date or not c.end_date or c.end_date < c.start_date: raise bad('Check the dates', 'endDate')
    if c.end_date > business_date(): raise bad('Claims are for expenses already incurred', 'endDate')
    if (c.end_date - c.start_date).days > 92: raise bad('One claim covers at most 3 months', 'endDate')
    if c.start_date < business_date() - timedelta(days=180): raise bad('Expenses older than 6 months cannot be claimed', 'startDate')
    if c.kind == 'travel':
        if not (c.trip_from or '').strip() or not (c.trip_to or '').strip(): raise bad('Enter the trip from / to', 'tripTo')
        if c.city_class not in CITY_CLASSES: raise bad('Choose the destination city class (A / B / C)', 'cityClass')
    if c.channel not in CHANNELS: raise bad('Choose payroll or bank', 'channel')


def _lines(c, rows):
    if rows is None: return
    if not rows: raise bad('Add at least one expense line', 'lines')
    if len(rows) > 60: raise bad('At most 60 lines per claim', 'lines')
    cats = {x.pk: x for x in ExpenseCategory.objects.filter(entity_id=c.entity_id, is_active=True)}
    c.lines.all().delete()
    out = []
    for i, d in enumerate(rows):
        cat = cats.get(d.get('category_id'))
        f = f'lines[{i}]'
        if not cat: raise bad('Choose a valid category', f)
        if c.kind == 'travel' and not cat.travel or c.kind == 'general' and not cat.general: raise bad(f'{cat.name} is not allowed on a {c.kind} claim', f)
        dt = d.get('date')
        if not dt or dt < c.start_date or dt > c.end_date: raise bad('Line date must be within the claim dates', f)
        km = d.get('km')
        amount = r2(d.get('amount') or 0)
        if cat.cap_basis == 'per_km':
            if not km or km <= 0: raise bad('Enter the kilometres', f)
            amount = r2(Decimal(km) * cap_for(cat, c.employee, c.city_class)) if not amount else amount
        if amount <= 0: raise bad('Amount must be positive', f)
        days = Decimal(d.get('days') or 1)
        if days <= 0 or days > 92: raise bad('Days must be 0.5–92', f)
        L = ExpenseLine(claim=c, category=cat, date=dt, description=(d.get('description') or '').strip()[:300] or cat.name, vendor=(d.get('vendor') or '').strip()[:160],
                        receipt_no=(d.get('receipt_no') or '').strip()[:60], has_receipt=bool(d.get('has_receipt', True)), km=km, days=days, amount=amount,
                        exception_reason=(d.get('exception_reason') or '').strip()[:300], sort=i)
        L.eligible = eligible_amount(cat, c.employee, c.city_class, amount, days, km)
        need = []
        if L.eligible < amount: need.append(f'over the policy limit (eligible ₹{L.eligible:,.2f})')
        if not L.has_receipt and amount > cat.receipt_above: need.append(f'no receipt above ₹{cat.receipt_above:,.0f}')
        if need and not L.exception_reason: raise bad(f'Line {i + 1}: {" and ".join(need)} — attach the receipt or give an exception reason', f)
        L.fingerprint = fingerprint(c.entity_id, c.employee_id, cat.code, L.vendor, L.receipt_no, dt, amount)
        if PaidExpense.objects.filter(entity_id=c.entity_id, fingerprint=L.fingerprint).exists():
            raise DomainError(f'Line {i + 1} was already paid in an earlier claim — it cannot be paid again', code='DUPLICATE_PAID', status=409,
                              field_errors={f: ['Already paid']})
        other = ExpenseLine.objects.filter(claim__entity_id=c.entity_id, fingerprint=L.fingerprint, claim__status__in=OPEN + ('settled',)).exclude(claim=c).select_related('claim').first()
        L.duplicate_of = other.claim.document_no if other else ''
        if any(x.fingerprint == L.fingerprint for x in out): raise bad(f'Line {i + 1} repeats another line of this claim', f)
        out.append(L)
    ExpenseLine.objects.bulk_create(out)
    c.claimed_total = sum((x.amount for x in out), Z)


@transaction.atomic
def claim_create(user, authz, emp, d, lines):
    ensure_categories(emp.entity)
    c = ExpenseClaim(org_id=emp.org_id, entity_id=emp.entity_id, project=emp.project, site=emp.site, employee=emp, created_by=user, updated_by=user,
                     start_date=business_date(), end_date=business_date())
    for f in HEAD:
        if f in d: setattr(c, f, d[f])
    if 'project' in d: c.project, c.site = d['project'], d.get('site')
    acc.need(authz, c, 'create_draft')
    _header(c)
    c.effective_date = c.end_date
    c.document_no = next_document_no(emp.entity, c.DOC_TYPE)
    c.save()
    _lines(c, lines)
    c.save()
    return stamp(c, user, 'create', data={'kind': c.kind, 'total': s2(c.claimed_total)})


@transaction.atomic
def claim_update(user, authz, c, version, d, lines=None):
    c = lock(c)
    editable(user, authz, c, version)
    for f in HEAD:
        if f in d: setattr(c, f, d[f])
    if 'project' in d: c.project, c.site = d['project'], d.get('site')
    _header(c)
    c.effective_date = c.end_date
    _lines(c, lines)
    if lines is None:  # header change may change the caps
        for L in c.lines.select_related('category'):
            L.eligible = eligible_amount(L.category, c.employee, c.city_class, L.amount, L.days, L.km)
            if L.eligible < L.amount and not L.exception_reason: raise bad('A line is now over the policy limit — give an exception reason', 'lines')
            L.save(update_fields=['eligible'])
    return stamp(c, user, 'update')


def _stage_action(c):
    inst = engine.active_instance(c)
    if not inst: return None
    t = inst.tasks.filter(status='pending').order_by('sequence').first()
    return t.action if t else None


def claim_guard(c, user, authz):
    if c.employee.user_id == user.pk: raise Forbidden('You cannot approve your own claim')
    if _stage_action(c) == 'approve': manager_guard(c, user, authz)


def claim_transitions(c, authz, user):
    out = base_transitions(c, authz, user)
    if any(a in out for a in ('approve', 'return', 'reject')):
        try: claim_guard(c, user, authz)
        except Forbidden: out = [a for a in out if a not in ('approve', 'return', 'reject')]
    if c.status == 'approved' and c.channel == 'bank' and c.approved_total > 0 and acc.can(authz, 'expense_claim', 'settle', c) and c.employee.user_id != user.pk:
        out.append('settle')
    return out


def can_review_lines(c, authz, user):
    return c.status == 'in_review' and _stage_action(c) == 'approve_finance' and engine.eligible_task(c, user, authz)[0] and c.employee.user_id != user.pk


@transaction.atomic
def review_line(user, authz, c, version, line_id, decision, amount, note):
    c = lock(c)
    if not can_review_lines(c, authz, user): raise Forbidden('Line amounts are decided by finance at its approval stage')
    check_version(c, version)
    L = c.lines.filter(pk=line_id).first()
    if not L: raise bad('Unknown line', 'lineId')
    note = (note or '').strip()
    if decision == 'approved': amount = L.eligible
    elif decision == 'partial':
        amount = r2(amount or 0)
        if amount <= 0 or amount >= L.amount: raise bad('Partial amount must be above 0 and below the claimed amount', 'amount')
        if not note: raise bad('Record why only part is approved', 'note')
    elif decision == 'rejected':
        amount = Z
        if not note: raise bad('Record why the line is rejected', 'note')
    else: raise bad('Choose approve, partial or reject', 'decision')
    L.decision, L.approved_amount, L.decision_note, L.decided_by = decision, amount, note, user
    L.save(update_fields=['decision', 'approved_amount', 'decision_note', 'decided_by'])
    return stamp(c, user, 'line_decision', note, {'lineId': str(L.pk), 'decision': decision, 'amount': s2(amount)})


def _finalise(c):
    total = Z
    for L in c.lines.all():
        if L.decision == 'pending':  # finance approved without touching the line → eligible amount
            L.decision, L.approved_amount = 'approved', L.eligible
            L.save(update_fields=['decision', 'approved_amount'])
        total += L.approved_amount or Z
    c.approved_total = total


def _submit_claim(c):
    _header(c)
    if not c.lines.exists(): raise bad('Add at least one expense line', 'lines')
    for L in c.lines.all():
        if PaidExpense.objects.filter(entity_id=c.entity_id, fingerprint=L.fingerprint).exists():
            raise DomainError('A line was already paid in an earlier claim — remove it', code='DUPLICATE_PAID', status=409)
    c.lines.update(decision='pending', approved_amount=None, decision_note='', decided_by=None)


@transaction.atomic
def claim_transition(user, authz, c, version, action, note):
    c = lock(c)
    check_version(c, version)
    if action == 'settle':
        if not acc.can(authz, 'expense_claim', 'settle', c): raise Forbidden('Not permitted')
        if c.status != 'approved' or c.channel != 'bank': raise DomainError('Only an approved bank-channel claim is settled here (payroll claims settle with the payroll run)',
                                                                         code='INVALID_TRANSITION', status=409)
        if c.employee.user_id == user.pk: raise Forbidden('You cannot settle your own claim')
        ref = (note or '').strip()
        if not ref: raise DomainError('Record the bank / UTR reference', field_errors={'note': ['Required']})
        pay_claim(user, c, ref)
        return stamp(c, user, 'settle', ref, {'amount': s2(c.approved_total)})
    flow(user, authz, c, action, note, on_submit=_submit_claim, pre_approve=lambda o: claim_guard(o, user, authz),
         on_approve=_finalise)
    if c.status == 'in_review' and action == 'approve':  # moved to the next stage
        pass
    return c


def mark_paid(c, run=None):
    """Record every approved line as paid — the unique fingerprint refuses a second payment."""
    for L in c.lines.filter(approved_amount__gt=0):
        try:
            with transaction.atomic(): PaidExpense.objects.create(entity_id=c.entity_id, fingerprint=L.fingerprint, line=L, amount=L.approved_amount)
        except IntegrityError:
            raise DomainError(f'{c.document_no}: an expense item was already paid — it cannot be paid again', code='DUPLICATE_PAID', status=409)


def pay_claim(user, c, ref):
    from .payroll_services import _posting, row
    mark_paid(c)
    parts = {}
    for L in c.lines.filter(approved_amount__gt=0): parts[0] = parts.get(0, Z) + L.approved_amount
    proj = (str(c.project_id), c.project.code) if c.project_id else (None, 'HO')
    _posting(user, c.entity, f'expense-claim:{c.pk}:settled', 'claim_settlement', business_date(),
             [row('STAFF_REIMBURSEMENTS', debit=c.approved_total, project=proj), row('BANK_PAYMENT_CLEARING', credit=c.approved_total)])
    c.status, c.settled_at, c.settled_by, c.settlement_ref = 'settled', timezone.now(), user, ref


def payroll_claims(emp, run):
    """Approved payroll-channel claims not yet paid / locked elsewhere."""
    from .payroll_models import PayrollInputUse
    out = []
    for c in ExpenseClaim.objects.filter(employee=emp, status='approved', channel='payroll', approved_total__gt=0, approved_at__date__lte=run.period_end + timedelta(days=40)):
        if not PayrollInputUse.objects.filter(source_key=f'CLM:{c.pk}').exclude(run=run).exists(): out.append(c)
    return out


def settle_by_payroll(user, run, claim_ids):
    for c in ExpenseClaim.objects.select_for_update().filter(pk__in=claim_ids, status='approved'):
        mark_paid(c, run)
        c.status, c.settled_at, c.settled_by, c.payroll_run, c.settlement_ref = 'settled', timezone.now(), user, run, f'Payroll {run.document_no}'
        c.save(update_fields=['status', 'settled_at', 'settled_by', 'payroll_run', 'settlement_ref'])


def unsettle_payroll(run):
    for c in ExpenseClaim.objects.select_for_update().filter(payroll_run=run, status='settled'):
        PaidExpense.objects.filter(line__claim=c).delete()
        c.status, c.settled_at, c.settled_by, c.payroll_run, c.settlement_ref = 'approved', None, None, None, ''
        c.save(update_fields=['status', 'settled_at', 'settled_by', 'payroll_run', 'settlement_ref'])


# ---- HR-07 insurance -----------------------------------------------------------------------------------------------------
POLICY_FIELDS = ['kind', 'insurer', 'policy_no', 'tpa', 'coverage_start', 'coverage_end', 'sum_insured', 'premium', 'covers_dependants', 'eligible_types',
                 'eligible_grades', 'project_only', 'notes']


def _policy_validate(p):
    if p.kind not in POLICY_KINDS: raise bad('Choose the policy type', 'kind')
    for f, lab in (('insurer', 'insurer'), ('policy_no', 'policyNo')):
        setattr(p, f, (getattr(p, f) or '').strip())
        if not getattr(p, f): raise bad('Required', lab)
    if not p.coverage_start or not p.coverage_end or p.coverage_end <= p.coverage_start: raise bad('Coverage end must be after start', 'coverageEnd')
    if (p.coverage_end - p.coverage_start).days > 400: raise bad('A policy period is at most about a year — renew for the next period', 'coverageEnd')
    if not p.sum_insured or p.sum_insured <= 0: raise bad('Sum insured must be positive', 'sumInsured')
    if p.kind == 'employees_compensation' and not p.project_id: raise bad('⭐ An Employees\' Compensation policy is taken per project / site', 'projectId')
    if p.project_only and not p.project_id: raise bad('Choose the project', 'projectId')
    if p.renewal_of_id:
        prev = p.renewal_of
        if p.coverage_start <= prev.coverage_start: raise bad('Renewal must start after the previous policy', 'coverageStart')


@transaction.atomic
def policy_create(user, authz, entity, d, renewal_of=None):
    p = InsurancePolicy(org_id=entity.org_id, entity=entity, created_by=user, updated_by=user, renewal_of=renewal_of)
    for f in POLICY_FIELDS:
        if f in d: setattr(p, f, d[f])
    if 'project' in d: p.project = d['project']
    if renewal_of and not d.get('project') and renewal_of.project_id: p.project = renewal_of.project
    acc.need(authz, p, 'create_draft')
    _policy_validate(p)
    p.effective_date = p.coverage_start
    p.document_no = next_document_no(entity, p.DOC_TYPE)
    try:
        with transaction.atomic(): p.save()
    except IntegrityError: raise DomainError('This policy number already exists', code='DUPLICATE', status=409)
    if renewal_of:  # carry members (and dependants) forward to the renewal draft
        for en in renewal_of.enrollments.filter(status='enrolled').select_related('employee'):
            if en.employee.status in ('active', 'notice'):
                InsuranceEnrollment.objects.create(policy=p, employee=en.employee, from_date=p.coverage_start, sum_insured=p.sum_insured, dependants=en.dependants,
                                                   member_id='', actor=user)
    return stamp(p, user, 'create')


@transaction.atomic
def policy_update(user, authz, p, version, d):
    p = lock(p)
    editable(user, authz, p, version)
    for f in POLICY_FIELDS:
        if f in d: setattr(p, f, d[f])
    if 'project' in d: p.project = d['project']
    _policy_validate(p)
    p.effective_date = p.coverage_start
    return stamp(p, user, 'update')


def eligible_employees(p):
    qs = Employee.objects.filter(entity_id=p.entity_id, status__in=['active', 'notice'], date_of_joining__lte=p.coverage_end)
    if p.eligible_types: qs = qs.filter(employment_type__in=p.eligible_types)
    if p.eligible_grades: qs = qs.filter(grade__in=p.eligible_grades)
    if p.project_only or p.kind == 'employees_compensation': qs = qs.filter(project_id=p.project_id)
    return qs.order_by('code')


def _policy_open_for_enrolment(p):
    if p.status not in ('draft', 'returned', 'approved'): raise DomainError('Enrolment is open on a draft or an approved policy', code='INVALID_TRANSITION', status=409)
    if p.coverage_end < business_date(): raise DomainError('This policy has expired — renew it', code='POLICY_EXPIRED', status=409)


def _dependants(p, rows):
    rows = rows or []
    if rows and not p.covers_dependants: raise bad('This policy does not cover dependants', 'dependants')
    out = []
    for i, x in enumerate(rows):
        rel = x.get('relation')
        name = (x.get('name') or '').strip()
        if rel not in RELATIONS: raise bad('Choose the relation', f'dependants[{i}]')
        if not name: raise bad('Enter the dependant name', f'dependants[{i}]')
        dob = x.get('dateOfBirth')
        out.append({'name': name[:120], 'relation': rel, 'dateOfBirth': str(dob) if dob else None})
    if sum(1 for x in out if x['relation'] == 'spouse') > 1: raise bad('Only one spouse', 'dependants')
    return out


@transaction.atomic
def enroll(user, authz, p, emp, sum_insured=None, dependants=None, member_id=''):
    p = lock(p)
    if not acc.can(authz, 'insurance_policy', 'enroll', p): raise Forbidden('Not permitted')
    _policy_open_for_enrolment(p)
    if emp.entity_id != p.entity_id or not eligible_employees(p).filter(pk=emp.pk).exists(): raise bad('Employee is not eligible for this policy', 'employeeId')
    si = Decimal(sum_insured or p.sum_insured)
    if si <= 0 or si > p.sum_insured: raise bad('Sum insured must be within the policy sum insured', 'sumInsured')
    en = InsuranceEnrollment.objects.filter(policy=p, employee=emp, status='enrolled').first()
    deps = _dependants(p, dependants)
    if en:
        en.sum_insured, en.dependants, en.member_id, en.actor = si, deps, member_id or en.member_id, user
        en.save()
    else:
        start = max(p.coverage_start, emp.date_of_joining, business_date() if p.status == 'approved' else p.coverage_start)
        en = InsuranceEnrollment.objects.create(policy=p, employee=emp, from_date=start, sum_insured=si, dependants=deps, member_id=member_id, actor=user)
    audit('insurance.enroll', p, actor=user, data={'employeeId': str(emp.pk), 'dependants': len(deps)})
    return en


@transaction.atomic
def enroll_eligible(user, authz, p):
    n = 0
    for emp in eligible_employees(p):
        if not InsuranceEnrollment.objects.filter(policy=p, employee=emp, status='enrolled').exists():
            enroll(user, authz, p, emp); n += 1
    return n


@transaction.atomic
def exit_enrollment(user, authz, en, on, reason):
    p = lock(en.policy)
    if not acc.can(authz, 'insurance_policy', 'enroll', p): raise Forbidden('Not permitted')
    if en.status != 'enrolled': raise bad('Already exited', 'enrollmentId')
    if not (reason or '').strip(): raise bad('Record the reason', 'reason')
    en.status, en.to_date, en.actor, en.review_flag = 'exited', on or business_date(), user, ''
    en.save()
    audit('insurance.exit', p, actor=user, reason=reason, data={'employeeId': str(en.employee_id)})
    return en


def _policy_submit(p):
    _policy_validate(p)
    if not p.enrollments.filter(status='enrolled').exists(): raise DomainError('Enrol the eligible staff before approval', code='NO_MEMBERS', status=409)


@transaction.atomic
def policy_transition(user, authz, p, version, action, note):
    p = lock(p)
    check_version(p, version)
    flow(user, authz, p, action, note, on_submit=_policy_submit, on_approve=lambda o: _close_previous(o, user))
    return p


def _close_previous(p, user):
    """Renewal approved → members carried over are no longer flagged on the old policy."""
    if p.renewal_of_id:
        InsuranceEnrollment.objects.filter(policy_id=p.renewal_of_id, status='enrolled', employee__in=p.enrollments.filter(status='enrolled').values('employee')).update(review_flag='')


def flag_expired(today=None):
    """Expired coverage flags its members for review (unless renewed). Lists show only the flag — never dependants."""
    today = today or business_date()
    n = 0
    for p in InsurancePolicy.objects.filter(status='approved', coverage_end__lt=today):
        renewed = set(InsuranceEnrollment.objects.filter(policy__renewal_of=p, policy__status='approved', status='enrolled').values_list('employee_id', flat=True))
        for en in p.enrollments.filter(status='enrolled', review_flag=''):
            if en.employee_id in renewed: continue
            en.review_flag = f'Coverage expired {p.coverage_end:%d %b %Y} — review'
            en.save(update_fields=['review_flag', 'updated_at']); n += 1
    return n


def policy_snapshot(p, en):
    return {'policyId': str(p.pk), 'documentNo': p.document_no, 'policyNo': p.policy_no, 'insurer': p.insurer, 'kind': p.kind, 'coverageStart': str(p.coverage_start),
            'coverageEnd': str(p.coverage_end), 'sumInsured': s2(en.sum_insured), 'version': p.version, 'memberId': en.member_id}


@transaction.atomic
def add_claim_ref(user, authz, en, d):
    p = en.policy
    if not acc.can(authz, 'insurance_policy', 'view_dependants', p): raise Forbidden('Insurance claims are recorded by the benefits administrator')
    cd = d['claim_date']
    if not (p.coverage_start <= cd <= p.coverage_end) or cd < en.from_date or (en.to_date and cd > en.to_date):
        raise bad('Claim date is outside this member\'s coverage', 'claimDate')
    claimant = d.get('claimant') or 'self'
    if claimant != 'self' and claimant not in {x['relation'] for x in en.dependants}: raise bad('Claimant must be the member or a covered dependant', 'claimant')
    amt = r2(d['amount'])
    if amt <= 0: raise bad('Amount must be positive', 'amount')
    used = en.claims.exclude(status='repudiated').aggregate(s=Sum('amount'))['s'] or Z
    if used + amt > en.sum_insured: raise DomainError(f'Claims would exceed the sum insured (₹{en.sum_insured:,.0f})', code='SUM_INSURED_EXCEEDED', status=409)
    no = (d.get('claim_no') or '').strip()
    if not no: raise bad('Enter the insurer / TPA claim number', 'claimNo')
    ref = InsuranceClaimRef.objects.create(enrollment=en, claim_no=no, claim_date=cd, claimant=claimant, amount=amt, status='intimated',
                                           policy_snapshot=policy_snapshot(p, en), note=(d.get('note') or '')[:300], actor=user)
    audit('insurance.claim', p, actor=user, data={'claimNo': no})
    return ref


@transaction.atomic
def update_claim_ref(user, authz, ref, status, settled_amount=None, note=''):
    if not acc.can(authz, 'insurance_policy', 'view_dependants', ref.enrollment.policy): raise Forbidden('Not permitted')
    if status not in INS_CLAIM_STATUS: raise bad('Choose the status', 'status')
    if status == 'settled':
        if settled_amount is None or Decimal(settled_amount) < 0 or Decimal(settled_amount) > ref.amount: raise bad('Settled amount must be within the claimed amount', 'settledAmount')
        ref.settled_amount = r2(settled_amount)
    ref.status, ref.note = status, (note or ref.note)[:300]
    ref.save()
    return ref


# ---- HR-09 evaluation ----------------------------------------------------------------------------------------------------
CYCLE_FIELDS = ['name', 'period_start', 'period_end', 'self_due', 'manager_due', 'criteria', 'scale_max', 'departments']
DEFAULT_CRITERIA = [{'code': 'DELIVERY', 'name': 'Delivery against plan (progress, quality, safety)', 'weight': 40},
                    {'code': 'TECH', 'name': 'Technical competence (drawings, specs, MoRTH / IRC)', 'weight': 25},
                    {'code': 'SAFETY', 'name': 'Safety & compliance behaviour', 'weight': 15},
                    {'code': 'TEAM', 'name': 'Teamwork, client & contractor coordination', 'weight': 20}]


def _cycle_validate(c):
    c.name = (c.name or '').strip()
    if not c.name: raise bad('Name the cycle', 'name')
    if not c.period_start or not c.period_end or c.period_end <= c.period_start: raise bad('Check the review period', 'periodEnd')
    if not c.self_due or not c.manager_due or c.manager_due < c.self_due: raise bad('Manager review is due after the self review', 'managerDue')
    if not (3 <= int(c.scale_max) <= 10): raise bad('Scale is 3–10', 'scaleMax')
    crit = c.criteria or []
    if not crit: raise bad('Add criteria', 'criteria')
    codes, total, clean = set(), 0, []
    for i, x in enumerate(crit):
        code = (x.get('code') or '').strip().upper()[:20]
        name = (x.get('name') or '').strip()[:160]
        w = int(x.get('weight') or 0)
        if not code or not name or w <= 0: raise bad('Each criterion needs a code, name and weight', f'criteria[{i}]')
        if code in codes: raise bad('Criterion codes must be unique', f'criteria[{i}]')
        codes.add(code); total += w
        clean.append({'code': code, 'name': name, 'weight': w})
    if total != 100: raise bad(f'Weights must total 100 (now {total})', 'criteria')
    c.criteria = clean


@transaction.atomic
def cycle_create(user, authz, entity, d):
    c = ReviewCycle(org_id=entity.org_id, entity=entity, created_by=user, updated_by=user, criteria=DEFAULT_CRITERIA)
    for f in CYCLE_FIELDS:
        if f in d: setattr(c, f, d[f])
    acc.need(authz, c, 'create_draft')
    _cycle_validate(c)
    c.effective_date = c.period_end
    c.document_no = next_document_no(entity, c.DOC_TYPE)
    c.save()
    return stamp(c, user, 'create')


@transaction.atomic
def cycle_update(user, authz, c, version, d):
    c = lock(c)
    editable(user, authz, c, version)
    for f in CYCLE_FIELDS:
        if f in d: setattr(c, f, d[f])
    _cycle_validate(c)
    c.template_version += 1
    return stamp(c, user, 'update')


def reviewer_for(emp):
    return emp.supervisor.user if emp.supervisor_id and emp.supervisor.user_id and emp.supervisor.status in ('active', 'notice') else None


def _launch(c):
    qs = Employee.objects.filter(entity_id=c.entity_id, status__in=['active', 'notice'], date_of_joining__lte=c.period_end - timedelta(days=90)).select_related('supervisor__user')
    if c.departments: qs = qs.filter(department__in=c.departments)
    n = 0
    for emp in qs:
        rv = reviewer_for(emp)
        Evaluation.objects.get_or_create(cycle=c, employee=emp, defaults={'reviewer': rv, 'template_version': c.template_version,
                                                                          'reviewer_history': [{'userId': str(rv.pk), 'name': rv.get_full_name() or rv.username, 'from': str(business_date()), 'reason': 'Launch'}] if rv else []})
        n += 1
    c.totals_launched = n


@transaction.atomic
def cycle_transition(user, authz, c, version, action, note):
    c = lock(c)
    check_version(c, version)
    if action == 'publish':
        acc.need(authz, c, 'approve')
        if c.status != 'approved': raise DomainError('Launch the cycle first', code='INVALID_TRANSITION', status=409)
        ready = c.evaluations.filter(status='calibration', final_rating__isnull=False)
        if not ready.exists(): raise DomainError('No calibrated evaluations to publish', code='NOTHING_TO_PUBLISH', status=409)
        now = timezone.now()
        for ev in ready.select_related('employee'):
            ev.status, ev.published_at = 'published', now
            ev.version += 1
            ev.save(update_fields=['status', 'published_at', 'version'])
            emit('evaluation.published', f'evaluation:{ev.pk}:published', {'id': str(ev.pk), 'employeeId': str(ev.employee_id),
                                                                            'userId': str(ev.employee.user_id) if ev.employee.user_id else None})
        c.published_at = now
        return stamp(c, user, 'publish', note, {'published': ready.count()})
    if action == 'sync_reviewers':
        acc.need(authz, c, 'approve')
        n = sync_reviewers(user, c)
        return stamp(c, user, 'sync_reviewers', note, {'reassigned': n})
    flow(user, authz, c, action, note, on_submit=_cycle_validate, on_approve=_launch)
    return c


def reassign(user, ev, new, reason):
    """Current reviewer changes; the one who already scored stays recorded (scored_by) and loses access to the open review."""
    hist = list(ev.reviewer_history)
    today = str(business_date())
    if hist and not hist[-1].get('to'): hist[-1]['to'] = today
    if new: hist.append({'userId': str(new.pk), 'name': new.get_full_name() or new.username, 'from': today, 'reason': reason})
    ev.reviewer, ev.reviewer_history = new, hist
    ev.version += 1
    ev.save(update_fields=['reviewer', 'reviewer_history', 'version', 'updated_at'])
    audit('evaluation.reassign', ev.cycle, actor=user, reason=reason, data={'evaluationId': str(ev.pk), 'to': str(new.pk) if new else None})


def sync_reviewers(user, c):
    n = 0
    for ev in c.evaluations.filter(status__in=['self_review', 'manager_review']).select_related('employee__supervisor__user'):
        rv = reviewer_for(ev.employee)
        if (rv.pk if rv else None) != ev.reviewer_id:
            reassign(user, ev, rv, 'Reporting manager changed'); n += 1
    return n


def is_reviewer(ev, user): return ev.reviewer_id == user.pk
def is_hr(authz, ev): return authz.check('review_cycle', 'approve', entity_id=ev.cycle.entity_id).allowed
def is_self(ev, user): return ev.employee.user_id == user.pk


def ev_check(ev, version):
    if version is not None and int(version) != ev.version: raise DomainError('This record was changed by someone else — reload', code='VERSION_CONFLICT', status=409)


def weighted(ev):
    crit = ev.cycle.criteria
    if not all(str(ev.scores.get(x['code'], '')) not in ('', 'None') for x in crit): return None
    return (sum(Decimal(str(ev.scores[x['code']])) * x['weight'] for x in crit) / 100).quantize(Decimal('0.01'))


@transaction.atomic
def self_review(user, ev, version, goals, comment, submit):
    ev = Evaluation.objects.select_for_update().select_related('cycle', 'employee').get(pk=ev.pk)
    ev_check(ev, version)
    if not is_self(ev, user): raise Forbidden('Only the employee writes the self review')
    if ev.status != 'self_review': raise DomainError('Self review is closed', code='INVALID_TRANSITION', status=409)
    if ev.cycle.status != 'approved': raise DomainError('Cycle is not open', code='INVALID_TRANSITION', status=409)
    clean, total = [], 0
    for i, g in enumerate(goals or []):
        title = (g.get('title') or '').strip()[:200]
        w = int(g.get('weight') or 0)
        sc = g.get('selfScore')
        if not title or w <= 0: raise bad('Each objective needs a title and weight', f'goals[{i}]')
        if sc not in (None, '') and not (1 <= Decimal(str(sc)) <= ev.cycle.scale_max): raise bad(f'Score is 1–{ev.cycle.scale_max}', f'goals[{i}]')
        total += w
        clean.append({'title': title, 'weight': w, 'selfResult': (g.get('selfResult') or '')[:1000], 'selfScore': str(sc) if sc not in (None, '') else None,
                      'managerScore': None, 'managerComment': ''})
    if submit:
        if not clean: raise bad('Add your objectives and results', 'goals')
        if total != 100: raise bad(f'Objective weights must total 100 (now {total})', 'goals')
        if any(g['selfScore'] is None for g in clean): raise bad('Rate every objective', 'goals')
    ev.goals, ev.self_comment = clean, (comment or '')[:4000]
    if submit: ev.status, ev.self_submitted_at = 'manager_review', timezone.now()
    ev.version += 1
    ev.save()
    return ev


@transaction.atomic
def manager_review(user, authz, ev, version, scores, goal_scores, comment, submit):
    ev = Evaluation.objects.select_for_update().select_related('cycle', 'employee').get(pk=ev.pk)
    ev_check(ev, version)
    if not is_reviewer(ev, user): raise Forbidden('Only the current reviewer scores this evaluation')
    if is_self(ev, user): raise Forbidden('You cannot score your own evaluation')
    if ev.status not in ('manager_review', 'self_review'): raise DomainError('Review is closed', code='INVALID_TRANSITION', status=409)
    if submit and ev.status == 'self_review' and ev.cycle.self_due >= business_date():
        raise DomainError('Wait for the self review (or its due date) before scoring', code='SELF_REVIEW_PENDING', status=409)
    mx = ev.cycle.scale_max
    clean = {}
    for x in ev.cycle.criteria:
        v = (scores or {}).get(x['code'])
        if v in (None, ''): continue
        v = Decimal(str(v))
        if not (1 <= v <= mx): raise bad(f'Score is 1–{mx}', f'scores.{x["code"]}')
        clean[x['code']] = str(v)
    goals = list(ev.goals)
    for i, gs in enumerate(goal_scores or []):
        if i < len(goals):
            sc = gs.get('managerScore')
            if sc not in (None, '') and not (1 <= Decimal(str(sc)) <= mx): raise bad(f'Score is 1–{mx}', f'goals[{i}]')
            goals[i] = {**goals[i], 'managerScore': str(sc) if sc not in (None, '') else None, 'managerComment': (gs.get('managerComment') or '')[:1000]}
    ev.scores, ev.goals, ev.manager_comment = clean, goals, (comment or '')[:4000]
    if submit:
        if len(clean) != len(ev.cycle.criteria): raise bad('Score every criterion', 'scores')
        if not (comment or '').strip(): raise bad('Add your overall comment', 'comment')
        ev.weighted_score = weighted(ev)
        ev.status, ev.scored_by, ev.scored_at = 'calibration', user, timezone.now()
    ev.version += 1
    ev.save()
    return ev


@transaction.atomic
def calibrate(user, authz, ev, version, rating, note):
    ev = Evaluation.objects.select_for_update().select_related('cycle', 'employee').get(pk=ev.pk)
    ev_check(ev, version)
    if not is_hr(authz, ev): raise Forbidden('HR calibrates ratings')
    if is_self(ev, user) or ev.scored_by_id == user.pk: raise Forbidden('The scorer or the employee cannot calibrate this rating')
    if ev.status != 'calibration': raise DomainError('Only scored evaluations are calibrated', code='INVALID_TRANSITION', status=409)
    rating = Decimal(str(rating)).quantize(Decimal('0.01'))
    if not (1 <= rating <= ev.cycle.scale_max): raise bad(f'Rating is 1–{ev.cycle.scale_max}', 'rating')
    if ev.weighted_score is not None and abs(rating - ev.weighted_score) > Decimal('0.5') and not (note or '').strip():
        raise bad('Record why the calibrated rating differs from the reviewer score', 'note')
    ev.final_rating, ev.calibration_note, ev.calibrated_by = rating, (note or '')[:500], user
    ev.version += 1
    ev.save()
    audit('evaluation.calibrate', ev.cycle, actor=user, reason=note, data={'evaluationId': str(ev.pk)})
    return ev


@transaction.atomic
def acknowledge(user, ev, version):
    ev = Evaluation.objects.select_for_update().get(pk=ev.pk)
    ev_check(ev, version)
    if not is_self(ev, user) or ev.status != 'published': raise Forbidden('Only the employee acknowledges a published evaluation')
    ev.acknowledged_at = timezone.now()
    ev.version += 1
    ev.save()
    return ev


def apply_benefits_due(today=None):
    return flag_expired(today)
