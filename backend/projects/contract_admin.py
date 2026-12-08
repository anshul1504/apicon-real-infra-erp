"""Govt contract administration: contract terms, EOT & LD, IE/AE inspections, mobilisation / machinery advance
recovery and index-based price variation. All values INR.

LD     : delay = forecast (or actual) completion − revised completion (original + EOT days granted *without* LD);
         LD = contract value × rate% × delay units (days or started weeks), capped at cap% of contract value.
Advance: expected cumulative recovery at cumulative work value W = amount × clamp((W/CV − s%) ÷ (e% − s%), 0, 1).
PV     : per component  0.85-style adjustment = R × (1 − fixed%) × weight% × (Ic − Io) / Io  (index of the work month
         vs base index); the computation and indices are frozen into the claim at submission.
"""
import math
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core.models import Project
from core.services import DomainError, audit, business_date, check_version, emit, next_document_no
from workflow import engine

from .models import (AdvanceRecovery, ClientAgreement, ContractAdvance, ContractSecurity, ContractTerms, DprDelay, EotClaim,
                     InspectionObservation, InspectionVisit, LdEntry, PriceIndex, PriceVariationClaim)

EDITABLE = ('draft', 'returned', 'rejected')
OPEN = ('draft', 'returned', 'in_review')
EOT_CAUSES = ['client_delay', 'drawing', 'row_land', 'utility_shifting', 'force_majeure', 'variation', 'other']
Q2 = Decimal('0.01')


def r2(v):
    return Decimal(v).quantize(Q2, rounding=ROUND_HALF_UP)


def deny(msg='Not permitted'):
    from rest_framework.exceptions import PermissionDenied
    raise PermissionDenied(msg)


def need(authz, obj, action):
    if not authz.can(obj.RESOURCE, action, obj).allowed:
        deny()


def agreement_of(project):
    a = ClientAgreement.objects.filter(project=project, status='approved').first()
    if not a:
        raise DomainError('Approve the signed client agreement first', code='NO_AGREEMENT', status=409)
    return a


def terms_of(project):
    return ContractTerms.objects.filter(project=project, status='approved').first()


def new_doc(user, authz, project, model, **fields):
    project = Project.objects.select_for_update().get(pk=project.pk)
    obj = model(org_id=project.org_id, entity_id=project.entity_id, project=project, created_by=user, updated_by=user, **fields)
    need(authz, obj, 'create_draft')
    if project.status == 'closed':
        raise DomainError('This project is closed', code='PROJECT_CLOSED', status=409)
    return obj


def save_new(obj, user):
    obj.document_no = next_document_no(obj.project.entity, obj.DOC_TYPE)
    obj.save()
    audit(f'{obj.RESOURCE}.create', obj, actor=user)
    return obj


def flow(user, authz, obj, action, note='', on_submit=None, on_approve=None, amount=None):
    """Standard maker → checker flow; returns after saving and auditing."""
    if action == 'submit' and obj.status in EDITABLE:
        need(authz, obj, 'submit')
        if on_submit:
            on_submit(obj)
        engine.submit(obj, user, amount=amount)
        obj.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and obj.status == 'in_review':
        if action != 'approve' and not note.strip():
            raise DomainError('Record the reason', field_errors={'note': ['Required']})
        outcome = engine.decide(obj, user, action, note, authz=authz)
        if outcome == 'approved' and on_approve:
            on_approve(obj)
        if outcome in ('approved', 'returned', 'rejected'):
            obj.status = outcome
    elif action == 'cancel' and obj.status in EDITABLE:
        need(authz, obj, 'edit_draft')
        obj.status = 'cancelled'
    else:
        return False
    obj.version += 1
    obj.updated_by = user
    obj.save()
    audit(f'{obj.RESOURCE}.{action}', obj, actor=user, reason=note)
    emit(f'{obj.RESOURCE}.{action}', f'{obj.RESOURCE}:{obj.pk}:{obj.version}', {'id': str(obj.pk)})
    return True


def editable(authz, model, obj, version):
    o = model.objects.select_for_update().get(pk=obj.pk)
    check_version(o, version)
    if o.status not in EDITABLE:
        raise DomainError('Only a draft can be edited', code='NOT_EDITABLE', status=409)
    need(authz, o, 'edit_draft')
    return o


