"""LB-01–07 labour services.

Lock order: project → worker / sheet / run / batch → lines. Amounts are server computed (2 dp half-up).
"""
import hashlib
import re
from collections import defaultdict
from datetime import datetime, timedelta, time
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from core.models import Project, Site
from core.services import DomainError, Forbidden, audit, bump, business_date, check_version, emit, next_document_no
from workflow import engine
from .models import (LabourTrade, LabourWorker, WorkerAssignment, LabourRate, AttendanceSheet, AttendanceLine, WageRun, WageLine,
                     PaymentBatch, PaymentLine, PaymentAttempt, CATEGORIES, WAGE_UNITS, ID_TYPES, GENDERS, PAY_MODES, SHIFTS, RESPONSIBILITY)

Z = Decimal('0')
EDITABLE = ('draft', 'returned', 'rejected')
SHIFT_TIMES = {'day': (time(8), time(16)), 'general': (time(9), time(17)), 'night': (time(20), time(4))}
DLR_TRADES = ['mason', 'carpenter', 'bar_bender', 'fitter', 'welder', 'electrician', 'operator', 'rigger', 'helper', 'unskilled', 'piling_crew',
              'stressing_crew', 'launching_crew', 'surveyor', 'supervisor', 'other']


def r2(v): return Decimal(v or 0).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
def s(v): return f'{Decimal(v).normalize():f}' if v is not None else None
def who(u): return (u.get_full_name() or u.username) if u else None


def need(authz, obj, action):
    if not authz.can(obj.RESOURCE, action, obj).allowed:
        raise Forbidden('Not permitted for this record')


def open_project(project):
    p = Project.objects.select_for_update().get(pk=project.pk)
    if p.status == 'closed':
        raise DomainError('This project is closed', code='PROJECT_CLOSED', status=409)
    return p


def stamp(obj, user, action, note='', data=None):
    obj.save()
    bump(obj, user)
    audit(f'{obj.RESOURCE}.{action}', obj, actor=user, reason=note, data=data or {})
    emit(f'{obj.RESOURCE}.{action}', f'{obj.RESOURCE}:{obj.pk}:{obj.version}:{action}',
         {'id': str(obj.pk), 'projectId': str(obj.project_id) if obj.project_id else None})
    return obj


def flow(user, authz, obj, action, note='', on_submit=None, on_approve=None, on_close=None):
    if action == 'submit' and obj.status in EDITABLE:
        need(authz, obj, 'submit')
        if on_submit: on_submit(obj)
        engine.submit(obj, user)
        obj.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and obj.status == 'in_review':
        if action != 'approve' and not (note or '').strip():
            raise DomainError('Record the reason', field_errors={'note': ['Required']})
        if action == 'approve' and on_approve and hasattr(on_approve, 'precheck'): on_approve.precheck(obj)
        outcome = engine.decide(obj, user, action, note, authz=authz)
        if outcome == 'approved':
            obj.approved_at = timezone.now()
            obj.status = 'approved'
            if on_approve: on_approve(obj)
        elif outcome in ('returned', 'rejected'):
            obj.status = outcome
            if on_close: on_close(obj, outcome)
    elif action == 'cancel' and obj.status in EDITABLE:
        need(authz, obj, 'edit_draft')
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
    if obj.status in EDITABLE and obj.created_by_id == user.pk and authz.can(obj.RESOURCE, 'submit', obj).allowed:
        out += ['submit', 'cancel']
    if obj.status == 'in_review' and engine.eligible_task(obj, user, authz)[0]:
        out += ['approve', 'return', 'reject']
    return out


def editable(user, authz, obj, version):
    need(authz, obj, 'edit_draft')
    check_version(obj, version)
    if obj.status not in EDITABLE: raise DomainError('Only drafts can be edited', code='INVALID_TRANSITION', status=409)
    if obj.created_by_id != user.pk: raise Forbidden('Only the maker can edit this draft')


def check_contractor(vendor, entity_id):
    if vendor is None: return None
    if str(vendor.entity_id) != str(entity_id) or vendor.vendor_type != 'contractor' or vendor.status != 'active':
        raise DomainError('Choose an active sub-contractor of this company', field_errors={'contractorId': ['Invalid']})
    return vendor


# ---- LB-02 trades -----------------------------------------------------------------------------------------------------
def _trade_fields(t, d):
    for k in ['code', 'name', 'category', 'skill_grade', 'wage_unit', 'dlr_trade', 'description', 'effective_date']:
        if k in d: setattr(t, k, d[k])
    t.code = re.sub(r'[^A-Z0-9_-]', '', (t.code or '').upper())
    t.name = (t.name or '').strip()
    if not t.code or not t.name: raise DomainError('Trade code and name are required', field_errors={'code': ['Required']})
    if t.category not in CATEGORIES: raise DomainError('Choose the minimum-wages skill category', field_errors={'category': ['Invalid']})
    if t.wage_unit not in WAGE_UNITS: raise DomainError('Choose day, hour or month wage unit', field_errors={'wageUnit': ['Invalid']})
    if t.dlr_trade and t.dlr_trade not in DLR_TRADES: raise DomainError('Unknown deployment trade', field_errors={'dlrTrade': ['Invalid']})
    clash = LabourTrade.objects.filter(entity_id=t.entity_id, code=t.code).exclude(status__in=['cancelled', 'rejected']).exclude(pk=t.pk)
    if clash.exists(): raise DomainError(f'Trade code {t.code} already exists in this company', code='DUPLICATE_TRADE', status=409, field_errors={'code': ['Duplicate']})


@transaction.atomic
def trade_create(user, authz, entity, d):
    t = LabourTrade(org=entity.org, entity=entity, created_by=user, updated_by=user, effective_date=business_date())
    need(authz, t, 'create_draft')
    _trade_fields(t, d)
    t.document_no = next_document_no(entity, t.DOC_TYPE)
    t.save()
    return stamp(t, user, 'create')


@transaction.atomic
def trade_update(user, authz, t, version, d):
    t = LabourTrade.objects.select_for_update().get(pk=t.pk)
    editable(user, authz, t, version)
    _trade_fields(t, d)
    return stamp(t, user, 'update')


@transaction.atomic
def trade_transition(user, authz, t, version, action, note):
    t = LabourTrade.objects.select_for_update().get(pk=t.pk)
    check_version(t, version)
    return flow(user, authz, t, action, note, on_submit=lambda o: _trade_fields(o, {}))


@transaction.atomic
def trade_archive(user, authz, t, version, reason):
    t = LabourTrade.objects.select_for_update().get(pk=t.pk)
    need(authz, t, 'archive')
    check_version(t, version)
    if t.status != 'approved': raise DomainError('Only an approved trade can be archived', code='INVALID_TRANSITION', status=409)
    if not (reason or '').strip(): raise DomainError('Record why the trade is obsolete', field_errors={'reason': ['Required']})
    active = LabourWorker.objects.filter(trade=t, status__in=['draft', 'returned', 'in_review', 'active']).count()
    if active: raise DomainError(f'{active} worker(s) still hold this trade; transfer them to another trade first', code='TRADE_IN_USE', status=409)
    t.status, t.archived_at, t.archive_reason = 'archived', timezone.now(), reason.strip()
    return stamp(t, user, 'archive', reason)


def usable_trade(trade, entity_id):
    if not trade or str(trade.entity_id) != str(entity_id) or trade.status != 'approved':
        raise DomainError('Choose an approved, non-archived trade', field_errors={'tradeId': ['Invalid']})
    return trade


# ---- LB-01 worker master ----------------------------------------------------------------------------------------------
def id_hash(org_id, id_type, number):
    norm = re.sub(r'[^A-Z0-9]', '', str(number or '').upper())
    return hashlib.sha256(f'{org_id}:{id_type}:{norm}'.encode()).hexdigest(), norm


