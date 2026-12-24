"""HR-05 loans · HR-08 statutory rules · HR-12 payroll run services.

Acceptance anchors: loan recovery is capped by the remaining balance and the configured deduction limit, and pauses only
through an approved revision (HR-05); a missing PF / ESI applicability or rule configuration blocks finalisation (HR-08);
re-running the same locked payroll can never produce a second journal (HR-12, unique posting source key).
Lock order: run → lines / input uses → loans.
"""
import calendar
import math
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from core.services import DomainError, Forbidden, audit, business_date, check_version, emit, next_document_no
from workflow import engine
from . import access as acc
from .models import Employee
from .services import EDITABLE, bad, editable, flow, lock, mask_tail as mask, stamp, transitions as base_transitions
from .time_models import AttendanceDay, AttendancePeriod, OvertimeClaim
from .payroll_models import (EmployeeLoan, LoanEvent, LoanRevision, PayrollAdjustment, PayrollConfig, PayrollInputUse, PayrollLine, PayrollPosting,
                             PayrollRun, CALC_VERSION, DEDUCTION_CODES, DEFAULT_PT, EARNING_CODES, LOAN_KINDS, OT_BASIS, REVISION_KINDS)

Z = Decimal('0')
ONE = Decimal('1')
HUNDRED = Decimal('100')
LIVE = ('active', 'notice')
NOT_ESI = {'reimbursement'}  # reimbursements are not wages (ESI Act s.2(22))
LABELS = {'basic': 'Basic', 'hra': 'HRA', 'conveyance': 'Conveyance', 'special': 'Special allowance', 'other': 'Other allowance', 'ot': 'Overtime',
          'pf': 'Provident fund (employee)', 'esi': 'ESI (employee)', 'pt': 'Profession tax', 'loan': 'Loan / advance recovery',
          'pf_er': 'EPF (employer)', 'eps': 'EPS (employer)', 'edli': 'EDLI', 'pf_admin': 'PF admin charges', 'esi_er': 'ESI (employer)', 'lwf': 'Labour welfare fund', 'lwf_er': 'Labour welfare fund (employer)'}
EXC = {'NO_PAY_STRUCTURE': 'Salary structure missing', 'UAN_MISSING': 'PF applicable but UAN missing', 'ESIC_MISSING': 'ESI applicable but ESIC number missing',
       'NO_BANK': 'Bank account / IFSC missing', 'NEGATIVE_NET': 'Deductions exceed earnings', 'NO_ATTENDANCE': 'No frozen attendance in this month',
       'LOAN_CAPPED': 'Loan recovery reduced to the deduction limit', 'ESI_REVIEW': 'Gross within ESI limit but ESI not applicable — review coverage',
       'PAN_MISSING': 'TDS deducted but PAN missing — higher TDS (20%) applies without PAN'}
BLOCKING = {'NO_PAY_STRUCTURE', 'UAN_MISSING', 'ESIC_MISSING', 'NO_BANK', 'NEGATIVE_NET', 'NO_ATTENDANCE'}


def rupee(v): return Decimal(v or 0).quantize(ONE, rounding=ROUND_HALF_UP)
def ceil_rupee(v): return Decimal(math.ceil(Decimal(v or 0))) if v else Z
def pct(base, p): return Decimal(base) * Decimal(p) / HUNDRED
def month_bounds(d):
    s = d.replace(day=1)
    return s, s.replace(day=calendar.monthrange(s.year, s.month)[1])
def s2(v): return f'{Decimal(v or 0).quantize(Decimal("0.01"))}'
def has_role(authz, *codes): return any(g.role in codes for g in authz.grantables)


def _save(obj, msgs):
    try:
        with transaction.atomic(): obj.save()
    except IntegrityError as e:
        for name, (msg, code) in msgs.items():
            if name in str(e): raise DomainError(msg, code=code, status=409)
        raise


# ---- HR-08 statutory configuration ---------------------------------------------------------------------------------------
CONFIG_FIELDS = ['name', 'pf_employee_pct', 'pf_employer_pct', 'eps_pct', 'pf_ceiling', 'edli_pct', 'pf_admin_pct', 'eps_age_limit', 'esi_employee_pct',
                 'esi_employer_pct', 'esi_wage_limit', 'pt_state', 'pt_slabs', 'lwf_employee', 'lwf_employer', 'lwf_months', 'ot_basis', 'ot_divisor_days', 'ot_hours_per_day', 'max_deduction_pct', 'notes',
                 'effective_date']


def _config_validate(c):
    if not c.effective_date: raise bad('Effective from date is required', 'effectiveDate')
    c.effective_date = c.effective_date.replace(day=1)
    for f in ['pf_employee_pct', 'pf_employer_pct', 'eps_pct', 'edli_pct', 'pf_admin_pct', 'esi_employee_pct', 'esi_employer_pct', 'max_deduction_pct']:
        v = Decimal(getattr(c, f))
        if v < 0 or v > 100: raise bad('Percent must be between 0 and 100', f)
    if Decimal(c.eps_pct) > Decimal(c.pf_employer_pct): raise bad('EPS share cannot exceed the employer PF rate', 'epsPct')
    if Decimal(c.pf_ceiling) <= 0 or Decimal(c.esi_wage_limit) <= 0: raise bad('Ceilings must be positive', 'pfCeiling')
    if c.ot_basis not in OT_BASIS: raise bad('OT basis is basic or gross', 'otBasis')
    if not (1 <= c.ot_divisor_days <= 31) or not (1 <= c.ot_hours_per_day <= 12): raise bad('Check the OT divisor', 'otDivisorDays')
    slabs = c.pt_slabs or []
    if not slabs: raise bad('Add profession-tax slabs (use one slab of 0 where PT does not apply)', 'ptSlabs')
    last = None
    clean = []
    for i, sl in enumerate(slabs):
        up = sl.get('upTo')
        if up in ('', None) and i != len(slabs) - 1: raise bad('Only the last slab can be open-ended', 'ptSlabs')
        try:
            up = Decimal(str(up)) if up not in ('', None) else None
            amt = Decimal(str(sl.get('amount') or 0))
            feb = Decimal(str(sl['february'])) if sl.get('february') not in (None, '') else None
        except Exception: raise bad('Slab amounts must be numbers', 'ptSlabs')
        if up is not None and last is not None and up <= last: raise bad('Slabs must increase', 'ptSlabs')
        if amt < 0 or amt > 2500: raise bad('PT is at most ₹2,500 a year (Art. 276)', 'ptSlabs')
        last = up
        clean.append({'upTo': f'{up}' if up is not None else None, 'amount': f'{amt}', **({'february': f'{feb}'} if feb is not None else {})})
    if clean[-1]['upTo'] is not None: raise bad('The last slab must be open-ended', 'ptSlabs')
    c.pt_slabs = clean