# ---- contract terms --------------------------------------------------------------------------------------------
TERM_FIELDS = ['ld_basis', 'ld_rate_pct', 'ld_cap_pct', 'mob_advance_pct', 'machinery_advance_pct', 'advance_interest_pct', 'recovery_start_pct',
               'recovery_end_pct', 'retention_pct', 'dlp_months', 'pv_fixed_pct', 'pv_base_date', 'pv_components', 'notes']


def _check_terms(t):
    if t.ld_basis not in ('day', 'week'):
        raise DomainError('LD basis is per day or per week', field_errors={'ldBasis': ['Invalid']})
    for f in ('ld_rate_pct', 'ld_cap_pct', 'mob_advance_pct', 'machinery_advance_pct', 'advance_interest_pct', 'recovery_start_pct', 'recovery_end_pct', 'retention_pct', 'pv_fixed_pct'):
        if not (Decimal('0') <= getattr(t, f) <= Decimal('100')):
            raise DomainError('Percentages must be 0–100', field_errors={f: ['Invalid']})
    if t.recovery_end_pct <= t.recovery_start_pct:
        raise DomainError('Recovery must end after it starts', field_errors={'recoveryEndPct': ['Must exceed start']})
    comps, total = t.pv_components or [], Decimal('0')
    codes = set()
    for c in comps:
        if not c.get('code') or not c.get('series') or Decimal(str(c.get('weight', 0))) <= 0 or Decimal(str(c.get('baseIndex', 0))) <= 0:
            raise DomainError('Each price-variation component needs code, index series, weight and base index', field_errors={'pvComponents': ['Invalid']})
        if c['code'] in codes:
            raise DomainError('Duplicate price-variation component', field_errors={'pvComponents': ['Duplicate']})
        codes.add(c['code'])
        total += Decimal(str(c['weight']))
    if comps and total + t.pv_fixed_pct != Decimal('100'):
        raise DomainError(f'Fixed {t.pv_fixed_pct}% + component weights {total}% must equal 100%', code='PV_WEIGHTS', field_errors={'pvComponents': ['Weights']})
    if comps and not t.pv_base_date:
        raise DomainError('Set the price-variation base date (index month)', field_errors={'pvBaseDate': ['Required']})


@transaction.atomic
def terms_create(user, authz, project, data):
    if ContractTerms.objects.filter(project=project, status__in=OPEN).exists():
        raise DomainError('Continue the open contract-terms revision', code='TERMS_OPEN', status=409)
    prev = terms_of(project)
    t = new_doc(user, authz, project, ContractTerms, agreement=agreement_of(project), revision=(prev.revision + 1) if prev else 0)
    if prev:
        for f in TERM_FIELDS:
            setattr(t, f, getattr(prev, f))
    for f in TERM_FIELDS:
        if f in data:
            setattr(t, f, data[f])
    _check_terms(t)
    return save_new(t, user)


@transaction.atomic
def terms_update(user, authz, t, version, data):
    t = editable(authz, ContractTerms, t, version)
    for f in TERM_FIELDS:
        if f in data:
            setattr(t, f, data[f])
    _check_terms(t)
    t.version += 1
    t.updated_by = user
    t.save()
    return t


@transaction.atomic
def terms_transition(user, authz, t, action, version, note=''):
    t = ContractTerms.objects.select_for_update().get(pk=t.pk)
    check_version(t, version)

    def approve(o):
        prev = ContractTerms.objects.filter(project=o.project, status='approved').exclude(pk=o.pk).first()
        if prev:
            prev.status = 'superseded'
            prev.save(update_fields=['status'])
        o.approved_at = timezone.now()
    if not flow(user, authz, t, action, note, on_submit=_check_terms, on_approve=approve):
        raise DomainError('Invalid transition', code='INVALID_TRANSITION', status=409)
    return t


# ---- EOT & LD ---------------------------------------------------------------------------------------------------
def hindrances(project, frm, to):
    rows = DprDelay.objects.filter(dpr__project=project, dpr__status='approved', dpr__report_date__gte=frm, dpr__report_date__lte=to) \
        .values('category').annotate(h=Sum('hours_lost')).order_by('-h')
    days = DprDelay.objects.filter(dpr__project=project, dpr__status='approved', dpr__report_date__gte=frm, dpr__report_date__lte=to) \
        .values('dpr__report_date').distinct().count()
    return {'from': str(frm), 'to': str(to), 'reportedDays': days, 'byCategory': [{'category': r['category'], 'hours': f"{r['h'].normalize():f}"} for r in rows]}