def duplicates(org_id, name, mobile, exclude=None):
    q = Q()
    if mobile: q |= Q(mobile=mobile)
    if name: q |= Q(name__iexact=name.strip())
    if not q: return []
    qs = LabourWorker.objects.filter(org_id=org_id).filter(q).exclude(status__in=['cancelled', 'rejected']).select_related('project', 'contractor')
    if exclude: qs = qs.exclude(pk=exclude)
    return list(qs[:10])


def _worker_fields(w, d):
    for k in ['name', 'father_name', 'gender', 'birth_year', 'mobile', 'bocw_reg_no', 'bocw_valid_to', 'induction_on', 'induction_valid_to',
              'pay_mode', 'bank_last4', 'ifsc', 'upi_id', 'pf_applicable', 'uan', 'esi_applicable', 'active_from']:
        if k in d: setattr(w, k, d[k] if d[k] is not None or k in ('birth_year', 'bocw_valid_to', 'induction_on', 'induction_valid_to', 'active_from') else '')
    w.name = (w.name or '').strip()
    w.mobile = re.sub(r'\D', '', w.mobile or '')
    w.ifsc = (w.ifsc or '').strip().upper()
    if not w.name: raise DomainError('Worker name is required', field_errors={'name': ['Required']})
    if w.gender and w.gender not in GENDERS: raise DomainError('Invalid gender', field_errors={'gender': ['Invalid']})
    if w.mobile and not re.fullmatch(r'[6-9]\d{9}', w.mobile): raise DomainError('Enter a 10-digit Indian mobile', field_errors={'mobile': ['Invalid']})
    year = business_date().year
    if w.birth_year and not (year - 65 <= w.birth_year <= year - 18):
        raise DomainError('Worker must be 18–65 years old (no child labour on site)', field_errors={'birthYear': ['Out of range']})
    if w.pay_mode not in PAY_MODES: raise DomainError('Choose bank, UPI or cash', field_errors={'payMode': ['Invalid']})
    if w.bank_last4 and not re.fullmatch(r'\d{4}', w.bank_last4): raise DomainError('Bank account: last 4 digits only', field_errors={'bankLast4': ['Invalid']})
    if w.ifsc and not re.fullmatch(r'[A-Z]{4}0[A-Z0-9]{6}', w.ifsc): raise DomainError('Invalid IFSC', field_errors={'ifsc': ['Invalid']})
    if w.uan and not re.fullmatch(r'\d{12}', w.uan): raise DomainError('UAN is 12 digits', field_errors={'uan': ['Invalid']})
    if w.induction_on and w.induction_on > business_date(): raise DomainError('Induction date cannot be in the future', field_errors={'inductionOn': ['Future']})
    if w.induction_valid_to and w.induction_on and w.induction_valid_to < w.induction_on:
        raise DomainError('Induction validity ends before the induction', field_errors={'inductionValidTo': ['Invalid']})


def _assignment_target(w, d, project=None):
    """Validate project / site / trade / contractor for a worker (create or transfer)."""
    project = project or w.project
    site = d.get('site')
    if site is not None and site.project_id != project.pk: raise DomainError('Site does not belong to this project', field_errors={'siteId': ['Invalid']})
    trade = usable_trade(d.get('trade') or (w.trade if w.trade_id else None), project.entity_id)
    contractor = check_contractor(d['contractor'], project.entity_id) if 'contractor' in d else w.contractor
    return project, site, trade, contractor


@transaction.atomic
def worker_create(user, authz, project, d):
    p = open_project(project)
    w = LabourWorker(org=p.org, entity=p.entity, project=p, created_by=user, updated_by=user, id_type=d.get('id_type', ''))
    _, site, trade, contractor = _assignment_target(w, {'site': d.get('site'), 'trade': d.get('trade'), 'contractor': d.get('contractor')}, p)
    w.site, w.trade, w.contractor = site, trade, contractor
    need(authz, w, 'create_draft')
    if w.id_type not in ID_TYPES: raise DomainError('Choose the identity document type', field_errors={'idType': ['Invalid']})
    h, norm = id_hash(p.org_id, w.id_type, d.get('id_number'))
    if len(norm) < 4: raise DomainError('Enter the identity document number', field_errors={'idNumber': ['Required']})
    if w.id_type == 'aadhaar' and not re.fullmatch(r'\d{12}', norm): raise DomainError('Aadhaar is 12 digits', field_errors={'idNumber': ['Invalid']})
    dup = LabourWorker.objects.filter(org_id=p.org_id, id_hash=h).exclude(status__in=['cancelled', 'rejected']).select_related('project').first()
    if dup:
        raise DomainError(f'This identity is already registered as {dup.document_no} ({dup.name}, {dup.project.code if dup.project_id else "—"}); transfer that worker instead',
                          code='DUPLICATE_WORKER', status=409, field_errors={'idNumber': ['Duplicate']})
    w.id_hash, w.id_last4 = h, norm[-4:]
    _worker_fields(w, d)
    w.active_from = d.get('active_from') or business_date()
    w.document_no = next_document_no(p.entity, w.DOC_TYPE)
    w.save()
    return stamp(w, user, 'create')


@transaction.atomic
def worker_update(user, authz, w, version, d):
    w = LabourWorker.objects.select_for_update().get(pk=w.pk)
    editable(user, authz, w, version)
    if any(k in d for k in ('site', 'trade', 'contractor')):
        _, w.site, w.trade, w.contractor = _assignment_target(w, {'site': d.get('site', w.site), 'trade': d.get('trade') or w.trade,
                                                                  **({'contractor': d['contractor']} if 'contractor' in d else {})})
    _worker_fields(w, d)
    return stamp(w, user, 'update')


def _activate(w):
    if not w.induction_on:
        raise DomainError('Record the site safety induction before activation', code='INDUCTION_REQUIRED', status=409)
    if w.induction_valid_to and w.induction_valid_to < business_date():
        raise DomainError('Safety induction has expired; re-induct before activation', code='INDUCTION_EXPIRED', status=409)
    usable_trade(w.trade, w.entity_id)


_activate.precheck = _activate


@transaction.atomic
def worker_transition(user, authz, w, version, action, note):
    w = LabourWorker.objects.select_for_update().get(pk=w.pk)
    check_version(w, version)

    def approved(o):
        o.status = 'active'
        WorkerAssignment.objects.create(worker=o, project_id=o.project_id, site_id=o.site_id, trade_id=o.trade_id, contractor_id=o.contractor_id,
                                        effective_from=o.active_from or business_date(), kind='onboard', reason='Verified onboarding', by=user)
    return flow(user, authz, w, action, note, on_submit=_activate, on_approve=_with_precheck(approved, _activate))


def _with_precheck(fn, pre):
    fn.precheck = pre
    return fn


def current_assignment(w):
    return w.assignments.exclude(kind='deactivate').filter(effective_to__isnull=True).order_by('-effective_from').first()


def assignment_on(w, on):
    return (w.assignments.exclude(kind='deactivate').filter(effective_from__lte=on).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=on))
            .order_by('-effective_from').first())


def _effective(d, field='effective_from'):
    on = d.get(field)
    if not on: raise DomainError('Effective date is required', field_errors={'effectiveFrom': ['Required']})
    if on > business_date() + timedelta(days=31): raise DomainError('Effective date is too far ahead', field_errors={'effectiveFrom': ['Invalid']})
    reason = (d.get('reason') or '').strip()
    if not reason: raise DomainError('Record the reason', field_errors={'reason': ['Required']})
    return on, reason


def _confirmed_after(w, on, project_id=None):
    qs = AttendanceLine.objects.filter(worker=w, sheet__work_date__gte=on, sheet__status__in=['in_review', 'approved'])
    if project_id: qs = qs.filter(sheet__project_id=project_id)
    return qs.exists()