def _config_set(c, d):
    for f in CONFIG_FIELDS:
        if f in d: setattr(c, f, d[f])


@transaction.atomic
def config_create(user, authz, entity, d):
    c = PayrollConfig(org_id=entity.org_id, entity=entity, created_by=user, updated_by=user, pt_slabs=DEFAULT_PT)
    _config_set(c, d)
    if not c.effective_date: c.effective_date = business_date().replace(day=1)
    acc.need(authz, c, 'create_draft')
    _config_validate(c)
    c.document_no = next_document_no(entity, c.DOC_TYPE)
    _save(c, {'one_payroll_config_per_date': ('A rules version already exists for this month', 'DUPLICATE')})
    return stamp(c, user, 'create')


@transaction.atomic
def config_update(user, authz, c, version, d):
    c = lock(c)
    editable(user, authz, c, version)
    _config_set(c, d)
    _config_validate(c)
    _save(c, {'one_payroll_config_per_date': ('A rules version already exists for this month', 'DUPLICATE')})
    return stamp(c, user, 'update')


@transaction.atomic
def config_transition(user, authz, c, version, action, note):
    c = lock(c)
    check_version(c, version)
    flow(user, authz, c, action, note, on_submit=_config_validate)
    return c


def active_config(entity_id, on):
    return PayrollConfig.objects.filter(entity_id=entity_id, status='approved', effective_date__lte=on).order_by('-effective_date', '-approved_at').first()


def config_snapshot(c):
    if not c: return {}
    return {'id': str(c.pk), 'documentNo': c.document_no, 'effectiveFrom': str(c.effective_date), 'version': c.version,
            **{k: str(getattr(c, f)) for k, f in [('pfEmployeePct', 'pf_employee_pct'), ('pfEmployerPct', 'pf_employer_pct'), ('epsPct', 'eps_pct'),
                                                  ('pfCeiling', 'pf_ceiling'), ('edliPct', 'edli_pct'), ('pfAdminPct', 'pf_admin_pct'),
                                                  ('epsAgeLimit', 'eps_age_limit'), ('esiEmployeePct', 'esi_employee_pct'), ('esiEmployerPct', 'esi_employer_pct'),
                                                  ('esiWageLimit', 'esi_wage_limit'), ('otBasis', 'ot_basis'), ('otDivisorDays', 'ot_divisor_days'),
                                                  ('otHoursPerDay', 'ot_hours_per_day'), ('maxDeductionPct', 'max_deduction_pct'), ('ptState', 'pt_state')]},
            'ptSlabs': c.pt_slabs, 'lwfEmployee': str(c.lwf_employee), 'lwfEmployer': str(c.lwf_employer), 'lwfMonths': c.lwf_months or []}


def pt_for(slabs, gross, month):
    for sl in slabs:
        if sl['upTo'] is None or gross <= Decimal(sl['upTo']):
            return Decimal(sl['february']) if month == 2 and sl.get('february') else Decimal(sl['amount'])
    return Z


# ---- HR-05 loans & advances ----------------------------------------------------------------------------------------------
LOAN_FIELDS = ['kind', 'principal', 'interest_pct', 'installments', 'first_recovery', 'purpose']


def outstanding(loan): return LoanEvent.objects.filter(loan=loan).aggregate(s=Sum('amount'))['s'] or Z


def locked_recovery(loan):
    """Recovery already locked in a submitted (not yet posted) run."""
    keys = PayrollInputUse.objects.filter(source_key__startswith=f'LOAN:{loan.pk}:', run__status__in=['in_review', 'approved'])
    return keys.aggregate(s=Sum('amount'))['s'] or Z


def _loan_validate(l):
    if l.kind not in LOAN_KINDS: raise bad('Choose the loan / advance type', 'kind')
    if l.employee.status not in LIVE: raise bad('Loans are only for active employees', 'employeeId')
    p = Decimal(l.principal or 0)
    if p <= 0: raise bad('Amount must be positive', 'principal')
    if not (1 <= int(l.installments or 0) <= 60): raise bad('Instalments must be 1–60', 'installments')
    if Decimal(l.interest_pct or 0) < 0 or Decimal(l.interest_pct or 0) > 24: raise bad('Interest must be 0–24 % a year', 'interestPct')
    gross = l.employee.gross_monthly
    if l.kind != 'loan':
        if l.installments > 3: raise bad('Advances are recovered within 3 months', 'installments')
        if gross and p > gross: raise bad(f'An advance cannot exceed one month\'s gross (₹{gross:,.0f})', 'principal')
    elif gross and p > gross * 10: raise bad(f'Loan cannot exceed 10 months\' gross (₹{gross * 10:,.0f})', 'principal')
    if not l.first_recovery: raise bad('Choose the first recovery month', 'firstRecovery')
    l.first_recovery = l.first_recovery.replace(day=1)
    if l.first_recovery < business_date().replace(day=1): raise bad('Recovery cannot start in a past month', 'firstRecovery')
    l.emi = Decimal(math.ceil(l.total_payable / l.installments))
    l.purpose = (l.purpose or '').strip()
    if not l.purpose: raise bad('State the purpose', 'purpose')
    if l.kind != 'loan' and EmployeeLoan.objects.filter(employee=l.employee, kind=l.kind).exclude(pk=l.pk).filter(
            status__in=['draft', 'returned', 'in_review', 'approved', 'active']).exists():
        raise DomainError('An earlier advance of this type is still open', code='OPEN_ADVANCE', status=409)


@transaction.atomic
def loan_create(user, authz, emp, d):
    l = EmployeeLoan(org_id=emp.org_id, entity_id=emp.entity_id, project=emp.project, site=emp.site, employee=emp, created_by=user, updated_by=user,
                     first_recovery=business_date().replace(day=1))
    for f in LOAN_FIELDS:
        if f in d: setattr(l, f, d[f])
    acc.need(authz, l, 'create_draft')
    _loan_validate(l)
    l.effective_date = business_date()
    l.document_no = next_document_no(emp.entity, l.DOC_TYPE)
    l.save()
    return stamp(l, user, 'create')


@transaction.atomic
def loan_update(user, authz, l, version, d):
    l = lock(l)
    editable(user, authz, l, version)
    for f in LOAN_FIELDS:
        if f in d: setattr(l, f, d[f])
    _loan_validate(l)
    return stamp(l, user, 'update')