@transaction.atomic
def eot_create(user, authz, project, data):
    a = agreement_of(project)
    e = new_doc(user, authz, project, EotClaim, agreement=a, cause=data['cause'], hindrance_from=data['hindrance_from'], hindrance_to=data['hindrance_to'],
                claimed_days=data['claimed_days'], justification=(data['justification'] or '').strip())
    if e.cause not in EOT_CAUSES:
        raise DomainError('Choose the cause of delay', field_errors={'cause': ['Invalid']})
    if e.hindrance_to < e.hindrance_from or e.hindrance_from < a.commencement_date or e.hindrance_from > business_date():
        raise DomainError('Hindrance period must be within the contract and not in the future', code='INVALID_DATES')
    if e.claimed_days < 1 or e.claimed_days > (e.hindrance_to - e.hindrance_from).days + 1:
        raise DomainError('Claimed days cannot exceed the hindrance period', code='EOT_DAYS', field_errors={'claimedDays': ['Too many']})
    if not e.justification:
        raise DomainError('State the justification', field_errors={'justification': ['Required']})
    return save_new(e, user)


@transaction.atomic
def eot_transition(user, authz, e, action, version, note='', **data):
    e = EotClaim.objects.select_for_update().get(pk=e.pk)
    check_version(e, version)

    def submit(o):
        o.hindrance_snapshot = hindrances(o.project, o.hindrance_from, o.hindrance_to)
    if flow(user, authz, e, action, note, on_submit=submit):
        return e
    if action == 'submit_client' and e.status == 'approved':
        need(authz, e, 'edit_draft')
        if not data.get('client_ref') or not data.get('on'):
            raise DomainError('Record the client letter reference and date', field_errors={'clientRef': ['Required']})
        e.client_ref, e.submitted_to_client_on, e.status = data['client_ref'], data['on'], 'with_client'
    elif action == 'decision' and e.status == 'with_client':
        need(authz, e, 'edit_draft')
        g = data.get('granted_days')
        if g is None or g < 0 or g > e.claimed_days or not data.get('decision_ref') or not data.get('on'):
            raise DomainError('Record granted days (0 to claimed), the decision letter and its date', code='EOT_DECISION')
        if data['on'] < e.submitted_to_client_on:
            raise DomainError('Decision cannot precede submission', code='INVALID_DATES')
        e.granted_days, e.with_ld, e.with_pv = g, bool(data.get('with_ld')), bool(data.get('with_pv', True))
        e.decision_ref, e.decided_on = data['decision_ref'], data['on']
        e.status = 'rejected_by_client' if g == 0 else 'granted' if g == e.claimed_days else 'partly_granted'
    else:
        raise DomainError('Invalid EOT transition', code='INVALID_TRANSITION', status=409)
    e.version += 1
    e.updated_by = user
    e.save()
    audit(f'eot.{action}', e, actor=user, reason=note, data={k: str(v) for k, v in data.items()})
    return e


@transaction.atomic
def ld_record(user, authz, project, kind, amount, bill_ref, on, note=''):
    if not authz.check('eot', 'edit_draft', entity_id=project.entity_id, project_id=project.pk).allowed:
        deny()
    if kind not in ('levied', 'withheld', 'released') or amount <= 0 or not bill_ref.strip() or on > business_date():
        raise DomainError('Record kind, positive amount, bill reference and a past date', code='LD_INVALID')
    held = ld_balance(project)
    if kind == 'released' and amount > held['withheld']:
        raise DomainError('Cannot release more than is withheld', code='LD_OVER_RELEASE', status=409)
    e = LdEntry.objects.create(project=project, kind=kind, amount=amount, bill_ref=bill_ref.strip(), on=on, note=note[:1000], actor=user)
    audit('ld.record', None, actor=user, org_id=project.org_id, object_type='projects.ldentry', object_id=str(e.pk), data={'kind': kind, 'amount': str(amount)})
    return e


def ld_balance(project):
    t = {k: LdEntry.objects.filter(project=project, kind=k).aggregate(s=Sum('amount'))['s'] or Decimal('0') for k in ('levied', 'withheld', 'released')}
    return {'levied': t['levied'], 'withheld': t['withheld'] - t['released'], 'released': t['released']}