@transaction.atomic
def worker_transfer(user, authz, w, version, d):
    w = LabourWorker.objects.select_for_update().get(pk=w.pk)
    need(authz, w, 'transfer')
    check_version(w, version)
    if w.status != 'active': raise DomainError('Only an active worker can be transferred', code='INVALID_TRANSITION', status=409)
    on, reason = _effective(d)
    target = d.get('project') or w.project
    if str(target.org_id) != str(w.org_id) or str(target.entity_id) != str(w.entity_id):
        raise DomainError('Transfers stay within the same company', field_errors={'projectId': ['Invalid']})
    target = open_project(target)
    _, site, trade, contractor = _assignment_target(w, {'site': d.get('site'), 'trade': d.get('trade') or w.trade,
                                                        **({'contractor': d['contractor']} if 'contractor' in d else {})}, target)
    dummy = LabourWorker(org=w.org, entity=w.entity, project=target, site=site, created_by=w.created_by)
    need(authz, dummy, 'transfer')
    cur = current_assignment(w)
    if cur and on <= cur.effective_from: raise DomainError('Transfer date must be after the current assignment start', field_errors={'effectiveFrom': ['Too early']})
    if _confirmed_after(w, on, w.project_id) and (target.pk != w.project_id or contractor != w.contractor):
        raise DomainError('Submitted / confirmed attendance exists on or after this date at the current assignment', code='ATTENDANCE_AFTER_TRANSFER', status=409)
    if cur: cur.effective_to = on - timedelta(days=1); cur.save(update_fields=['effective_to'])
    WorkerAssignment.objects.create(worker=w, project=target, site=site, trade=trade, contractor=contractor, effective_from=on, kind='transfer', reason=reason, by=user)
    before = {'project': w.project.code, 'site': w.site.code if w.site_id else None, 'trade': w.trade.code, 'contractor': w.contractor.legal_name if w.contractor_id else None}
    w.project, w.site, w.trade, w.contractor = target, site, trade, contractor
    return stamp(w, user, 'transfer', reason, {'from': before, 'effectiveFrom': str(on)})


@transaction.atomic
def worker_deactivate(user, authz, w, version, d):
    w = LabourWorker.objects.select_for_update().get(pk=w.pk)
    need(authz, w, 'deactivate')
    check_version(w, version)
    if w.status != 'active': raise DomainError('Only an active worker can be deactivated', code='INVALID_TRANSITION', status=409)
    on, reason = _effective(d)
    if _confirmed_after(w, on): raise DomainError('Submitted / confirmed attendance exists on or after this date', code='ATTENDANCE_AFTER_EXIT', status=409)
    AttendanceLine.objects.filter(worker=w, sheet__work_date__gte=on, sheet__status__in=EDITABLE).delete()  # drop from open rosters
    cur = current_assignment(w)
    if cur: cur.effective_to = on - timedelta(days=1); cur.save(update_fields=['effective_to'])
    WorkerAssignment.objects.create(worker=w, project_id=w.project_id, site_id=w.site_id, trade_id=w.trade_id, contractor_id=w.contractor_id,
                                    effective_from=on, effective_to=on, kind='deactivate', reason=reason, by=user)
    w.status, w.deactivated_on, w.deactivation_reason = 'inactive', on, reason
    return stamp(w, user, 'deactivate', reason, {'effectiveFrom': str(on)})


@transaction.atomic
def worker_reactivate(user, authz, w, version, d):
    """Auditable correction route for a wrongly deactivated / returning worker."""
    w = LabourWorker.objects.select_for_update().get(pk=w.pk)
    need(authz, w, 'reactivate')
    check_version(w, version)
    if w.status != 'inactive': raise DomainError('Only an inactive worker can be reactivated', code='INVALID_TRANSITION', status=409)
    on, reason = _effective(d)
    if w.deactivated_on and on < w.deactivated_on: raise DomainError('Reactivation cannot precede the exit date', field_errors={'effectiveFrom': ['Too early']})
    _activate(w)
    open_project(w.project)
    WorkerAssignment.objects.create(worker=w, project_id=w.project_id, site_id=w.site_id, trade_id=w.trade_id, contractor_id=w.contractor_id,
                                    effective_from=on, kind='reactivate', reason=reason, by=user)
    w.status, w.deactivated_on, w.deactivation_reason = 'active', None, ''
    return stamp(w, user, 'reactivate', reason, {'effectiveFrom': str(on)})


@transaction.atomic
def worker_compliance(user, authz, w, version, d):
    """Renew BOCW registration / safety induction on an active worker (no re-approval; audited)."""
    w = LabourWorker.objects.select_for_update().get(pk=w.pk)
    need(authz, w, 'transfer')
    check_version(w, version)
    if w.status not in ('active', 'inactive'): raise DomainError('Use the draft form', code='INVALID_TRANSITION', status=409)
    keep = {k: d[k] for k in ['bocw_reg_no', 'bocw_valid_to', 'induction_on', 'induction_valid_to', 'pay_mode', 'bank_last4', 'ifsc', 'upi_id', 'mobile',
                              'pf_applicable', 'uan', 'esi_applicable'] if k in d}
    _worker_fields(w, keep)
    return stamp(w, user, 'compliance', '', {k: str(v) for k, v in keep.items() if k not in ('bank_last4', 'upi_id')})


def compliance_flags(w, on=None):
    on = on or business_date()
    soon = on + timedelta(days=30)
    out = []
    if not w.bocw_reg_no: out.append('BOCW_MISSING')
    elif w.bocw_valid_to and w.bocw_valid_to < on: out.append('BOCW_EXPIRED')
    elif w.bocw_valid_to and w.bocw_valid_to <= soon: out.append('BOCW_EXPIRING')
    if not w.induction_on: out.append('INDUCTION_MISSING')
    elif w.induction_valid_to and w.induction_valid_to < on: out.append('INDUCTION_EXPIRED')
    elif w.induction_valid_to and w.induction_valid_to <= soon: out.append('INDUCTION_EXPIRING')
    if w.pay_mode == 'bank' and not (w.bank_last4 and w.ifsc): out.append('NO_BANK')
    if w.pay_mode == 'upi' and not w.upi_id: out.append('NO_UPI')
    return out


# ---- LB-03 rates ------------------------------------------------------------------------------------------------------
def precedence(contractor_id, project_id, site_id):
    if contractor_id and site_id: return 6
    if contractor_id and project_id: return 5
    if contractor_id: return 4
    if site_id: return 3
    if project_id: return 2
    return 1


PRECEDENCE_LABEL = {6: 'Site + contractor', 5: 'Project + contractor', 4: 'Contractor', 3: 'Site', 2: 'Project', 1: 'Company default'}


def _rate_fields(r, d):
    for k in ['rate', 'unit', 'normal_hours', 'ot_multiplier', 'valid_from', 'valid_to', 'basis']:
        if k in d: setattr(r, k, d[k])
    if 'trade' in d: r.trade = d['trade']
    if 'contractor' in d: r.contractor = check_contractor(d['contractor'], r.entity_id)
    if 'project' in d: r.project = d['project']
    if 'site' in d: r.site = d['site']
    usable_trade(r.trade if r.trade_id else None, r.entity_id)
    if r.project_id and str(r.project.entity_id) != str(r.entity_id): raise DomainError('Project belongs to another company', field_errors={'projectId': ['Invalid']})
    if r.site_id and r.site.project_id != r.project_id: raise DomainError('Site does not belong to the chosen project', field_errors={'siteId': ['Invalid']})
    if r.unit not in WAGE_UNITS: raise DomainError('Choose day, hour or month', field_errors={'unit': ['Invalid']})
    if not r.rate or r.rate <= 0: raise DomainError('Rate must be positive', field_errors={'rate': ['Invalid']})
    if not (Decimal('1') <= Decimal(r.normal_hours) <= Decimal('12')): raise DomainError('Normal hours 1–12', field_errors={'normalHours': ['Invalid']})
    if not (Decimal('1') <= Decimal(r.ot_multiplier) <= Decimal('3')): raise DomainError('OT multiplier 1–3 (statutory 2×)', field_errors={'otMultiplier': ['Invalid']})
    if not r.valid_from: raise DomainError('Valid-from date is required', field_errors={'validFrom': ['Required']})
    if r.valid_to and r.valid_to < r.valid_from: raise DomainError('Valid-to is before valid-from', field_errors={'validTo': ['Invalid']})
    r.precedence = precedence(r.contractor_id, r.project_id, r.site_id)