def not_own(obj, user, authz):
    if obj.employee.user_id == user.pk: raise Forbidden('You cannot approve your own request')


def loan_transitions(l, authz, user):
    out = base_transitions(l, authz, user)
    if 'approve' in out and l.employee.user_id == user.pk: out = [a for a in out if a not in ('approve', 'return', 'reject')]
    if l.status == 'approved' and acc.can(authz, 'employee_loan', 'disburse', l) and l.employee.user_id != user.pk: out.append('disburse')
    return out


def _posting(user, entity, key, kind, on, rows, run=None, loan=None):
    existing = PayrollPosting.objects.filter(source_key=key).first()
    if existing: return existing  # idempotent: the same source never posts twice
    rows = [r for r in rows if Decimal(r['debit']) or Decimal(r['credit'])]
    dr = sum((Decimal(r['debit']) for r in rows), Z)
    cr = sum((Decimal(r['credit']) for r in rows), Z)
    if dr != cr: raise DomainError(f'Journal does not balance ({dr} ≠ {cr})', code='UNBALANCED', status=409)
    p = PayrollPosting.objects.create(org_id=entity.org_id, entity=entity, run=run, loan=loan, source_key=key, kind=kind, on=on, entries=rows,
                                      debit_total=dr, credit_total=cr, actor=user)
    emit('payroll.posting', key, {'id': str(p.pk), 'kind': kind, 'entityId': str(entity.pk), 'runId': str(run.pk) if run else None,
                                  'loanId': str(loan.pk) if loan else None, 'entries': rows})
    return p


def row(account, debit=Z, credit=Z, project=None):
    return {'account': account, 'debit': s2(debit), 'credit': s2(credit), 'projectId': project[0] if project else None, 'project': project[1] if project else None}


@transaction.atomic
def loan_transition(user, authz, l, version, action, note, ref=''):
    l = lock(l)
    check_version(l, version)
    if action == 'disburse':
        acc.need(authz, l, 'disburse')
        if l.status != 'approved': raise DomainError('Only an approved loan can be disbursed', code='INVALID_TRANSITION', status=409)
        if l.employee.user_id == user.pk: raise Forbidden('You cannot disburse your own loan')
        ref = (ref or note or '').strip()
        if not ref: raise DomainError('Record the bank / UTR reference', field_errors={'reference': ['Required']})
        total = l.total_payable
        LoanEvent.objects.create(loan=l, kind='disburse', amount=total, on=business_date(), source_key=f'loan:{l.pk}:disburse', note=ref, actor=user)
        interest = total - l.principal
        _posting(user, l.entity, f'loan:{l.pk}:disbursed', 'loan_disbursement', business_date(),
                 [row('EMPLOYEE_LOANS_ADVANCES', debit=total), row('BANK_PAYMENT_CLEARING', credit=l.principal), row('INTEREST_ON_STAFF_LOANS', credit=interest)], loan=l)
        l.status, l.disbursed_at, l.disbursed_by, l.disbursement_ref = 'active', timezone.now(), user, ref
        return stamp(l, user, 'disburse', ref, {'amount': s2(total)})
    flow(user, authz, l, action, note, on_submit=_loan_validate, pre_approve=lambda o: not_own(o, user, authz))
    return l


def loan_schedule(l):
    """Recovered months (actual) followed by the projected plan for what is still outstanding."""
    rows, bal = [], Z
    for e in l.events.order_by('on', 'at'):
        bal += e.amount
        rows.append({'month': f'{e.on:%Y-%m}', 'kind': e.kind, 'amount': s2(-e.amount if e.kind != 'disburse' else e.amount), 'balance': s2(bal),
                     'actual': True, 'run': e.run.document_no if e.run_id else None, 'note': e.note})
    if l.status != 'active': return rows
    bal -= locked_recovery(l)
    m = max(l.first_recovery, business_date().replace(day=1))
    used = set(PayrollInputUse.objects.filter(source_key__startswith=f'LOAN:{l.pk}:').values_list('source_key', flat=True))
    n = 0
    while bal > 0 and n < 120:
        if f'LOAN:{l.pk}:{m:%Y-%m}' not in used:
            due = min(l.emi, bal)
            bal -= due
            rows.append({'month': f'{m:%Y-%m}', 'kind': 'planned', 'amount': s2(due), 'balance': s2(bal), 'actual': False, 'paused': l.paused})
        m = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
        n += 1
    return rows


# revisions
def _rev_validate(r):
    l = r.loan
    if l.status != 'active': raise DomainError('Only a disbursed loan with a balance can be revised', code='INVALID_TRANSITION', status=409)
    if r.kind not in REVISION_KINDS: raise bad('Choose pause, resume, reschedule or settle', 'kind')
    r.reason = (r.reason or '').strip()
    if not r.reason: raise bad('Record the reason', 'reason')
    left = outstanding(l) - locked_recovery(l)
    if r.kind == 'pause' and l.paused: raise bad('Recovery is already paused', 'kind')
    if r.kind == 'resume' and not l.paused: raise bad('Recovery is not paused', 'kind')
    if r.kind == 'reschedule':
        if not r.new_emi or r.new_emi <= 0: raise bad('New instalment must be positive', 'newEmi')
        if r.new_emi > left: raise bad('Instalment cannot exceed the outstanding balance', 'newEmi')
    if r.kind == 'settle':
        if not r.settle_amount or r.settle_amount <= 0: raise bad('Settlement amount must be positive', 'settleAmount')
        if r.settle_amount > left: raise bad(f'Settlement cannot exceed the outstanding balance ₹{left:,.0f} (after recoveries locked in a payroll run)', 'settleAmount')
        if not (r.settle_ref or '').strip(): raise bad('Record the receipt / UTR reference', 'settleRef')


def _rev_apply(r, user):
    l = EmployeeLoan.objects.select_for_update().get(pk=r.loan_id)
    if r.kind == 'pause': l.paused = True
    elif r.kind == 'resume': l.paused = False
    elif r.kind == 'reschedule': l.emi = r.new_emi
    elif r.kind == 'settle':
        _rev_validate(r)
        LoanEvent.objects.create(loan=l, kind='settle', amount=-r.settle_amount, on=business_date(), source_key=f'loan-revision:{r.pk}:settle',
                                 note=r.settle_ref, actor=user)
        _posting(user, l.entity, f'loan-revision:{r.pk}:settled', 'loan_settlement', business_date(),
                 [row('BANK_RECEIPT_CLEARING', debit=r.settle_amount), row('EMPLOYEE_LOANS_ADVANCES', credit=r.settle_amount)], loan=l)
        if outstanding(l) <= 0: l.status, l.closed_at = 'closed', timezone.now()
    stamp(l, user, f'revision_{r.kind}', r.reason)