def ld_position(project, forecast_finish=None):
    from .schedule import current
    a = ClientAgreement.objects.filter(project=project, status='approved').first()
    t = terms_of(project)
    if not a:
        return None
    granted = EotClaim.objects.filter(project=project, status__in=['granted', 'partly_granted'])
    free = sum(e.granted_days for e in granted if not e.with_ld)
    with_ld = sum(e.granted_days for e in granted if e.with_ld)
    revised = a.completion_date + timedelta(days=free)
    cur = current(project)
    forecast = forecast_finish or (cur.finish_date if cur else None)
    delay = max((forecast - revised).days, 0) if forecast else 0
    out = {'contractValue': a.contract_value, 'originalCompletion': a.completion_date, 'eotWithoutLd': free, 'eotWithLd': with_ld,
           'revisedCompletion': revised, 'forecastCompletion': forecast, 'delayDays': delay, 'terms': bool(t)}
    if t:
        units = delay if t.ld_basis == 'day' else math.ceil(delay / 7)
        raw = r2(a.contract_value * t.ld_rate_pct / 100 * units)
        cap = r2(a.contract_value * t.ld_cap_pct / 100)
        out.update({'ldBasis': t.ld_basis, 'ldRatePct': t.ld_rate_pct, 'ldUnits': units, 'ldUncapped': raw, 'ldCap': cap, 'projectedLd': min(raw, cap), 'capped': raw > cap})
    out.update(ld_balance(project))
    return out


# ---- IE / AE inspections -----------------------------------------------------------------------------------------
@transaction.atomic
def visit_create(user, authz, project, data, observations):
    v = new_doc(user, authz, project, InspectionVisit, visit_date=data['visit_date'], inspector=data['inspector'].strip(), inspector_org=data['inspector_org'],
                kind=data['kind'], wbs=data.get('wbs'), location=(data.get('location') or '').strip(), summary=data.get('summary') or '',
                letter_ref=(data.get('letter_ref') or '').strip(), hold_point_released=data.get('hold_point_released'))
    if v.visit_date > business_date():
        raise DomainError('Visit date cannot be in the future', code='INVALID_DATES')
    if v.wbs and v.wbs.project_id != project.pk:
        raise DomainError('WBS of another project', code='WBS_SCOPE')
    if v.kind == 'hold_point' and v.hold_point_released is None:
        raise DomainError('Record whether the hold point was released', field_errors={'holdPointReleased': ['Required']})
    save_new(v, user)
    for i, o in enumerate(observations, start=1):
        if o['severity'] not in ('minor', 'major', 'critical') or not o['description'].strip():
            raise DomainError('Each observation needs a severity and description', field_errors={'observations': ['Invalid']})
        if o['severity'] != 'minor' and not o.get('due_date'):
            raise DomainError('Major / critical observations need a compliance due date', field_errors={'observations': ['Due date']})
        InspectionObservation.objects.create(visit=v, seq=i, severity=o['severity'], description=o['description'].strip(),
                                             required_action=(o.get('required_action') or '').strip(), due_date=o.get('due_date'))
    v.status = 'recorded'
    v.save(update_fields=['status'])
    return v


@transaction.atomic
def observation_act(user, authz, obs, action, text, ref=''):
    obs = InspectionObservation.objects.select_for_update().select_related('visit').get(pk=obs.pk)
    v = obs.visit
    if action == 'respond':
        need(authz, v, 'respond')
        if obs.status == 'closed' or not text.strip():
            raise DomainError('Record the compliance response', field_errors={'text': ['Required']})
        obs.response, obs.responded_by, obs.responded_at, obs.status = text.strip(), user, timezone.now(), 'responded'
    elif action == 'close':
        need(authz, v, 'close')
        if obs.status != 'responded' or not (ref or '').strip():
            raise DomainError('Close a responded observation with the IE / AE acceptance reference', code='CLOSURE_REF', status=409)
        if obs.responded_by_id == user.pk:
            raise DomainError('The responder cannot close their own observation', code='SELF_APPROVAL', status=403)
        obs.closure_ref, obs.closed_by, obs.closed_at, obs.status = ref.strip(), user, timezone.now(), 'closed'
    else:
        raise DomainError('Invalid action', code='INVALID_TRANSITION', status=409)
    obs.save()
    if not v.observations.exclude(status='closed').exists():
        v.status = 'closed'
        v.save(update_fields=['status'])
    audit(f'ie_inspection.{action}', v, actor=user, data={'seq': obs.seq})
    return obs