def overlaps(r, statuses=('in_review', 'approved')):
    qs = LabourRate.objects.filter(entity_id=r.entity_id, trade_id=r.trade_id, contractor_id=r.contractor_id, project_id=r.project_id, site_id=r.site_id,
                                   status__in=statuses).exclude(pk=r.pk)
    if r.supersedes_id: qs = qs.exclude(pk=r.supersedes_id)
    qs = qs.filter(Q(valid_to__isnull=True) | Q(valid_to__gte=r.valid_from))
    if r.valid_to: qs = qs.filter(valid_from__lte=r.valid_to)
    return list(qs)


def minimum_wage(entity_id, project_id, category, on):
    from .models import MinimumWage
    qs = MinimumWage.objects.filter(entity_id=entity_id, category=category, valid_from__lte=on)
    return (qs.filter(project_id=project_id).order_by('-valid_from').first() if project_id else None) or qs.filter(project__isnull=True).order_by('-valid_from').first()


def per_day(r):
    return r.rate if r.unit == 'day' else r.rate * r.normal_hours if r.unit == 'hour' else r.rate / 26


def check_minimum_wage(r):
    """⭐ A rate card may not pay below the notified minimum wage of its skill category on its start date."""
    mw = minimum_wage(r.entity_id, r.project_id, r.trade.category, r.valid_from)
    if mw and per_day(r) < mw.per_day:
        raise DomainError(f'Below minimum wage: ₹{per_day(r):.2f}/day vs notified ₹{mw.per_day}/day for {r.trade.category.replace("_", " ")}'
                          f'{f" ({mw.reference})" if mw.reference else ""}', code='BELOW_MINIMUM_WAGE', status=409)


def _no_overlap(r):
    _rate_fields(r, {})
    check_minimum_wage(r)
    clash = overlaps(r)
    if clash:
        c = clash[0]
        raise DomainError(f'Overlaps {c.document_no} ({c.valid_from} → {c.valid_to or "open"}) at the same precedence ({PRECEDENCE_LABEL[r.precedence]})',
                          code='RATE_OVERLAP', status=409)
    if r.supersedes_id:
        old = LabourRate.objects.select_for_update().get(pk=r.supersedes_id)
        if r.valid_from <= old.valid_from: raise DomainError('A new version must start after the current version', field_errors={'validFrom': ['Too early']})
        consumed = WageLine.objects.filter(rate_card=old, run__status__in=['draft', 'returned', 'in_review', 'approved'],
                                           attendance__sheet__work_date__gte=r.valid_from).exists()
        if consumed: raise DomainError('Wages already consumed the current rate on or after this date', code='RATE_CONSUMED', status=409)


@transaction.atomic
def rate_create(user, authz, entity, d, supersedes=None):
    r = LabourRate(org=entity.org, entity=entity, created_by=user, updated_by=user, unit=d.get('unit') or 'day')
    if supersedes:
        old = supersedes
        r.trade, r.contractor, r.project, r.site, r.unit = old.trade, old.contractor, old.project, old.site, old.unit
        r.normal_hours, r.ot_multiplier, r.basis = old.normal_hours, old.ot_multiplier, old.basis
        r.supersedes, r.rate_version = old, old.rate_version + 1
        d = {k: v for k, v in d.items() if k not in ('trade', 'contractor', 'project', 'site')}
    _rate_fields(r, d)
    need(authz, r, 'create_draft')
    r.effective_date = r.valid_from
    r.document_no = next_document_no(entity, r.DOC_TYPE)
    r.save()
    return stamp(r, user, 'create')


@transaction.atomic
def rate_update(user, authz, r, version, d):
    r = LabourRate.objects.select_for_update().get(pk=r.pk)
    editable(user, authz, r, version)
    if r.supersedes_id: d = {k: v for k, v in d.items() if k not in ('trade', 'contractor', 'project', 'site')}
    _rate_fields(r, d)
    return stamp(r, user, 'update')


@transaction.atomic
def rate_transition(user, authz, r, version, action, note):
    r = LabourRate.objects.select_for_update().get(pk=r.pk)
    check_version(r, version)

    def approved(o):
        if o.supersedes_id:
            old = LabourRate.objects.select_for_update().get(pk=o.supersedes_id)
            if old.valid_to is None or old.valid_to >= o.valid_from:
                old.valid_to = o.valid_from - timedelta(days=1)
                stamp(old, user, 'superseded', f'Superseded by {o.document_no}')
    return flow(user, authz, r, action, note, on_submit=_no_overlap, on_approve=_with_precheck(approved, _no_overlap))


def resolve_rate(trade_id, contractor_id, project_id, site_id, on, entity_id):
    q = (LabourRate.objects.filter(entity_id=entity_id, trade_id=trade_id, status='approved', valid_from__lte=on)
         .filter(Q(valid_to__isnull=True) | Q(valid_to__gte=on))
         .filter(Q(contractor__isnull=True) | Q(contractor_id=contractor_id))
         .filter(Q(project__isnull=True) | Q(project_id=project_id))
         .filter(Q(site__isnull=True) | Q(site_id=site_id)))
    return q.order_by('-precedence', '-valid_from').first()


# ---- LB-04 attendance -------------------------------------------------------------------------------------------------
def _span(work_date, start, end):
    a = datetime.combine(work_date, start)
    b = datetime.combine(work_date, end)
    if b <= a: b += timedelta(days=1)
    return a, b


def line_span(line, sheet=None):
    sheet = sheet or line.sheet
    return _span(sheet.work_date, line.time_in or sheet.shift_start, line.time_out or sheet.shift_end)


def worker_block(w, sheet):
    """Reason a worker cannot be rostered on this sheet (None = ok)."""
    if w.status != 'active': return f'{w.name} is {w.status}; reactivate through the correction route first'
    if w.active_from and sheet.work_date < w.active_from: return f'{w.name} was not active on {sheet.work_date}'
    a = assignment_on(w, sheet.work_date)
    if not a or a.project_id != sheet.project_id: return f'{w.name} is not assigned to this project on {sheet.work_date}'
    if a.contractor_id != sheet.contractor_id: return f'{w.name} is assigned to a different contractor'
    if w.induction_valid_to and w.induction_valid_to < sheet.work_date: return f'{w.name}: safety induction expired on {w.induction_valid_to}'
    return None


def _hours(sheet, line, normal=Decimal('8')):
    if not line.present: return Z, Z
    a, b = line_span(line, sheet)
    if (b - a) > timedelta(hours=16): raise DomainError('A shift cannot exceed 16 hours', code='SHIFT_TOO_LONG')
    worked = Decimal((b - a).total_seconds()) / Decimal(3600)
    return r2(min(worked, normal)), r2(max(worked - normal, Z))


def _sheet_fields(sh, d):
    for k in ['work_date', 'shift', 'shift_start', 'shift_end', 'source', 'work_area', 'remarks']:
        if k in d and d[k] is not None: setattr(sh, k, d[k])
    if 'site' in d: sh.site = d['site']
    if 'contractor' in d: sh.contractor = check_contractor(d['contractor'], sh.entity_id)
    if sh.shift not in SHIFTS: raise DomainError('Choose day, night or general shift', field_errors={'shift': ['Invalid']})
    if not sh.shift_start or not sh.shift_end: sh.shift_start, sh.shift_end = SHIFT_TIMES[sh.shift]
    if sh.source not in ('qr_roster', 'manual'): raise DomainError('Invalid capture source', field_errors={'source': ['Invalid']})
    if not sh.site_id or sh.site.project_id != sh.project_id: raise DomainError('Choose a site of this project', field_errors={'siteId': ['Required']})
    if not sh.work_date or sh.work_date > business_date(): raise DomainError('Attendance date cannot be in the future', field_errors={'workDate': ['Future']})
    if sh.work_date < business_date() - timedelta(days=45): raise DomainError('Attendance older than 45 days needs a correction through payroll', field_errors={'workDate': ['Too old']})
    dup = (AttendanceSheet.objects.filter(project_id=sh.project_id, site_id=sh.site_id, contractor_id=sh.contractor_id, work_date=sh.work_date, shift=sh.shift)
           .exclude(status__in=['cancelled', 'rejected']).exclude(pk=sh.pk).first())
    if dup: raise DomainError(f'Roster {dup.document_no} already covers this site, contractor, date and shift', code='DUPLICATE_ROSTER', status=409)