@transaction.atomic
def revision_create(user, authz, l, d):
    r = LoanRevision(org_id=l.org_id, entity_id=l.entity_id, project=l.project, site=l.site, loan=l, employee=l.employee, created_by=user, updated_by=user,
                     effective_date=business_date())
    for f in ['kind', 'new_emi', 'settle_amount', 'settle_ref', 'reason']:
        if f in d: setattr(r, f, d[f])
    acc.need(authz, r, 'create_draft')
    _rev_validate(r)
    r.document_no = next_document_no(l.entity, r.DOC_TYPE)
    _save(r, {'one_open_loan_revision': ('This loan already has an open revision', 'DUPLICATE')})
    return stamp(r, user, 'create', data={'kind': r.kind})


@transaction.atomic
def revision_update(user, authz, r, version, d):
    r = lock(r)
    editable(user, authz, r, version)
    for f in ['kind', 'new_emi', 'settle_amount', 'settle_ref', 'reason']:
        if f in d: setattr(r, f, d[f])
    _rev_validate(r)
    return stamp(r, user, 'update')


@transaction.atomic
def revision_transition(user, authz, r, version, action, note):
    r = lock(r)
    check_version(r, version)
    flow(user, authz, r, action, note, on_submit=_rev_validate, pre_approve=lambda o: not_own(o, user, authz), on_approve=lambda o: _rev_apply(o, user))
    return r


# ---- HR-12 payroll run ---------------------------------------------------------------------------------------------------
def frozen_period(entity_id, start):
    return AttendancePeriod.objects.filter(entity_id=entity_id, period_start=start, status='approved').first()


def run_employees(run):
    s, e = run.period_start, run.period_end
    return (Employee.objects.filter(entity_id=run.entity_id, status__in=['active', 'notice', 'separated'], date_of_joining__lte=e)
            .filter(Q(exit_date__isnull=True) | Q(exit_date__gte=s)).select_related('project', 'site').order_by('code'))


def _age(emp, on):
    b = emp.date_of_birth
    if not b: return None
    return on.year - b.year - ((on.month, on.day) < (b.month, b.day))


def _used(key, run): return PayrollInputUse.objects.filter(source_key=key).exclude(run=run).exists()


def unpaid_ot(emp, run):
    out = []
    for c in OvertimeClaim.objects.filter(employee=emp, status='approved', pay_minutes__gt=0, work_date__lte=run.period_end).order_by('work_date'):
        if not _used(f'OTC:{c.pk}', run): out.append(c)
    return out


def due_loans(emp, run):
    out = []
    if run.kind != 'regular': return out
    for l in EmployeeLoan.objects.filter(employee=emp, status='active', paused=False, first_recovery__lte=run.period_start).order_by('created_at'):
        key = f'LOAN:{l.pk}:{run.period_start:%Y-%m}'
        if _used(key, run): continue
        left = outstanding(l) - _locked_elsewhere(l, run)
        due = min(l.emi, left)
        if due > 0: out.append((l, rupee(due)))
    return out


def _locked_elsewhere(l, run):
    return PayrollInputUse.objects.filter(source_key__startswith=f'LOAN:{l.pk}:', run__status__in=['in_review', 'approved']).exclude(run=run).aggregate(s=Sum('amount'))['s'] or Z


def _split(amount, parts):
    """Allocate a rupee amount over [(key, weight)] — last part takes the remainder so totals always tie."""
    amount = Decimal(amount)
    total = sum((w for _, w in parts), Z)
    if not parts or not amount: return []
    if total <= 0: return [(parts[0][0], amount)]
    out, left = [], amount
    for i, (k, w) in enumerate(parts):
        a = left if i == len(parts) - 1 else (amount * w / total).quantize(Decimal('0.01'))
        out.append((k, a))
        left -= a
    return out