# ---- advances ----------------------------------------------------------------------------------------------------------
def expected_recovery(adv, cv, work_value):
    s, e = adv.recovery_start_pct / 100, adv.recovery_end_pct / 100
    frac = (Decimal(work_value) / cv - s) / (e - s) if cv else Decimal('0')
    return r2(adv.amount * min(max(frac, Decimal('0')), Decimal('1')))


@transaction.atomic
def advance_create(user, authz, project, data):
    a, t = agreement_of(project), terms_of(project)
    if not t:
        raise DomainError('Approve the contract terms first', code='NO_TERMS', status=409)
    adv = new_doc(user, authz, project, ContractAdvance, kind=data['kind'], amount=data['amount'], received_on=data['received_on'],
                  client_ref=data['client_ref'].strip(), security=data.get('security'), interest_pct=t.advance_interest_pct,
                  recovery_start_pct=t.recovery_start_pct, recovery_end_pct=t.recovery_end_pct)
    limit = a.contract_value * (t.mob_advance_pct if adv.kind == 'mobilisation' else t.machinery_advance_pct) / 100
    taken = ContractAdvance.objects.filter(project=project, kind=adv.kind).exclude(status__in=['cancelled', 'rejected']).aggregate(s=Sum('amount'))['s'] or 0
    if adv.kind not in ('mobilisation', 'machinery') or adv.amount <= 0:
        raise DomainError('Choose mobilisation or machinery and a positive amount', field_errors={'amount': ['Invalid']})
    if taken + adv.amount > limit:
        raise DomainError(f'Exceeds the {adv.kind} advance limit of ₹{r2(limit):,} under the contract terms', code='ADVANCE_LIMIT', status=409)
    if adv.security and (adv.security.project_id != project.pk or adv.security.status not in ('active',)):
        raise DomainError('Link an active security instrument of this project', code='SECURITY_SCOPE')
    if adv.received_on > business_date():
        raise DomainError('Receipt date cannot be in the future', code='INVALID_DATES')
    return save_new(adv, user)


@transaction.atomic
def advance_transition(user, authz, adv, action, version, note=''):
    adv = ContractAdvance.objects.select_for_update().get(pk=adv.pk)
    check_version(adv, version)
    if not flow(user, authz, adv, action, note, amount=adv.amount):
        raise DomainError('Invalid transition', code='INVALID_TRANSITION', status=409)
    return adv


def advance_position(adv):
    rec = adv.recoveries.aggregate(p=Sum('principal'), i=Sum('interest'))
    p = rec['p'] or Decimal('0')
    last = adv.recoveries.order_by('-bill_date', '-at').first()
    expected = last.expected_cumulative if last else Decimal('0')
    return {'recovered': p, 'interestRecovered': rec['i'] or Decimal('0'), 'outstanding': adv.amount - p, 'expectedToDate': expected,
            'shortfall': max(expected - p, Decimal('0')), 'lastWorkValue': last.cumulative_work_value if last else None}


@transaction.atomic
def advance_recover(user, authz, adv, bill_ref, bill_date, work_value, principal, interest=Decimal('0')):
    adv = ContractAdvance.objects.select_for_update().get(pk=adv.pk)
    need(authz, adv, 'recover')
    if adv.status != 'approved':
        raise DomainError('Only an approved advance is recovered', code='NOT_APPROVED', status=409)
    cv = adv.project and ClientAgreement.objects.get(project=adv.project, status='approved').contract_value
    pos = advance_position(adv)
    if principal < 0 or interest < 0 or principal > pos['outstanding']:
        raise DomainError('Recovery cannot exceed the outstanding advance', code='OVER_RECOVERY', status=409)
    if pos['lastWorkValue'] is not None and work_value < pos['lastWorkValue']:
        raise DomainError('Cumulative work value cannot go down between bills', code='WORK_VALUE_BACKWARDS', status=409)
    if bill_date > business_date():
        raise DomainError('Bill date cannot be in the future', code='INVALID_DATES')
    if AdvanceRecovery.objects.filter(advance=adv, bill_ref=bill_ref.strip()).exists():
        raise DomainError('This bill is already recorded for the advance', code='DUPLICATE_BILL', status=409)
    r = AdvanceRecovery.objects.create(advance=adv, bill_ref=bill_ref.strip(), bill_date=bill_date, cumulative_work_value=work_value, principal=principal,
                                       interest=interest, expected_cumulative=expected_recovery(adv, cv, work_value), actor=user)
    audit('contract_advance.recover', adv, actor=user, data={'bill': r.bill_ref, 'principal': str(principal)})
    return r