@transaction.atomic
def sheet_create(user, authz, project, d):
    p = open_project(project)
    sh = AttendanceSheet(org=p.org, entity=p.entity, project=p, created_by=user, updated_by=user, work_date=d.get('work_date') or business_date(),
                         shift=d.get('shift') or 'day', shift_start=d.get('shift_start'), shift_end=d.get('shift_end'))
    sh.site = d.get('site')
    need(authz, sh, 'create_draft')
    _sheet_fields(sh, d)
    sh.effective_date = sh.work_date
    sh.document_no = next_document_no(p.entity, sh.DOC_TYPE)
    sh.save()
    if d.get('prefill', True): _prefill(sh)
    return stamp(sh, user, 'create')


def roster_candidates(sh):
    on = sh.work_date
    ids = (WorkerAssignment.objects.exclude(kind='deactivate').filter(project_id=sh.project_id, contractor_id=sh.contractor_id, effective_from__lte=on)
           .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=on)).filter(Q(site_id=sh.site_id) | Q(site__isnull=True)).values_list('worker_id', flat=True))
    return [w for w in LabourWorker.objects.filter(pk__in=set(ids), status='active').select_related('trade') if not worker_block(w, sh)]


def _prefill(sh):
    have = set(sh.lines.exclude(worker__isnull=True).values_list('worker_id', flat=True))
    for w in roster_candidates(sh):
        if w.pk in have: continue
        AttendanceLine.objects.create(sheet=sh, basis='roster', worker=w, trade=w.trade, trade_code=w.trade.code, trade_name=w.trade.name, category=w.trade.category,
                                      present=False, capture='manual')


@transaction.atomic
def sheet_update(user, authz, sh, version, d, rows=None):
    sh = AttendanceSheet.objects.select_for_update().get(pk=sh.pk)
    editable(user, authz, sh, version)
    _sheet_fields(sh, d)
    if rows is not None: _set_lines(sh, rows)
    return stamp(sh, user, 'update')


def _set_lines(sh, rows):
    seen, crews = set(), set()
    keep = []
    for i, d in enumerate(rows):
        basis = d.get('basis', 'roster')
        n = i + 1
        if basis == 'roster':
            w = d.get('worker')
            if not w or str(w.org_id) != str(sh.org_id): raise DomainError(f'Row {n}: choose a worker')
            if w.pk in seen: raise DomainError(f'Row {n}: {w.name} is listed twice', code='DUPLICATE_WORKER_LINE')
            seen.add(w.pk)
            if d.get('present', True):
                why = worker_block(w, sh)
                if why: raise DomainError(f'Row {n}: {why}', code='WORKER_BLOCKED', status=409)
            trade = w.trade
            headcount = 1
        elif basis == 'aggregate':
            trade = d.get('trade')
            usable_trade(trade, sh.entity_id)
            if trade.pk in crews: raise DomainError(f'Row {n}: one crew count per trade')
            crews.add(trade.pk)
            headcount = int(d.get('headcount') or 0)
            if headcount < 1 or headcount > 500: raise DomainError(f'Row {n}: crew headcount 1–500')
            if not (d.get('correction_reason') or '').strip():
                raise DomainError(f'Row {n}: record why this crew is counted without named attendance', field_errors={'correctionReason': ['Required']})
            w = None
        else:
            raise DomainError(f'Row {n}: invalid basis')
        capture = d.get('capture', 'manual')
        if capture not in ('qr', 'manual'): raise DomainError(f'Row {n}: invalid capture')
        reason = (d.get('correction_reason') or '').strip()
        old = AttendanceLine.objects.filter(sheet=sh, worker=w).first() if w else None
        if old and old.capture == 'qr' and (d.get('time_in') != old.time_in or d.get('time_out') != old.time_out or bool(d.get('present', True)) != old.present) and not reason:
            raise DomainError(f'Row {n}: QR-captured time changed; record the correction reason', field_errors={'correctionReason': ['Required']})
        if sh.source == 'qr_roster' and basis == 'roster' and capture == 'manual' and d.get('present', True) and not reason:
            raise DomainError(f'Row {n}: manual entry on a QR roster needs a correction reason', field_errors={'correctionReason': ['Required']})
        if old and old.capture == 'qr': capture = 'qr' if not reason else 'manual'
        line = AttendanceLine(sheet=sh, basis=basis, worker=w, trade=trade, trade_code=trade.code, trade_name=trade.name, category=trade.category,
                              present=bool(d.get('present', True)), time_in=d.get('time_in'), time_out=d.get('time_out'), headcount=headcount,
                              capture=capture, correction_reason=reason)
        line.hours, line.ot_hours = _hours(sh, line)
        if d.get('ot_hours') is not None and line.present:
            line.ot_hours = r2(d['ot_hours'])
        keep.append(line)
    named_trades = {l.trade_id for l in keep if l.basis == 'roster' and l.present}
    for l in keep:
        if l.basis == 'aggregate' and l.trade_id in named_trades:
            raise DomainError(f'{l.trade_name}: named workers are already marked; a crew count would double-count', code='DOUBLE_COUNT', status=409)
    sh.lines.all().delete()
    AttendanceLine.objects.bulk_create(keep)


@transaction.atomic
def _gps(lat, lng):
    from decimal import Decimal, InvalidOperation
    try: return (Decimal(str(lat)).quantize(Decimal('0.000001')), Decimal(str(lng)).quantize(Decimal('0.000001'))) if lat not in (None, '') and lng not in (None, '') else (None, None)
    except (InvalidOperation, ValueError): return None, None


def mark_location(sh, lat, lng):
    """Record where the supervisor marked / saved the roster (no block — shown to the approver)."""
    from hr.time_services import check_location
    lat, lng = _gps(lat, lng)
    loc, dist = check_location(sh.site, lat, lng)
    AttendanceSheet.objects.filter(pk=sh.pk).update(marked_lat=lat, marked_lng=lng, marked_location=loc, marked_distance_m=dist)
    sh.marked_lat, sh.marked_lng, sh.marked_location, sh.marked_distance_m = lat, lng, loc, dist
    return sh


def sheet_scan(user, authz, sh, worker, at, lat=None, lng=None):
    """QR scan (online or synced retry). The same worker on the same roster is one line: first scan = in, later = out."""
    sh = AttendanceSheet.objects.select_for_update().get(pk=sh.pk)
    need(authz, sh, 'edit_draft')
    if sh.status not in EDITABLE: raise DomainError('This roster is no longer open', code='INVALID_TRANSITION', status=409)
    why = worker_block(worker, sh)
    if why: raise DomainError(why, code='WORKER_BLOCKED', status=409)
    line = AttendanceLine.objects.filter(sheet=sh, worker=worker).first()
    if not line:
        line = AttendanceLine(sheet=sh, basis='roster', worker=worker, trade=worker.trade, trade_code=worker.trade.code, trade_name=worker.trade.name,
                              category=worker.trade.category, present=True, capture='qr', time_in=at)
    elif not line.present or not line.time_in:
        line.present, line.time_in, line.capture = True, at, 'qr'
    elif at != line.time_in and _span(sh.work_date, line.time_in, at)[1] - _span(sh.work_date, line.time_in, at)[0] >= timedelta(minutes=30):
        line.time_out = at
    if AttendanceLine.objects.filter(sheet=sh, basis='aggregate', trade=line.trade).exists():
        raise DomainError(f'{line.trade_name} is counted as a crew on this roster; remove the crew count first', code='DOUBLE_COUNT', status=409)
    line.hours, line.ot_hours = _hours(sh, line)
    from hr.time_services import check_location
    line.lat, line.lng = _gps(lat, lng)
    line.location, line.distance_m = check_location(sh.site, line.lat, line.lng)
    line.save()
    sh.updated_by = user
    bump(sh, user)
    return sh, line