def calc_line(run, emp, cfg, adjustments, hold=''):
    """Compute one employee line (no save of inputs). Rates are frozen into the line."""
    ex = []
    def flag(code): ex.append({'code': code, 'label': EXC[code], 'blocking': code in BLOCKING})
    s, e = run.period_start, run.period_end
    month_days = (e - s).days + 1
    regular = run.kind == 'regular'
    rates = {'basic': s2(emp.basic_monthly), 'hra': s2(emp.hra_monthly), 'conveyance': s2(emp.conveyance_monthly), 'special': s2(emp.special_monthly),
             'other': s2(emp.other_monthly), 'grossMonthly': s2(emp.gross_monthly), 'pfApplicable': emp.pf_applicable, 'pfOnCeiling': emp.pf_wage_ceiling,
             'esiApplicable': emp.esi_applicable, 'uan': emp.uan, 'esicNo': emp.esic_no, 'bankAccount': emp.bank_account[-4:] if emp.bank_account else '',
             'ifsc': emp.ifsc, 'designation': emp.designation, 'calcVersion': CALC_VERSION}
    employed = paid = lop = Z
    proj = {}
    if regular:
        for d in AttendanceDay.objects.filter(employee=emp, date__range=(s, e)).select_related('project'):
            if d.status == 'not_employed': continue
            employed += ONE
            off = d.status in ('holiday', 'weekly_off')
            p = ONE if off else d.present_units + (d.leave_units if d.leave_paid else Z)
            paid += p
            k = (str(d.project_id), d.project.code) if d.project_id else (None, 'HO')
            proj[k] = proj.get(k, Z) + p
        lop = employed - paid
        if not employed: flag('NO_ATTENDANCE')
        if not emp.basic_monthly: flag('NO_PAY_STRUCTURE')
    if not proj:
        k = (str(emp.project_id), emp.project.code) if emp.project_id else (None, 'HO')
        proj[k] = ONE
    earnings, deductions, employer = [], [], []
    ratio = paid / month_days if month_days else Z
    basic_earned = Z
    if regular:
        for code, field in [('basic', 'basic_monthly'), ('hra', 'hra_monthly'), ('conveyance', 'conveyance_monthly'), ('special', 'special_monthly'),
                            ('other', 'other_monthly')]:
            a = rupee(getattr(emp, field) * ratio)
            if code == 'basic': basic_earned = a
            if a: earnings.append({'code': code, 'label': LABELS[code], 'amount': s2(a)})
    # OT (approved, not yet paid in another run)
    ot_claims = unpaid_ot(emp, run)
    ot_minutes = sum(c.pay_minutes for c in ot_claims)
    if ot_minutes and cfg:
        basis = emp.basic_monthly if cfg.ot_basis == 'basic' else emp.gross_monthly
        hourly = Decimal(basis) / (cfg.ot_divisor_days * cfg.ot_hours_per_day)
        amt = rupee(sum((hourly * c.rate_multiplier * Decimal(c.pay_minutes) / 60 for c in ot_claims), Z))
        rates['otHourly'] = s2(hourly)
        if amt: earnings.append({'code': 'ot', 'label': f'{LABELS["ot"]} ({Decimal(ot_minutes) / 60:.1f} h)', 'amount': s2(amt)})
    pf_extra = Z
    for a in adjustments:
        item = {'code': a.code, 'label': a.label, 'amount': s2(a.amount), 'adjustmentId': str(a.pk)}
        if a.kind == 'earning':
            earnings.append(item)
            if a.pf_wage: pf_extra += a.amount
        else: deductions.append(item)
    # HR-03 / 06: approved claims chosen for payroll payout — reimbursement, not wages (no PF / ESI / PT)
    from .benefits_services import payroll_claims
    claims = payroll_claims(emp, run)
    for c in claims: earnings.append({'code': 'reimbursement', 'label': f'Reimbursement {c.document_no}', 'amount': s2(c.approved_total), 'claimId': str(c.pk)})
    gross = sum((Decimal(x['amount']) for x in earnings), Z)
    reimb = sum((c.approved_total for c in claims), Z)
    pf_w = eps_w = esi_w = Z
    if cfg:
        # PF (EPF & MP Act 1952): wages = earned basic (+ PF-bearing arrears)
        if emp.pf_applicable:
            if not emp.uan: flag('UAN_MISSING')
            base = basic_earned + pf_extra
            ceiling = Decimal(cfg.pf_ceiling)
            if not regular and run.base_run_id:
                prev = PayrollLine.objects.filter(run=run.base_run, employee=emp).first()
                done = prev.pf_wages if prev else Z
                pf_w = max(min(done + base, ceiling) - done, Z) if emp.pf_wage_ceiling else base
                eps_done = prev.eps_wages if prev else Z
                eps_w = max(min(eps_done + base, ceiling) - eps_done, Z)
            else:
                pf_w = min(base, ceiling) if emp.pf_wage_ceiling else base
                eps_w = min(base, ceiling)
            if pf_w:
                ee = rupee(pct(pf_w, cfg.pf_employee_pct))
                er = rupee(pct(pf_w, cfg.pf_employer_pct))
                age = _age(emp, s)
                eps = Z if (age is not None and age >= cfg.eps_age_limit) else min(rupee(pct(eps_w, cfg.eps_pct)), er)
                if age is not None and age >= cfg.eps_age_limit: rates['epsStopped'] = f'Age {age} ≥ {cfg.eps_age_limit}'
                deductions.append({'code': 'pf', 'label': LABELS['pf'], 'amount': s2(ee)})
                employer += [{'code': 'pf_er', 'label': LABELS['pf_er'], 'amount': s2(er - eps)}, {'code': 'eps', 'label': LABELS['eps'], 'amount': s2(eps)},
                             {'code': 'edli', 'label': LABELS['edli'], 'amount': s2(rupee(pct(eps_w, cfg.edli_pct)))},
                             {'code': 'pf_admin', 'label': LABELS['pf_admin'], 'amount': s2(rupee(pct(pf_w, cfg.pf_admin_pct)))}]
        # ESI (ESI Act 1948): covered when the fixed monthly gross is within the wage limit; contribution on wages actually paid
        covered = emp.esi_applicable and emp.gross_monthly <= Decimal(cfg.esi_wage_limit)
        if emp.esi_applicable and not emp.esic_no and covered: flag('ESIC_MISSING')
        if not emp.esi_applicable and regular and emp.gross_monthly and emp.gross_monthly <= Decimal(cfg.esi_wage_limit): flag('ESI_REVIEW')
        if covered:
            esi_w = sum((Decimal(x['amount']) for x in earnings if x['code'] not in NOT_ESI), Z)
            if esi_w:
                deductions.append({'code': 'esi', 'label': LABELS['esi'], 'amount': s2(ceil_rupee(pct(esi_w, cfg.esi_employee_pct)))})
                employer.append({'code': 'esi_er', 'label': LABELS['esi_er'], 'amount': s2(ceil_rupee(pct(esi_w, cfg.esi_employer_pct)))})
        if regular and gross - reimb:
            pt = pt_for(cfg.pt_slabs, gross - reimb, s.month)
            if pt: deductions.append({'code': 'pt', 'label': f'{LABELS["pt"]} ({cfg.pt_state})', 'amount': s2(pt)})
        if regular and cfg.lwf_employee and s.month in (cfg.lwf_months or []):
            deductions.append({'code': 'lwf', 'label': LABELS['lwf'], 'amount': s2(cfg.lwf_employee)})
            if cfg.lwf_employer: employer.append({'code': 'lwf_er', 'label': LABELS['lwf_er'], 'amount': s2(cfg.lwf_employer)})
    # ⭐ TDS on salary: auto-computed on regular runs unless HR entered a manual TDS adjustment
    if regular and gross - reimb and not any(x['code'] == 'tds' for x in deductions):
        from .income_tax import monthly_tds
        pt_now = sum((Decimal(x['amount']) for x in deductions if x['code'] == 'pt'), Z)
        tds, working = monthly_tds(emp, run, gross - reimb, pt_now)
        rates['incomeTax'] = working
        if tds > 0: deductions.append({'code': 'tds', 'label': f"Income tax (TDS, {working['regime']} regime)", 'amount': s2(tds)})
        if tds > 0 and not emp.pan: flag('PAN_MISSING')
    # loan recovery — capped at outstanding and at the deduction limit (Payment of Wages Act s.7(3))
    loans = []
    other = sum((Decimal(x['amount']) for x in deductions), Z)
    room = max(rupee(pct(gross - reimb, cfg.max_deduction_pct)) - other, Z) if cfg else Z
    for l, due in due_loans(emp, run):
        take = min(due, room)
        if take < due: flag('LOAN_CAPPED')
        if take > 0:
            deductions.append({'code': 'loan', 'label': f'{LABELS["loan"]} {l.document_no}', 'amount': s2(take), 'loanId': str(l.pk)})
            loans.append({'id': str(l.pk), 'documentNo': l.document_no, 'amount': s2(take), 'due': s2(due)})
            room -= take
    total_ded = sum((Decimal(x['amount']) for x in deductions), Z)
    net = gross - total_ded
    if net < 0: flag('NEGATIVE_NET')
    if (regular or gross) and (not emp.bank_account or not emp.ifsc): flag('NO_BANK')
    status = 'hold' if hold else ('exception' if any(x['blocking'] for x in ex) else 'ok')
    split = sorted(proj.items(), key=lambda kv: (kv[0][1] or ''))
    return PayrollLine(run=run, employee=emp, status=status, exceptions=ex, hold_reason=hold, month_days=month_days, employed_days=employed, paid_days=paid,
                       lop_days=lop, ot_minutes=ot_minutes, rates=rates, earnings=earnings, deductions=deductions, employer=employer, pf_wages=pf_w,
                       eps_wages=eps_w, esi_wages=esi_w, gross=gross, total_deductions=total_ded, net=net,
                       employer_cost=sum((Decimal(x['amount']) for x in employer), Z),
                       projects=[{'projectId': k[0], 'code': k[1], 'days': s2(v)} for k, v in split],
                       inputs={'ot': [str(c.pk) for c in ot_claims], 'otDocs': [c.document_no for c in ot_claims], 'loans': loans,
                               'claims': [str(c.pk) for c in claims], 'claimDocs': [c.document_no for c in claims]})