# ---- price variation ----------------------------------------------------------------------------------------------
def index_value(org_id, series, month):
    return PriceIndex.objects.filter(org_id=org_id, series=series, month=month).first()


def pv_compute(terms, period, work_value):
    base_month = terms.pv_base_date.strftime('%Y-%m')
    rows, total, missing = [], Decimal('0'), []
    adjustable = work_value * (100 - terms.pv_fixed_pct) / 100
    for c in terms.pv_components:
        io = Decimal(str(c['baseIndex']))
        ic = index_value(terms.org_id, c['series'], period)
        if not ic:
            missing.append(f"{c['series']} {period}")
            continue
        amt = r2(work_value * Decimal(str(c['weight'])) / 100 * (ic.value - io) / io)
        rows.append({'code': c['code'], 'name': c.get('name', c['code']), 'series': c['series'], 'weightPct': str(c['weight']), 'baseIndex': str(io),
                     'baseMonth': base_month, 'currentIndex': f'{ic.value.normalize():f}', 'indexSource': ic.source, 'amount': str(amt)})
        total += amt
    return {'period': period, 'workValue': str(work_value), 'fixedPct': str(terms.pv_fixed_pct), 'adjustableValue': str(r2(adjustable)),
            'components': rows, 'missing': missing, 'total': str(r2(total)),
            'formula': 'Σ R × weight% × (Ic − Io) ÷ Io over adjustable components (fixed portion not adjusted)'}


@transaction.atomic
def index_add(user, authz, org, series, month, value, source):
    if not any(authz.check('price_variation', 'create_draft', entity_id=g.entity_id).allowed for g in authz.grantables):
        deny()
    if value <= 0 or not source.strip() or not series.strip():
        raise DomainError('Series, positive value and source are required', field_errors={'value': ['Invalid']})
    if PriceIndex.objects.filter(org=org, series=series.strip().upper(), month=month).exists():
        raise DomainError('This index month is already recorded; published indices are not overwritten', code='DUPLICATE_INDEX', status=409)
    return PriceIndex.objects.create(org=org, series=series.strip().upper(), month=month, value=value, source=source.strip(), created_by=user)


@transaction.atomic
def pv_create(user, authz, project, period, bill_ref, work_value, excluded_note=''):
    t = terms_of(project)
    if not t or not t.pv_components:
        raise DomainError('Approved contract terms with a price-variation clause are required', code='NO_PV_CLAUSE', status=409)
    if work_value <= 0:
        raise DomainError('Work value must be positive', field_errors={'workValue': ['Invalid']})
    if period < t.pv_base_date.strftime('%Y-%m'):
        raise DomainError('Period precedes the base date', code='INVALID_DATES')
    c = new_doc(user, authz, project, PriceVariationClaim, terms=t, period=period, bill_ref=bill_ref.strip(), work_value=work_value, excluded_note=excluded_note[:1000])
    if PriceVariationClaim.objects.filter(project=project, period=period).exclude(status__in=['cancelled', 'rejected']).exists():
        raise DomainError('A price-variation claim exists for this period', code='DUPLICATE_PERIOD', status=409)
    c.computation = pv_compute(t, period, work_value)
    c.amount = Decimal(c.computation['total'])
    return save_new(c, user)


@transaction.atomic
def pv_transition(user, authz, c, action, version, note=''):
    c = PriceVariationClaim.objects.select_for_update().get(pk=c.pk)
    check_version(c, version)

    def submit(o):
        o.computation = pv_compute(o.terms, o.period, o.work_value)
        if o.computation['missing']:
            raise DomainError('Index values missing: ' + ', '.join(o.computation['missing']), code='INDEX_MISSING', status=409)
        o.amount = Decimal(o.computation['total'])
    if not flow(user, authz, c, action, note, on_submit=submit, amount=abs(c.amount)):
        raise DomainError('Invalid transition', code='INVALID_TRANSITION', status=409)
    return c