def overlap_clashes(sh, statuses):
    out = []
    for l in sh.lines.filter(basis='roster', present=True).select_related('worker'):
        a, b = line_span(l, sh)
        others = (AttendanceLine.objects.filter(worker_id=l.worker_id, present=True, sheet__status__in=statuses,
                                                 sheet__work_date__range=(sh.work_date - timedelta(days=1), sh.work_date + timedelta(days=1)))
                  .exclude(sheet=sh).select_related('sheet', 'sheet__site'))
        for o in others:
            c, d = line_span(o)
            if a < d and c < b:
                out.append(f'{l.worker.name} already on {o.sheet.document_no} ({o.sheet.work_date} {o.sheet.shift}, {o.sheet.site.code if o.sheet.site_id else ""})')
    return out


CLRA_THRESHOLD = 20  # CLRA Act s.1(4)(b): a contractor employing 20+ workmen on any day needs a licence (Form VI)


def contractor_headcount(project_id, contractor_id, on, extra=None):
    """Present workmen of one contractor on a project for a date (submitted / confirmed rosters + the given sheet)."""
    n = AttendanceLine.objects.filter(sheet__project_id=project_id, sheet__contractor_id=contractor_id, sheet__work_date=on, present=True,
                                      sheet__status__in=['in_review', 'approved']).exclude(sheet=extra).aggregate(n=Sum('headcount'))['n'] or 0
    if extra is not None: n += sum(l.headcount for l in extra.lines.all() if l.present)
    return n


def clra_licence(contractor_id, on):
    from vendors.models import VendorComplianceDocument
    return (VendorComplianceDocument.objects.filter(vendor_id=contractor_id, document_type='labour_license', status='approved', valid_from__lte=on)
            .filter(Q(expires_on__isnull=True) | Q(expires_on__gte=on)).order_by('-valid_from').first())


def _clra_check(sh):
    if not sh.contractor_id: return
    n = contractor_headcount(sh.project_id, sh.contractor_id, sh.work_date, extra=sh)
    if n >= CLRA_THRESHOLD and not clra_licence(sh.contractor_id, sh.work_date):
        raise DomainError(f'{sh.contractor.legal_name} would have {n} workmen on {sh.work_date:%d %b %Y}; a valid CLRA licence (Form VI) is required at '
                          f'{CLRA_THRESHOLD}+ workmen — add it under Vendors → Compliance documents (type Labour licence)', code='CLRA_LICENCE_REQUIRED', status=409)


def _sheet_submit(sh):
    if not sh.lines.filter(present=True).exists(): raise DomainError('Mark at least one present worker or crew', code='EMPTY_ROSTER')
    _clra_check(sh)
    for l in sh.lines.filter(basis='roster', present=True).select_related('worker'):
        why = worker_block(l.worker, sh)
        if why: raise DomainError(why, code='WORKER_BLOCKED', status=409)
    clash = overlap_clashes(sh, ('in_review', 'approved'))
    if clash: raise DomainError('Overlapping shift: ' + '; '.join(clash[:5]), code='OVERLAPPING_SHIFT', status=409)


def _sheet_confirm(sh):
    _clra_check(sh)
    clash = overlap_clashes(sh, ('approved',))
    if clash: raise DomainError('Overlapping confirmed shift: ' + '; '.join(clash[:5]), code='OVERLAPPING_SHIFT', status=409)


@transaction.atomic
def sheet_transition(user, authz, sh, version, action, note):
    sh = AttendanceSheet.objects.select_for_update().get(pk=sh.pk)
    check_version(sh, version)
    open_project(sh.project)

    def approved(o):
        emit('labour_attendance.confirmed', f'labour_attendance:{o.pk}:confirmed',
             {'id': str(o.pk), 'projectId': str(o.project_id), 'siteId': str(o.site_id), 'date': str(o.work_date), 'shift': o.shift,
              'headcount': sheet_totals(o)['headcount']})
    return flow(user, authz, sh, action, note, on_submit=_sheet_submit, on_approve=_with_precheck(approved, _sheet_confirm))


def sheet_totals(sh):
    lines = list(sh.lines.all())
    present = [l for l in lines if l.present]
    return {'named': sum(1 for l in present if l.basis == 'roster'), 'absent': sum(1 for l in lines if not l.present),
            'crew': sum(l.headcount for l in present if l.basis == 'aggregate'),
            'headcount': sum(l.headcount for l in present), 'hours': s(sum((l.hours * l.headcount for l in present), Z)),
            'otHours': s(sum((l.ot_hours * l.headcount for l in present), Z)), 'manual': sum(1 for l in present if l.capture == 'manual' and l.correction_reason)}


# ---- LB-05 wage processing --------------------------------------------------------------------------------------------
def _run_fields(run, d):
    for k in ['period_from', 'period_to', 'responsibility', 'pf_pct', 'esi_pct', 'remarks']:
        if k in d and d[k] is not None: setattr(run, k, d[k])
    if 'contractor' in d: run.contractor = check_contractor(d['contractor'], run.entity_id)
    if run.responsibility not in RESPONSIBILITY: raise DomainError('Choose direct or contractor payment', field_errors={'responsibility': ['Invalid']})
    if not run.contractor_id and run.responsibility != 'direct': raise DomainError('Departmental labour is always paid directly', field_errors={'responsibility': ['Invalid']})
    if not run.period_from or not run.period_to or run.period_from > run.period_to: raise DomainError('Choose a valid wage period', field_errors={'periodTo': ['Invalid']})
    if run.period_to > business_date(): raise DomainError('Wage period cannot end in the future', field_errors={'periodTo': ['Future']})
    if (run.period_to - run.period_from).days > 30: raise DomainError('Wage period is at most one month (Payment of Wages Act)', field_errors={'periodTo': ['Too long']})
    if not (Z <= Decimal(run.pf_pct) <= Decimal('12')) or not (Z <= Decimal(run.esi_pct) <= Decimal('4')):
        raise DomainError('PF 0–12 %, ESI 0–4 %', field_errors={'pfPct': ['Invalid']})


@transaction.atomic
def run_create(user, authz, project, d):
    p = open_project(project)
    run = WageRun(org=p.org, entity=p.entity, project=p, created_by=user, updated_by=user)
    need(authz, run, 'create_draft')
    _run_fields(run, d)
    run.effective_date = run.period_to
    run.document_no = next_document_no(p.entity, run.DOC_TYPE)
    run.save()
    compute(run)
    return stamp(run, user, 'create')


@transaction.atomic
def run_update(user, authz, run, version, d):
    run = WageRun.objects.select_for_update().get(pk=run.pk)
    editable(user, authz, run, version)
    _run_fields(run, d)
    run.save()
    compute(run)
    return stamp(run, user, 'update')


def _release(run):
    AttendanceLine.objects.filter(wage_line__run=run).update(wage_line=None)