def _totals(run):
    t = {'employees': 0, 'held': 0, 'exceptions': 0, 'blocking': 0, 'gross': Z, 'deductions': Z, 'net': Z, 'employerCost': Z, 'pfEmployee': Z, 'pfEmployer': Z,
         'esiEmployee': Z, 'esiEmployer': Z, 'pt': Z, 'tds': Z, 'loanRecovery': Z, 'ot': Z, 'paidDays': Z, 'lopDays': Z}
    for L in run.lines.all():
        if L.status == 'hold':
            t['held'] += 1
            continue
        t['employees'] += 1
        if L.exceptions: t['exceptions'] += 1
        if L.status == 'exception': t['blocking'] += 1
        t['gross'] += L.gross; t['deductions'] += L.total_deductions; t['net'] += L.net; t['employerCost'] += L.employer_cost
        t['paidDays'] += L.paid_days; t['lopDays'] += L.lop_days
        for x in L.deductions:
            k = {'pf': 'pfEmployee', 'esi': 'esiEmployee', 'pt': 'pt', 'tds': 'tds', 'loan': 'loanRecovery'}.get(x['code'])
            if k: t[k] += Decimal(x['amount'])
        for x in L.employer:
            t['pfEmployer' if x['code'] in ('pf_er', 'eps', 'edli', 'pf_admin') else 'esiEmployer'] += Decimal(x['amount'])
        for x in L.earnings:
            if x['code'] == 'ot': t['ot'] += Decimal(x['amount'])
    return {k: (s2(v) if isinstance(v, Decimal) else v) for k, v in t.items()}


def run_blockers(run):
    out = []
    if not run.config_id: out.append('No approved statutory payroll configuration (HR-08) covers this month — payroll checker must sign off the rules')
    if run.kind == 'regular':
        p = frozen_period(run.entity_id, run.period_start)
        if not p: out.append(f'Attendance for {run.period_start:%b %Y} is not frozen')
    elif not run.lines.exists(): out.append('No adjustments or late overtime to pay in this supplementary run')
    bad_lines = run.lines.filter(status='exception').select_related('employee')
    out += [f'{L.employee.code}: ' + ', '.join(x['label'] for x in L.exceptions if x['blocking']) for L in bad_lines[:20]]
    if bad_lines.count() > 20: out.append(f'+{bad_lines.count() - 20} more lines with exceptions')
    if not run.lines.exclude(status='hold').exists() and run.kind == 'regular': out.append('No payable employees in this run')
    return out


def generate(run, only=None):
    """(Re)build draft lines from locked inputs. Holds survive a refresh."""
    cfg = active_config(run.entity_id, run.period_end)
    run.config = cfg
    run.config_snapshot = config_snapshot(cfg)
    holds = dict(run.lines.exclude(hold_reason='').values_list('employee_id', 'hold_reason'))
    adj = {}
    for a in run.adjustments.all(): adj.setdefault(a.employee_id, []).append(a)
    if run.kind == 'regular':
        emps = run_employees(run)
    else:
        ids = set(adj) | set(OvertimeClaim.objects.filter(entity_id=run.entity_id, status='approved', pay_minutes__gt=0, work_date__lte=run.period_end)
                             .values_list('employee_id', flat=True))
        from .benefits_models import ExpenseClaim
        ids |= set(ExpenseClaim.objects.filter(entity_id=run.entity_id, status='approved', channel='payroll', approved_total__gt=0).values_list('employee_id', flat=True))
        emps = Employee.objects.filter(pk__in=ids).select_related('project', 'site').order_by('code')
    if only is not None: emps = [e for e in emps if e.pk == only]
    qs = run.lines.all() if only is None else run.lines.filter(employee_id=only)
    qs.delete()
    new = []
    for emp in emps:
        L = calc_line(run, emp, cfg, adj.get(emp.pk, []), holds.get(emp.pk, ''))
        if run.kind == 'supplementary' and not L.earnings and not L.deductions: continue
        new.append(L)
    PayrollLine.objects.bulk_create(new)
    run.totals = _totals(run)


@transaction.atomic
def run_create(user, authz, entity, month, kind='regular', remarks=''):
    start, end = month_bounds(month)
    run = PayrollRun(org_id=entity.org_id, entity=entity, kind=kind, period_start=start, period_end=end, effective_date=start, remarks=remarks or '',
                     created_by=user, updated_by=user, calc_version=CALC_VERSION)
    acc.need(authz, run, 'create_draft')
    if kind == 'regular':
        p = frozen_period(entity.pk, start)
        if not p: raise DomainError(f'Freeze {start:%b %Y} attendance first (HR-10) — payroll only reads locked attendance', code='ATTENDANCE_NOT_FROZEN', status=409)
        run.attendance_period = p
    else:
        base = PayrollRun.objects.filter(entity=entity, period_start=start, kind='regular', status__in=['posted', 'published']).first()
        if not base: raise DomainError('A supplementary run needs the posted regular run of that month', code='NO_BASE_RUN', status=409)
        run.base_run, run.attendance_period = base, base.attendance_period
    run.document_no = next_document_no(entity, run.DOC_TYPE)
    _save(run, {'one_regular_payroll_run': (f'{start:%b %Y} already has a payroll run — use a supplementary run for corrections', 'DUPLICATE')})
    generate(run)
    run.save()
    return stamp(run, user, 'create', data={'month': f'{start:%Y-%m}', 'kind': kind})


def _draft(user, authz, run, version):
    run = lock(run)
    editable(user, authz, run, version)
    return run


@transaction.atomic
def run_refresh(user, authz, run, version):
    run = _draft(user, authz, run, version)
    generate(run)
    return stamp(run, user, 'refresh')


def _employee_in(run, emp_id):
    if run.kind == 'regular' and not run.lines.filter(employee_id=emp_id).exists(): raise bad('This employee is not in the run', 'employeeId')
    emp = Employee.objects.filter(pk=emp_id, entity_id=run.entity_id).first()
    if not emp: raise bad('Unknown employee', 'employeeId')
    return emp


@transaction.atomic
def line_hold(user, authz, run, version, emp_id, reason):
    run = _draft(user, authz, run, version)
    _employee_in(run, emp_id)
    reason = (reason or '').strip()
    run.lines.filter(employee_id=emp_id).update(hold_reason=reason)
    generate(run, only=emp_id)
    run.totals = _totals(run)
    return stamp(run, user, 'hold' if reason else 'release_hold', reason, {'employeeId': str(emp_id)})


@transaction.atomic
def adjustment_add(user, authz, run, version, d):
    run = _draft(user, authz, run, version)
    emp = _employee_in(run, d['employee_id'])
    kind, code = d['kind'], d['code']
    if kind == 'earning' and code not in EARNING_CODES or kind == 'deduction' and code not in DEDUCTION_CODES: raise bad('Choose a valid component', 'code')
    amt = rupee(d['amount'])
    if amt <= 0: raise bad('Amount must be positive', 'amount')
    reason = (d.get('reason') or '').strip()
    if not reason: raise bad('Record the reason', 'reason')
    label = (d.get('label') or '').strip() or code.replace('_', ' ').capitalize()
    a = PayrollAdjustment.objects.create(run=run, employee=emp, kind=kind, code=code, label=label, amount=amt, pf_wage=bool(d.get('pf_wage')) and kind == 'earning',
                                         reason=reason, actor=user)
    generate(run, only=emp.pk)
    run.totals = _totals(run)
    return stamp(run, user, 'adjust', reason, {'employeeId': str(emp.pk), 'code': code, 'amount': s2(amt), 'adjustmentId': str(a.pk)})


@transaction.atomic
def adjustment_remove(user, authz, run, version, adj_id):
    run = _draft(user, authz, run, version)
    a = run.adjustments.filter(pk=adj_id).first()
    if not a: raise bad('Unknown adjustment', 'adjustmentId')
    emp_id = a.employee_id
    a.delete()
    generate(run, only=emp_id)
    run.totals = _totals(run)
    return stamp(run, user, 'adjust_remove', '', {'employeeId': str(emp_id)})


def _lock_inputs(run):
    try:
        with transaction.atomic():
            for L in run.lines.exclude(status='hold'):
                for cid in L.inputs.get('ot', []): PayrollInputUse.objects.create(run=run, source_key=f'OTC:{cid}')
                for cid in L.inputs.get('claims', []): PayrollInputUse.objects.create(run=run, source_key=f'CLM:{cid}')
                for x in L.inputs.get('loans', []):
                    PayrollInputUse.objects.create(run=run, source_key=f'LOAN:{x["id"]}:{run.period_start:%Y-%m}', amount=Decimal(x['amount']))
    except IntegrityError:
        raise DomainError('An overtime claim, expense claim or loan instalment in this run was locked by another run — refresh the run', code='INPUT_ALREADY_USED', status=409)


def _submit(run):
    generate(run)
    blockers = run_blockers(run)
    if blockers:
        more = f' (+{len(blockers) - 5} more)' if len(blockers) > 5 else ''
        raise DomainError(f'{len(blockers)} item(s) block this run: ' + '; '.join(blockers[:5]) + more, code='PAYROLL_BLOCKED', status=409)
    run.input_uses.all().delete()
    _lock_inputs(run)
    run.locked_at = timezone.now()
    run.save()


def _release(run, outcome):
    run.input_uses.all().delete()
    run.locked_at = None


def journal(run):
    """Balanced accrual: salary & employer cost by project (cost centre), liabilities at company level."""
    dr, cr = {}, {}
    def add(book, key, amt):
        if amt: book[key] = book.get(key, Z) + Decimal(amt)
    for L in run.lines.exclude(status='hold'):
        parts = [((p['projectId'], p['code']), Decimal(p['days'])) for p in L.projects]
        er_pf = sum((Decimal(x['amount']) for x in L.employer if x['code'] in ('pf_er', 'eps', 'edli', 'pf_admin')), Z)
        er_esi = sum((Decimal(x['amount']) for x in L.employer if x['code'] == 'esi_er'), Z)
        er_lwf = sum((Decimal(x['amount']) for x in L.employer if x['code'] == 'lwf_er'), Z)
        reimb = sum((Decimal(x['amount']) for x in L.earnings if x['code'] == 'reimbursement'), Z)
        for acct, amt in [('SALARY_AND_WAGES', L.gross - reimb + er_lwf), ('STAFF_REIMBURSEMENTS', reimb), ('EMPLOYER_PF_CONTRIBUTION', er_pf), ('EMPLOYER_ESI_CONTRIBUTION', er_esi)]:
            for k, a in _split(amt, parts): add(dr, (acct, k), a)
        add(cr, ('NET_SALARY_PAYABLE', None), L.net)
        for x in L.deductions:
            acct = {'pf': 'PF_PAYABLE', 'esi': 'ESI_PAYABLE', 'pt': 'PROFESSION_TAX_PAYABLE', 'tds': 'TDS_PAYABLE_SALARY', 'loan': 'EMPLOYEE_LOANS_ADVANCES'}.get(x['code'], 'OTHER_RECOVERIES')
            add(cr, (acct, None), x['amount'])
        add(cr, ('PF_PAYABLE', None), er_pf)
        add(cr, ('ESI_PAYABLE', None), er_esi)
        add(cr, ('OTHER_RECOVERIES', None), er_lwf)  # LWF payable (employee + employer share) to the state board
    rows = [row(a, debit=v, project=(k if k and k[1] != 'HO' else (None, 'HO'))) for (a, k), v in sorted(dr.items(), key=lambda kv: (kv[0][0], kv[0][1][1] or ''))]
    rows += [row(a, credit=v) for (a, _), v in sorted(cr.items())]
    return rows