def compute(run):
    """Freeze approved attendance + effective rate cards into wage lines; unrated / unpayable rows are blocked and stay unconsumed."""
    _release(run)
    old_adj = {(l.worker_id, l.trade_id): (l.advance, l.other_deduction, l.deduction_note) for l in run.lines.all()}
    run.lines.all().delete()
    att = (AttendanceLine.objects.filter(sheet__project_id=run.project_id, sheet__contractor_id=run.contractor_id, sheet__status='approved',
                                         sheet__work_date__range=(run.period_from, run.period_to), present=True, wage_line__isnull=True)
           .select_related('sheet', 'worker', 'trade').order_by('sheet__work_date'))
    groups = defaultdict(list)
    for a in att:
        rate = resolve_rate(a.trade_id, run.contractor_id, run.project_id, a.sheet.site_id, a.sheet.work_date, run.entity_id)
        groups[(a.worker_id, a.trade_id, rate.pk if rate else None)].append((a, rate))
    gross = ded = net = Z
    blocked = 0
    for (worker_id, trade_id, rate_id), rows in groups.items():
        a0, rate = rows[0]
        w = a0.worker
        line = WageLine(run=run, worker=w, trade=a0.trade, trade_code=a0.trade_code, trade_name=a0.trade_name, category=a0.category,
                        headcount=max(l.headcount for l, _ in rows) if not w else 1)
        line.hours = sum((l.hours * l.headcount for l, _ in rows), Z)
        line.ot_hours = sum((l.ot_hours * l.headcount for l, _ in rows), Z)
        if not rate:
            line.exception = 'NO_RATE'
            line.exception_note = 'No approved rate on ' + ', '.join(sorted({str(l.sheet.work_date) for l, _ in rows}))[:250]
        elif not w and run.responsibility == 'direct':
            line.exception = 'CREW_DIRECT_PAY'
            line.exception_note = 'Crew counts have no named payee; mark named attendance for direct wages'
        elif w and run.responsibility == 'direct' and any(f in compliance_flags(w, run.period_to) for f in ('NO_BANK', 'NO_UPI')):
            line.exception = 'NO_PAYMENT_DETAILS'
            line.exception_note = f'{w.name}: add {w.pay_mode} details in the worker master'
        if rate:
            normal = Decimal(rate.normal_hours)
            line.rate_card, line.rate, line.unit, line.ot_multiplier = rate, rate.rate, rate.unit, rate.ot_multiplier
            line.days = r2(line.hours / normal)
            hourly = {'day': rate.rate / normal, 'hour': rate.rate, 'month': rate.rate / Decimal('26') / normal}[rate.unit]
            line.basic = r2(line.hours * hourly)
            line.ot_amount = r2(line.ot_hours * hourly * rate.ot_multiplier)
            line.gross = line.basic + line.ot_amount
        else:
            line.days = r2(line.hours / Decimal('8'))
        if w:
            line.pf = r2(line.basic * Decimal(run.pf_pct) / 100) if w.pf_applicable else Z
            line.esi = r2(line.gross * Decimal(run.esi_pct) / 100) if w.esi_applicable else Z
        adv = old_adj.get((worker_id, trade_id))
        if adv: line.advance, line.other_deduction, line.deduction_note = adv
        line.net = line.gross - line.pf - line.esi - line.advance - line.other_deduction
        if line.exception:
            blocked += 1
        else:
            if line.net < 0: line.exception, line.exception_note = 'NEGATIVE_NET', 'Deductions exceed earnings'
        line.save()
        if not line.exception:
            AttendanceLine.objects.filter(pk__in=[l.pk for l, _ in rows]).update(wage_line=line)
            gross += line.gross; ded += line.pf + line.esi + line.advance + line.other_deduction; net += line.net
        elif line.exception == 'NEGATIVE_NET':
            blocked += 1
    run.gross, run.deductions, run.net, run.blocked_lines = r2(gross), r2(ded), r2(net), blocked
    run.save()


@transaction.atomic
def run_adjust(user, authz, run, version, rows):
    """Exception review: advances / other deductions per line (draft only)."""
    run = WageRun.objects.select_for_update().get(pk=run.pk)
    editable(user, authz, run, version)
    by_id = {str(l.pk): l for l in run.lines.all()}
    for d in rows:
        l = by_id.get(str(d['line_id']))
        if not l: raise DomainError('Unknown wage line')
        adv, oth = r2(d.get('advance') or 0), r2(d.get('other_deduction') or 0)
        if adv < 0 or oth < 0: raise DomainError('Deductions cannot be negative')
        if (adv or oth) and not (d.get('note') or '').strip(): raise DomainError(f'{l.trade_name}: record the deduction reason', field_errors={'note': ['Required']})
        l.advance, l.other_deduction, l.deduction_note = adv, oth, (d.get('note') or '').strip()[:300]
        l.save(update_fields=['advance', 'other_deduction', 'deduction_note'])
    compute(run)
    return stamp(run, user, 'adjust')


@transaction.atomic
def run_recompute(user, authz, run, version):
    run = WageRun.objects.select_for_update().get(pk=run.pk)
    editable(user, authz, run, version)
    compute(run)
    return stamp(run, user, 'recompute')


def _run_submit(run):
    compute(run)
    if not run.lines.filter(exception='').exists(): raise DomainError('No rated wage lines in this period', code='EMPTY_WAGE_RUN', status=409)
    run.frozen_at = timezone.now()


@transaction.atomic
def run_transition(user, authz, run, version, action, note):
    run = WageRun.objects.select_for_update().get(pk=run.pk)
    check_version(run, version)

    def approved(o):
        if o.responsibility == 'direct':
            o.lines.filter(exception='').update(payable=True)
        emit('labour_wage.approved', f'labour_wage:{o.pk}:approved',
             {'id': str(o.pk), 'projectId': str(o.project_id), 'gross': str(o.gross), 'net': str(o.net), 'responsibility': o.responsibility,
              'accrual': 'wage_payable' if o.responsibility == 'direct' else 'memo_contractor_invoice'})

    def closed(o, outcome):
        if outcome in ('rejected', 'cancelled'): _release(o)
    return flow(user, authz, run, action, note, on_submit=_run_submit, on_approve=approved, on_close=closed)


def exception_queue(qs):
    return WageLine.objects.filter(run__in=qs, run__status__in=['draft', 'returned', 'in_review']).exclude(exception='').select_related('run', 'worker', 'run__project')


# ---- LB-06 payments ---------------------------------------------------------------------------------------------------
def reserved(wage_line, exclude_batch=None):
    qs = PaymentLine.objects.filter(wage_line=wage_line).exclude(batch__status__in=['cancelled', 'rejected'])
    if exclude_batch: qs = qs.exclude(batch=exclude_batch)
    return qs.aggregate(t=Sum('amount'))['t'] or Z


def outstanding(wage_line, exclude_batch=None):
    return wage_line.net - reserved(wage_line, exclude_batch)


def _batch_lines(b, rows):
    run = b.run
    if run.status != 'approved' or run.responsibility != 'direct':
        raise DomainError('Only approved direct-pay wage runs can be disbursed', code='NOT_PAYABLE', status=409)
    lines = {str(l.pk): l for l in run.lines.filter(payable=True).select_related('worker')}
    if not rows: rows = [{'wage_line_id': k, 'amount': None} for k in lines]
    out = []
    for d in rows:
        l = lines.get(str(d['wage_line_id']))
        if not l: raise DomainError('Choose payable wage lines of this run')
        bal = outstanding(l, b)
        amt = r2(d['amount']) if d.get('amount') is not None else bal
        if amt <= 0: continue
        if amt > bal: raise DomainError(f'{l.worker.name if l.worker_id else l.trade_name}: only ₹{bal} is outstanding', code='OVER_PAYMENT', status=409)
        if b.mode != 'cash' and l.worker and l.worker.pay_mode == 'cash': raise DomainError(f'{l.worker.name} is paid in cash; use a cash batch')
        out.append(PaymentLine(batch=b, wage_line=l, amount=amt))
    if not out: raise DomainError('Nothing outstanding to pay in this run', code='NOTHING_DUE', status=409)
    b.lines.all().delete()
    PaymentLine.objects.bulk_create(out)
    b.total = r2(sum(l.amount for l in out))


@transaction.atomic
def batch_create(user, authz, run, d, rows):
    run = WageRun.objects.select_for_update().get(pk=run.pk)
    b = PaymentBatch(org=run.org, entity=run.entity, project=run.project, run=run, created_by=user, updated_by=user, mode=d.get('mode') or 'bank',
                     pay_date=d.get('pay_date') or business_date(), bank_account=(d.get('bank_account') or '').strip(), remarks=d.get('remarks', ''))
    need(authz, b, 'create_draft')
    _batch_check(b)
    b.document_no = next_document_no(run.entity, b.DOC_TYPE)
    b.save()
    _batch_lines(b, rows)
    return stamp(b, user, 'create')


def _batch_check(b):
    if b.mode not in PAY_MODES: raise DomainError('Choose bank, UPI or cash', field_errors={'mode': ['Invalid']})
    if b.mode != 'cash' and not b.bank_account: raise DomainError('Name the company debit account', field_errors={'bankAccount': ['Required']})
    if b.pay_date < b.run.period_to: raise DomainError('Payment date cannot precede the wage period end', field_errors={'payDate': ['Too early']})


@transaction.atomic
def batch_update(user, authz, b, version, d, rows=None):
    b = PaymentBatch.objects.select_for_update().get(pk=b.pk)
    editable(user, authz, b, version)
    for k in ['mode', 'pay_date', 'bank_account', 'remarks']:
        if k in d: setattr(b, k, d[k])
    _batch_check(b)
    if rows is not None: _batch_lines(b, rows)
    return stamp(b, user, 'update')


@transaction.atomic
def batch_transition(user, authz, b, version, action, note):
    b = PaymentBatch.objects.select_for_update().get(pk=b.pk)
    check_version(b, version)

    def check(o):
        for pl in o.lines.select_related('wage_line'):
            if pl.amount > outstanding(pl.wage_line, o): raise DomainError('Another batch already covers part of this obligation', code='OVER_PAYMENT', status=409)
    return flow(user, authz, b, action, note, on_submit=check, on_approve=_with_precheck(lambda o: None, check))


@transaction.atomic
def batch_outcome(user, authz, b, version, line_id, outcome, reference, reason):
    """Record the bank / provider result. Only a success attempt moves money to paid; failures stay due and may be retried."""
    b = PaymentBatch.objects.select_for_update().get(pk=b.pk)
    need(authz, b, 'reconcile')
    check_version(b, version)
    if b.status not in ('approved', 'part_disbursed'): raise DomainError('Approve the batch before recording outcomes', code='INVALID_TRANSITION', status=409)
    pl = b.lines.select_for_update().filter(pk=line_id).select_related('wage_line').first()
    if not pl: raise DomainError('Unknown payment line')
    if pl.state == 'success': raise DomainError('This obligation is already paid', code='ALREADY_PAID', status=409)
    if outcome not in ('success', 'failed'): raise DomainError('Outcome must be success or failed')
    reference, reason = (reference or '').strip(), (reason or '').strip()
    if outcome == 'success':
        if not reference: raise DomainError('Record the UTR / bank reference / cash voucher', field_errors={'reference': ['Required']})
        if b.mode != 'cash' and PaymentAttempt.objects.filter(line__batch__org_id=b.org_id, outcome='success', reference__iexact=reference).exists():
            raise DomainError('This bank reference is already used', code='DUPLICATE_REFERENCE', status=409)
    elif not reason:
        raise DomainError('Record the failure reason', field_errors={'reason': ['Required']})
    n = pl.attempts.count() + 1
    PaymentAttempt.objects.create(line=pl, attempt_no=n, outcome=outcome, reference=reference, reason=reason, by=user)
    pl.state = outcome
    pl.save(update_fields=['state'])
    if outcome == 'success':
        wl = WageLine.objects.select_for_update().get(pk=pl.wage_line_id)
        wl.paid = r2(wl.paid + pl.amount)
        wl.save(update_fields=['paid'])
    states = list(b.lines.values_list('state', flat=True))
    b.paid_total = r2(b.lines.filter(state='success').aggregate(t=Sum('amount'))['t'] or 0)
    b.status = 'disbursed' if all(x == 'success' for x in states) else ('part_disbursed' if 'success' in states else 'approved')
    return stamp(b, user, f'payment_{outcome}', reason or reference, {'line': str(pl.pk), 'attempt': n})


# ---- LB-07 site-wise contractor labour count ------------------------------------------------------------------------
def labour_count(project, site=None, contractor='*', date_from=None, date_to=None):
    from projects.models import Dpr, DprResource
    from contracts.models import LabourReport
    date_to = date_to or business_date()
    date_from = date_from or date_to
    lines = (AttendanceLine.objects.filter(sheet__project=project, sheet__status='approved', sheet__work_date__range=(date_from, date_to), present=True)
             .select_related('sheet', 'sheet__site', 'sheet__contractor'))
    if site: lines = lines.filter(sheet__site=site)
    if contractor != '*': lines = lines.filter(sheet__contractor_id=contractor)
    rows = {}
    for l in lines:
        sh = l.sheet
        k = (sh.work_date, sh.shift, sh.site_id, sh.contractor_id, l.trade_code)
        r = rows.setdefault(k, {'date': sh.work_date, 'shift': sh.shift, 'siteId': str(sh.site_id), 'site': sh.site.code if sh.site_id else '',
                                'contractorId': str(sh.contractor_id) if sh.contractor_id else None,
                                'contractor': sh.contractor.legal_name if sh.contractor_id else 'Departmental', 'trade': l.trade_code, 'tradeName': l.trade_name,
                                'workers': set(), 'aggregate': 0, 'hours': Z})
        if l.basis == 'roster': r['workers'].add(l.worker_id)
        else: r['aggregate'] += l.headcount
        r['hours'] += l.hours * l.headcount
    dpr = defaultdict(int)
    for x in DprResource.objects.filter(dpr__project=project, dpr__status='approved', dpr__report_date__range=(date_from, date_to), kind='manpower').select_related('dpr'):
        if site and x.dpr.site_id != site.pk: continue
        dpr[(x.dpr.report_date, x.dpr.shift, x.dpr.site_id)] += x.count
    dlr = defaultdict(int)
    for rep in LabourReport.objects.filter(project=project, status='approved', report_date__range=(date_from, date_to)).prefetch_related('lines'):
        dlr[(rep.report_date, rep.shift, rep.vendor_id)] += sum(l.approved_count for l in rep.lines.all())
    out, by_day = [], defaultdict(set)
    totals = defaultdict(lambda: {'confirmed': 0, 'aggregate': 0})
    for k in sorted(rows, key=lambda k: (k[0], k[1], rows[k]['site'], rows[k]['contractor'], k[4])):
        r = rows[k]
        by_day[(r['date'], r['shift'], r['siteId'])] |= r['workers']
        t = totals[(r['date'], r['shift'], r['siteId'])]
        t['confirmed'] += len(r['workers']); t['aggregate'] += r['aggregate']
        out.append({**{x: y for x, y in r.items() if x != 'workers'}, 'confirmed': len(r['workers']), 'hours': s(r['hours'])})
    recon = []
    for (d, sh, sid), t in sorted(totals.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2])):
        site_obj = Site.objects.filter(pk=sid).first()
        dpr_n = dpr.get((d, sh, site_obj.pk if site_obj else None), 0)
        total = len(by_day[(d, sh, sid)]) + t['aggregate']
        recon.append({'date': d, 'shift': sh, 'siteId': sid, 'site': site_obj.code if site_obj else '', 'confirmed': len(by_day[(d, sh, sid)]),
                      'aggregate': t['aggregate'], 'total': total, 'dprManpower': dpr_n, 'variance': total - dpr_n})
    return {'rows': out, 'reconciliation': recon,
            'dlr': [{'date': d, 'shift': sh, 'contractorId': str(v), 'approved': n} for (d, sh, v), n in sorted(dlr.items(), key=lambda kv: (kv[0][0], kv[0][1]))],
            'summary': {'confirmed': sum(len(v) for v in by_day.values()), 'aggregate': sum(t['aggregate'] for t in totals.values()),
                        'uniqueWorkers': len(set().union(*by_day.values())) if by_day else 0}}