def run_transitions(run, authz, user):
    out = base_transitions(run, authz, user)
    if run.status == 'approved' and acc.can(authz, 'payroll_run', 'post', run) and run.created_by_id != user.pk: out.append('post')
    if run.status == 'posted' and acc.can(authz, 'payroll_run', 'publish', run): out.append('publish')
    if run.status == 'posted' and acc.can(authz, 'payroll_run', 'reverse', run): out.append('reverse')
    return out


@transaction.atomic
def run_transition(user, authz, run, version, action, note):
    run = lock(run)
    check_version(run, version)
    if action == 'post':
        acc.need(authz, run, 'post')
        if run.status == 'posted' or run.postings.filter(kind='payroll_accrual').exists():
            raise DomainError('This payroll is already posted — the journal exists and is never created twice', code='ALREADY_POSTED', status=409)
        if run.status != 'approved': raise DomainError('Only an approved run can be posted', code='INVALID_TRANSITION', status=409)
        if run.created_by_id == user.pk: raise Forbidden('The payroll maker cannot post their own run')
        post_run(user, run)
        return stamp(run, user, 'post', note, {'month': f'{run.period_start:%Y-%m}', 'net': run.totals.get('net')})
    if action == 'publish':
        acc.need(authz, run, 'publish')
        if run.status != 'posted': raise DomainError('Slips are published after finance posts the run', code='INVALID_TRANSITION', status=409)
        for L in run.lines.exclude(status='hold').select_related('employee'):
            L.slip_no = f'{run.document_no}/{L.employee.code}'
            L.save(update_fields=['slip_no'])
            emit('payslip.published', f'payslip:{L.pk}', {'lineId': str(L.pk), 'employeeId': str(L.employee_id), 'userId': str(L.employee.user_id) if L.employee.user_id else None,
                                                         'month': f'{run.period_start:%Y-%m}', 'net': s2(L.net)})
        run.status, run.published_at = 'published', timezone.now()
        return stamp(run, user, 'publish', note)
    if action == 'reverse':
        acc.need(authz, run, 'reverse')
        if run.status != 'posted': raise DomainError('Only a posted, unpublished run can be reversed — after publication use a supplementary run', code='INVALID_TRANSITION', status=409)
        if not (note or '').strip(): raise DomainError('Record the reversal reason', field_errors={'note': ['Required']})
        reverse_run(user, run, note)
        return stamp(run, user, 'reverse', note)
    flow(user, authz, run, action, note, on_submit=_submit, on_close=_release, amount=lambda o: Decimal(o.totals.get('net') or 0),
         on_approve=lambda o: None)
    return run


def post_run(user, run):
    on = run.period_end
    p = _posting(user, run.entity, f'payroll-run:{run.pk}:accrual', 'payroll_accrual', on, journal(run), run=run)
    for L in run.lines.exclude(status='hold'):
        for x in L.inputs.get('loans', []):
            l = EmployeeLoan.objects.select_for_update().get(pk=x['id'])
            LoanEvent.objects.get_or_create(source_key=f'payroll-run:{run.pk}:loan:{l.pk}',
                                            defaults={'loan': l, 'kind': 'recover', 'amount': -Decimal(x['amount']), 'on': on, 'run': run,
                                                      'note': f'Payroll {run.period_start:%b %Y}', 'actor': user})
            if outstanding(l) <= 0 and l.status == 'active':
                l.status, l.closed_at = 'closed', timezone.now()
                l.save(update_fields=['status', 'closed_at'])
    from .benefits_services import settle_by_payroll
    settle_by_payroll(user, run, [cid for L in run.lines.exclude(status='hold') for cid in L.inputs.get('claims', [])])
    run.status, run.posted_at, run.posted_by = 'posted', timezone.now(), user
    return p


def reverse_run(user, run, reason):
    acc_post = run.postings.get(kind='payroll_accrual')
    swapped = [{**r, 'debit': r['credit'], 'credit': r['debit']} for r in acc_post.entries]
    _posting(user, run.entity, f'payroll-run:{run.pk}:reversal', 'payroll_reversal', business_date(), swapped, run=run)
    for e in run.loan_events.filter(kind='recover'):
        LoanEvent.objects.get_or_create(source_key=f'{e.source_key}:reversed', defaults={'loan': e.loan, 'kind': 'reverse', 'amount': -e.amount, 'on': business_date(),
                                                                                       'run': run, 'note': f'Reversal: {reason}'[:300], 'actor': user})
        l = e.loan
        if l.status == 'closed' and outstanding(l) > 0:
            l.status, l.closed_at = 'active', None
            l.save(update_fields=['status', 'closed_at'])
    from .benefits_services import unsettle_payroll
    unsettle_payroll(run)  # claims go back to approved and are paid by the corrected run
    run.input_uses.all().delete()  # OT / loan months / claims are free for the corrected run
    run.status, run.reversed_at, run.reversal_reason = 'reversed', timezone.now(), reason.strip()


# ---- statutory exports ---------------------------------------------------------------------------------------------------
def ecr_lines(run):
    """EPFO ECR 2.0 text: UAN#~#Name#~#Gross#~#EPF wages#~#EPS wages#~#EDLI wages#~#EE share#~#EPS#~#ER diff#~#NCP days#~#Refund."""
    out = []
    for L in run.lines.exclude(status='hold').filter(pf_wages__gt=0).select_related('employee'):
        amt = {x['code']: Decimal(x['amount']) for x in L.deductions + L.employer}
        out.append('#~#'.join([L.employee.uan, L.employee.name.upper(), f'{rupee(L.gross)}', f'{rupee(L.pf_wages)}', f'{rupee(L.eps_wages if amt.get("eps") else 0)}',
                               f'{rupee(L.eps_wages)}', f'{rupee(amt.get("pf", 0))}', f'{rupee(amt.get("eps", 0))}', f'{rupee(amt.get("pf_er", 0))}',
                               f'{int(rupee(L.lop_days))}', '0']))
    return out


def esi_rows(run):
    out = []
    for L in run.lines.exclude(status='hold').filter(esi_wages__gt=0).select_related('employee'):
        amt = {x['code']: Decimal(x['amount']) for x in L.deductions + L.employer}
        out.append([L.employee.esic_no, L.employee.name, f'{L.paid_days.normalize():f}', f'{rupee(L.esi_wages)}', f'{amt.get("esi", 0)}', f'{amt.get("esi_er", 0)}'])
    return out


def bank_rows(run):
    return [[L.employee.code, L.employee.name, L.employee.bank_name, L.employee.bank_account, L.employee.ifsc, f'{rupee(L.net)}', L.slip_no or f'{run.document_no}/{L.employee.code}']
            for L in run.lines.exclude(status='hold').filter(net__gt=0).select_related('employee')]

