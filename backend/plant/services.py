"""MC-01–10 plant services.

Lock order: machine → booking / log / downtime / repair / service / work order → stock warehouse → bin → lot.
Availability is always derived (refresh) from status, open downtime, holding repairs and dispatched bookings.
Meter readings only move forward through verified logs; a lower or abnormal reading needs a reviewed meter reset.
"""
import re
from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from assets.services import need, stamp, flow, with_precheck, transitions, editable, org_user, check_vendor, check_place, r2, s, who, EDITABLE
from core.services import DomainError, Forbidden, audit, business_date, check_version, emit, next_document_no
from workflow import engine
from .models import (Machine, MachineRental, MachineSpec, MachineBooking, MeterReset, MachineLog, MachineDowntime, FuelIssue, RepairJob, RepairPart,
                     ServiceRecord, MachineWorkOrder, CATEGORY_INFO, OWNERSHIP, RATE_BASIS, METER_UNITS, FUEL_TYPES, SEVERITY, CAUSES, RESET_KINDS,
                     READINESS, JOB_TYPES, OPEN_BOOKING, OPEN_DOWN, REPAIR_DONE, DEFAULT_CHECKLIST, HEAVY_LIFT_CHECKLIST)

Z = Decimal('0')
HOLDING = ('in_review', 'approved', 'in_progress', 'completed')


def ist(): return ZoneInfo(settings.DISPLAY_TIME_ZONE)
def local_date(dt): return timezone.localtime(dt, ist()).date() if dt else None
def fmt(dt): return timezone.localtime(dt, ist()).strftime('%d %b %H:%M') if dt else '—'
def q1(v): return Decimal(v or 0).quantize(Decimal('0.1'))
def mtr(v): return f'{Decimal(v).quantize(Decimal("0.1"))}' if v is not None else None
def bad(msg, field, code='VALIDATION', status=422): return DomainError(msg, code=code, status=status, field_errors={field: [msg]})


def lock(m): return Machine.objects.select_for_update().get(pk=m.pk)


# ---- availability, compliance and service due ----------------------------------------------------------------------------
def holding_repair(m): return m.repairs.filter(holds_machine=True, status__in=HOLDING).first()
def open_downtime(m): return m.downtimes.filter(status__in=OPEN_DOWN).first()


def refresh(m):
    if m.status == 'retired': a = 'retired'
    elif m.status != 'active': a = 'inactive'
    elif open_downtime(m): a = 'breakdown'
    elif holding_repair(m): a = 'maintenance'
    elif m.bookings.filter(status='dispatched').exists(): a = 'dispatched'
    else: a = 'available'
    if a != m.availability:
        Machine.objects.filter(pk=m.pk).update(availability=a)
        m.availability = a
    return a


def service_state(m, today=None):
    """MC-09 next due by meter and / or calendar, with the basis that triggered it."""
    today = today or business_date()
    nm = no = None
    if m.service_interval_hours:
        nm = q1((m.last_service_meter if m.last_service_meter is not None else Z) + m.service_interval_hours)
    if m.service_interval_days and m.last_service_on:
        no = m.last_service_on + timedelta(days=m.service_interval_days)
    state, basis = 'ok', []
    if nm is not None:
        if m.current_meter >= nm: state = 'overdue'; basis.append('meter')
        elif m.current_meter >= nm - Decimal(m.service_interval_hours) * Decimal('0.1'): state = 'due'; basis.append('meter')
    if no:
        if today >= no: state = 'overdue'; basis.append('calendar')
        elif today >= no - timedelta(days=7):
            if state != 'overdue': state = 'due'
            basis.append('calendar')
    if not (nm or no): state = 'not_planned'
    return {'nextMeter': mtr(nm), 'nextOn': no, 'state': state, 'basis': basis,
            'remaining': mtr(nm - m.current_meter) if nm is not None else None}


def flags(m, today=None):
    today = today or business_date()
    out = []
    if m.status != 'active': return out
    def cert(key, required, valid_to, warn=30):
        if not required and not valid_to: return
        if not valid_to or valid_to < today: out.append(f'{key}_expired')
        elif valid_to <= today + timedelta(days=warn): out.append(f'{key}_due')
    cert('load_test', m.load_test_required, m.load_test_valid_to)
    cert('fitness', m.fitness_required, m.fitness_valid_to)
    cert('insurance', False, m.insurance_valid_to)
    if m.ownership == 'rented' and m.rental_to:
        if m.rental_to < today: out.append('rental_expired')
        elif m.rental_to <= today + timedelta(days=15): out.append('rental_expiring')
    st = service_state(m, today)['state']
    if st in ('due', 'overdue'): out.append(f'service_{st}')
    if not m.active_spec_id: out.append('no_spec')
    if m.availability in ('breakdown', 'maintenance'): out.append(m.availability)
    return out


def cert_check(m, on):
    if m.load_test_required and (not m.load_test_valid_to or m.load_test_valid_to < on):
        raise DomainError(f'{m.code}: load-test certificate is missing or expires before {on:%d %b %Y} — renew it (competent person / third-party test) first',
                          code='LOAD_TEST_EXPIRED', status=409)
    if m.fitness_required and (not m.fitness_valid_to or m.fitness_valid_to < on):
        raise DomainError(f'{m.code}: RTO fitness certificate is missing or expires before {on:%d %b %Y}', code='FITNESS_EXPIRED', status=409)
    if m.insurance_valid_to and m.insurance_valid_to < on:
        raise DomainError(f'{m.code}: insurance expires before {on:%d %b %Y}', code='INSURANCE_EXPIRED', status=409)


def outside_rental(m, start, end):
    return m.ownership == 'rented' and (local_date(start) < m.rental_from or local_date(end) > m.rental_to)


def slot_check(m, start, end, exclude=None, operator=None):
    """MC-04 transaction-safe guard: caller holds the machine row lock, so two confirmations cannot both pass."""
    if m.status != 'active': raise DomainError(f'{m.code} is not an active machine', code='MACHINE_INACTIVE', status=409)
    if not start or not end or end <= start: raise bad('End must be after start', 'endAt')
    if end - start > timedelta(days=62): raise bad('Book at most 62 days in one slot', 'endAt')
    d = open_downtime(m)
    if d: raise DomainError(f'{m.code} is under breakdown ({d.document_no}) — return it to service before booking / dispatch', code='MACHINE_DOWN', status=409)
    r = holding_repair(m)
    if r: raise DomainError(f'{m.code} is held for repair ({r.document_no})', code='MACHINE_IN_REPAIR', status=409)
    cert_check(m, local_date(end))
    clash = MachineBooking.objects.filter(machine=m, status__in=OPEN_BOOKING, start_at__lt=end, end_at__gt=start).exclude(pk=exclude).first()
    if clash:
        raise DomainError(f'{m.code} is already booked {fmt(clash.start_at)} – {fmt(clash.end_at)} ({clash.document_no})', code='SLOT_OVERLAP', status=409,
                          field_errors={'startAt': ['Overlaps another booking']})
    if operator:
        busy = MachineBooking.objects.filter(operator=operator, status__in=OPEN_BOOKING, start_at__lt=end, end_at__gt=start).exclude(pk=exclude).first()
        if busy: raise DomainError(f'{who(operator)} is already rostered on {busy.machine.code} ({busy.document_no}) in this slot', code='OPERATOR_BUSY', status=409,
                                   field_errors={'operatorId': ['Busy']})


# ---- MC-01 / MC-03 machine master ----------------------------------------------------------------------------------------
TEXT = {'code', 'name', 'agreement_ref', 'make', 'model_no', 'serial_no', 'registration_no', 'load_test_cert', 'insurance_policy', 'notes'}
MACHINE_FIELDS = ['code', 'name', 'category', 'ownership', 'asset', 'vendor', 'agreement_ref', 'rental_from', 'rental_to', 'rental_rate', 'rate_basis',
                  'cost_rate', 'make', 'model_no', 'serial_no', 'registration_no', 'year', 'custodian', 'meter_unit', 'current_meter', 'load_test_required',
                  'load_test_cert', 'load_test_valid_to', 'fitness_required', 'fitness_valid_to', 'insurance_policy', 'insurance_valid_to',
                  'service_interval_hours', 'service_interval_days', 'last_service_meter', 'last_service_on', 'notes', 'project', 'site']
DETAIL_FIELDS = ['project', 'site', 'custodian', 'cost_rate', 'load_test_cert', 'load_test_valid_to', 'fitness_valid_to', 'insurance_policy',
                 'insurance_valid_to', 'service_interval_hours', 'service_interval_days', 'registration_no', 'notes']


def _set(obj, d, allowed, text=TEXT):
    for k in allowed:
        if k in d: setattr(obj, k, d[k] if d[k] is not None or k not in text else '')


def _machine_fields(m, d, allowed=MACHINE_FIELDS):
    _set(m, d, allowed)
    m.code = re.sub(r'[^A-Z0-9/_-]', '', (m.code or '').upper())
    m.name = (m.name or '').strip()
    if not m.code or not m.name: raise bad('Machine code and name are required', 'code')
    if m.category not in CATEGORY_INFO: raise bad('Choose a machine category', 'category')
    if m.ownership not in OWNERSHIP: raise bad('Choose owned or rented', 'ownership')
    if m.meter_unit not in METER_UNITS: raise bad('Meter unit must be hours or km', 'meterUnit')
    if m.rate_basis not in RATE_BASIS: raise bad('Choose the rate basis', 'rateBasis')
    if not m.project_id: raise bad('Choose the home project / plant yard', 'projectId')
    check_place(m)
    if m.custodian_id and str(m.custodian.org_id) != str(m.org_id): raise bad('Custodian must belong to this organisation', 'custodianId')
    if m.ownership == 'owned':
        m.vendor, m.agreement_ref, m.rental_from, m.rental_to, m.rental_rate = None, '', None, None, None
        if not m.asset_id: raise DomainError('Link the owned machine to its record in the asset register (one accounting identity)', code='ASSET_REQUIRED',
                                             field_errors={'assetId': ['Required']})
        a = m.asset
        if str(a.entity_id) != str(m.entity_id): raise bad('Asset belongs to another company', 'assetId')
        if a.status not in ('approved', 'active'): raise bad('The asset must be finance-verified before it is registered as a machine', 'assetId', 'ASSET_NOT_VERIFIED', 409)
        clash = Machine.objects.filter(asset_id=a.pk).exclude(status__in=['cancelled', 'rejected', 'retired']).exclude(pk=m.pk).first()
        if clash: raise bad(f'Asset {a.tag} is already machine {clash.code}', 'assetId', 'ASSET_ALREADY_LINKED', 409)
        m.make, m.model_no, m.serial_no = m.make or a.make, m.model_no or a.model_no, m.serial_no or a.serial_no
    else:
        m.asset = None
        if not m.vendor_id: raise bad('Choose the hiring vendor', 'vendorId')
        check_vendor(m.vendor, m.entity_id)
        if not (m.agreement_ref or '').strip(): raise bad('Hire agreement / work order reference is required', 'agreementRef')
        if not m.rental_from or not m.rental_to or m.rental_to < m.rental_from: raise bad('Give the rental validity (from – to)', 'rentalTo')
        if not m.rental_rate or Decimal(m.rental_rate) <= 0: raise bad('Hire rate is required', 'rentalRate')
    if m.cost_rate is None: m.cost_rate = Z
    if Decimal(m.cost_rate) < 0: raise bad('Rate cannot be negative', 'costRate')
    if m.current_meter is None or Decimal(m.current_meter) < 0: raise bad('Opening meter reading cannot be negative', 'currentMeter')
    if m.year and (m.year < 1960 or m.year > business_date().year): raise bad('Year of manufacture looks wrong', 'year')
    info = CATEGORY_INFO[m.category]
    if info[1]: m.load_test_required = True
    if info[2]: m.fitness_required = True
    clash = Machine.objects.filter(entity_id=m.entity_id, code=m.code).exclude(status__in=['cancelled', 'rejected']).exclude(pk=m.pk)
    if clash.exists(): raise bad(f'Machine code {m.code} already exists in this company', 'code', 'DUPLICATE_CODE', 409)


def _save_unique(obj, names, msg, field):
    try:
        with transaction.atomic(): obj.save()
    except IntegrityError as e:
        if not any(n in str(e) for n in names): raise
        raise bad(msg, field, 'DUPLICATE', 409)


@transaction.atomic
def machine_create(user, authz, entity, d):
    cat = d.get('category') or 'other'
    m = Machine(org=entity.org, entity=entity, created_by=user, updated_by=user, effective_date=business_date(),
                meter_unit=CATEGORY_INFO.get(cat, CATEGORY_INFO['other'])[3])
    for k in ('project', 'site'):
        if d.get(k): setattr(m, k, d[k])
    need(authz, m, 'create_draft')
    _machine_fields(m, d)
    m.document_no = next_document_no(entity, m.DOC_TYPE)
    _save_unique(m, ['unique_machine_code', 'one_machine_per_asset'], 'Machine code or asset already registered', 'code')
    return stamp(m, user, 'create')


@transaction.atomic
def machine_update(user, authz, m, version, d):
    m = lock(m)
    editable(user, authz, m, version)
    _machine_fields(m, d)
    return stamp(m, user, 'update')


@transaction.atomic
def machine_transition(user, authz, m, version, action, note):
    m = lock(m)
    check_version(m, version)

    def submit(o):
        _machine_fields(o, {})
        if o.ownership == 'rented' and o.rental_to < business_date():
            raise DomainError('The hire agreement has already expired — renew it before activation', code='RENTAL_EXPIRED', status=409)

    def activate(o):
        o.status, o.meter_on = 'active', business_date()
        if o.last_service_meter is None: o.last_service_meter = o.current_meter
        if not o.last_service_on: o.last_service_on = business_date()
        if o.ownership == 'rented':
            MachineRental.objects.create(machine=o, kind='initial', vendor=o.vendor, agreement_ref=o.agreement_ref, valid_from=o.rental_from,
                                         valid_to=o.rental_to, rate=o.rental_rate, rate_basis=o.rate_basis, created_by=user, note='Activation')
    flow(user, authz, m, action, note, on_submit=submit, on_approve=with_precheck(activate, lambda o: _machine_fields(o, {})))
    refresh(m)
    return m


@transaction.atomic
def machine_details(user, authz, m, version, d):
    """Operational upkeep on an active machine (deployment, custodian, certificates, service plan). Ownership stays frozen."""
    m = lock(m)
    need(authz, m, 'maintain')
    check_version(m, version)
    if m.status != 'active': raise DomainError('Details can be maintained on an active machine only', code='INVALID_TRANSITION', status=409)
    before = {k: str(getattr(m, k + '_id' if k in ('custodian', 'project', 'site') else k)) for k in DETAIL_FIELDS if k in d}
    _set(m, d, DETAIL_FIELDS)
    if not m.project_id: raise bad('Home project is required', 'projectId')
    check_place(m)
    if m.custodian_id and str(m.custodian.org_id) != str(m.org_id): raise bad('Custodian must belong to this organisation', 'custodianId')
    return stamp(m, user, 'details', d.get('reason', ''), {'before': before})


@transaction.atomic
def machine_renew(user, authz, m, version, d):
    """MC-03 renewal: new agreement window appended to the rental history; earlier agreements are never rewritten."""
    m = lock(m)
    need(authz, m, 'renew')
    check_version(m, version)
    if m.status != 'active' or m.ownership != 'rented': raise DomainError('Only an active rented machine can be renewed', code='INVALID_TRANSITION', status=409)
    ref, frm, to, rate = (d.get('agreement_ref') or '').strip(), d.get('rental_from') or (m.rental_to + timedelta(days=1)), d.get('rental_to'), d.get('rental_rate') or m.rental_rate
    if not ref: raise bad('Renewal agreement reference is required', 'agreementRef')
    if not to or to <= m.rental_to: raise bad(f'New validity must extend beyond {m.rental_to:%d %b %Y}', 'rentalTo')
    if frm > to: raise bad('From must be before to', 'rentalFrom')
    if not rate or Decimal(rate) <= 0: raise bad('Hire rate is required', 'rentalRate')
    MachineRental.objects.create(machine=m, kind='renewal', vendor=m.vendor, agreement_ref=ref, valid_from=frm, valid_to=to, rate=rate,
                                 rate_basis=d.get('rate_basis') or m.rate_basis, note=(d.get('note') or '')[:500], created_by=user)
    before = {'agreementRef': m.agreement_ref, 'rentalTo': str(m.rental_to), 'rate': s(m.rental_rate)}
    m.agreement_ref, m.rental_to, m.rental_rate = ref, to, rate
    if m.rental_from > frm: m.rental_from = frm
    if d.get('rate_basis') in RATE_BASIS: m.rate_basis = d['rate_basis']
    return stamp(m, user, 'renew', d.get('note', ''), {'before': before})


@transaction.atomic
def machine_retire(user, authz, m, version, reason):
    m = lock(m)
    need(authz, m, 'retire')
    check_version(m, version)
    if m.status != 'active': raise DomainError('Only an active machine can be retired', code='INVALID_TRANSITION', status=409)
    if not (reason or '').strip(): raise bad('Record why the machine is retired / de-hired', 'reason')
    if m.bookings.filter(status__in=OPEN_BOOKING).exists() or m.work_orders.filter(status__in=['in_review', 'approved', 'dispatched']).exists():
        raise DomainError('Close or release open bookings / work orders first', code='OPEN_BOOKINGS', status=409)
    if m.repairs.exclude(status__in=REPAIR_DONE + ('draft', 'returned')).exists():
        raise DomainError('Close the open repair job first', code='OPEN_REPAIR', status=409)
    m.status, m.retired_at, m.retire_reason = 'retired', timezone.now(), reason.strip()
    stamp(m, user, 'retire', reason)
    refresh(m)
    return m


def machine_summary(qs):
    out = {'count': 0, 'owned': 0, 'rented': 0, 'availability': {}, 'flagged': 0, 'heavyLift': 0}
    for m in qs.filter(status='active'):
        out['count'] += 1
        out[m.ownership] += 1
        out['availability'][m.availability] = out['availability'].get(m.availability, 0) + 1
        if m.load_test_required: out['heavyLift'] += 1
        if any(f.endswith(('expired', 'overdue')) for f in flags(m)): out['flagged'] += 1
    return out


# ---- MC-02 specification -------------------------------------------------------------------------------------------------
SPEC_FIELDS = ['make', 'model_no', 'capacity', 'capacity_unit', 'fuel_type', 'tank_litres', 'meter_unit', 'fuel_norm', 'tolerance_pct', 'conversion_factor',
               'attachments', 'inspection_params', 'effective_from', 'change_note']
SPEC_TEXT = {'make', 'model_no', 'capacity_unit', 'attachments', 'inspection_params', 'change_note'}


def _spec_fields(sp, d):
    _set(sp, d, SPEC_FIELDS, SPEC_TEXT)
    m = sp.machine
    if sp.fuel_type not in FUEL_TYPES: raise bad('Choose the fuel type', 'fuelType')
    if sp.meter_unit not in METER_UNITS: raise bad('Meter unit must be hours or km', 'meterUnit')
    if not sp.effective_from: raise bad('Effective date is required', 'effectiveFrom')
    for k, f in (('capacity', 'capacity'), ('tank_litres', 'tankLitres'), ('fuel_norm', 'fuelNorm')):
        v = getattr(sp, k)
        if v is not None and Decimal(v) <= 0: raise bad('Must be more than zero', f)
    if sp.tolerance_pct is None or not (Decimal('1') <= Decimal(sp.tolerance_pct) <= Decimal('100')): raise bad('Tolerance must be 1–100 %', 'tolerancePct')
    if sp.fuel_type in ('diesel', 'petrol') and not sp.fuel_norm:
        raise bad(f'Give the fuel norm (litres per {"hour" if sp.meter_unit == "hours" else "km"}) used to flag abnormal consumption', 'fuelNorm')
    if sp.meter_unit != m.meter_unit:
        if not sp.conversion_factor or Decimal(sp.conversion_factor) <= 0:
            raise DomainError(f'Meter unit changes from {m.meter_unit} to {sp.meter_unit}: give the conversion factor (new units per old unit) and a reason',
                              code='CONVERSION_REQUIRED', field_errors={'conversionFactor': ['Required']})
        if not (sp.change_note or '').strip(): raise bad('Explain the meter unit change', 'changeNote')
    else:
        sp.conversion_factor = None
    if sp.capacity_unit: sp.capacity_unit = sp.capacity_unit.strip()[:20]


@transaction.atomic
def spec_create(user, authz, m, d):
    if m.status in ('cancelled', 'rejected', 'retired'): raise bad('Choose a live machine', 'machineId')
    latest = m.specs.exclude(status__in=['cancelled', 'rejected']).order_by('-revision').first()
    base = {k: getattr(latest, k) for k in SPEC_FIELDS if k not in ('effective_from', 'change_note', 'conversion_factor')} if latest else \
        {'make': m.make, 'model_no': m.model_no, 'meter_unit': m.meter_unit}
    sp = MachineSpec(org=m.org, entity=m.entity, project=m.project, site=m.site, machine=m, created_by=user, updated_by=user,
                     revision=(m.specs.order_by('-revision').values_list('revision', flat=True).first() or 0) + 1, effective_from=business_date(), **base)
    need(authz, sp, 'create_draft')
    _spec_fields(sp, d)
    sp.document_no = next_document_no(m.entity, sp.DOC_TYPE)
    sp.save()
    return stamp(sp, user, 'create')


@transaction.atomic
def spec_update(user, authz, sp, version, d):
    sp = MachineSpec.objects.select_for_update().get(pk=sp.pk)
    editable(user, authz, sp, version)
    _spec_fields(sp, d)
    return stamp(sp, user, 'update')


@transaction.atomic
def spec_transition(user, authz, sp, version, action, note):
    m = lock(sp.machine)
    sp = MachineSpec.objects.select_for_update().get(pk=sp.pk)
    check_version(sp, version)

    def activate(o):
        prev = MachineSpec.objects.filter(machine=m, status='active').exclude(pk=o.pk).first()
        if prev:
            prev.status = 'superseded'
            stamp(prev, user, 'supersede', f'Superseded by revision {o.revision}')
        o.status = 'active'
        upd = {'active_spec': o}
        if o.meter_unit != m.meter_unit:
            f = Decimal(o.conversion_factor)
            upd.update(meter_unit=o.meter_unit, current_meter=q1(m.current_meter * f),
                       last_service_meter=q1(m.last_service_meter * f) if m.last_service_meter is not None else None,
                       service_interval_hours=int(m.service_interval_hours * f) if m.service_interval_hours else None)
            audit('machine.meter_unit_change', m, actor=user, reason=o.change_note, data={'from': m.meter_unit, 'to': o.meter_unit, 'factor': str(f)})
        if o.make: upd['make'] = o.make
        if o.model_no: upd['model_no'] = o.model_no
        Machine.objects.filter(pk=m.pk).update(**upd)
    return flow(user, authz, sp, action, note, on_submit=lambda o: _spec_fields(o, {}), on_approve=activate)


def checklist_for(m):
    sp = m.active_spec
    items = [x.strip() for x in (sp.inspection_params if sp else '').splitlines() if x.strip()] or list(DEFAULT_CHECKLIST)
    if m.load_test_required: items += [x for x in HEAVY_LIFT_CHECKLIST if x not in items]
    return [{'item': x, 'result': '', 'remark': ''} for x in items[:60]]


# ---- MC-04 scheduling ----------------------------------------------------------------------------------------------------
BOOKING_FIELDS = ['machine', 'project', 'site', 'activity', 'wbs', 'start_at', 'end_at', 'operator', 'operator_name', 'exception_reason']


def check_wbs(obj):
    if obj.wbs_id and str(obj.wbs.project_id) != str(obj.project_id): raise bad('WBS activity belongs to another project', 'wbsId')


def _booking_fields(b, d):
    _set(b, d, BOOKING_FIELDS, {'activity', 'operator_name', 'exception_reason'})
    b.activity = (b.activity or '').strip()
    if not b.activity: raise bad('Describe the activity (e.g. Pier P4 pile cap concreting)', 'activity')
    if not b.project_id: raise bad('Choose the project where the machine works', 'projectId')
    check_place(b)
    if str(b.project.entity_id) != str(b.machine.entity_id): raise bad('Machine belongs to another company', 'machineId')
    check_wbs(b)
    if not b.start_at or not b.end_at or b.end_at <= b.start_at: raise bad('End must be after start', 'endAt')
    if b.end_at - b.start_at > timedelta(days=62): raise bad('Book at most 62 days in one slot', 'endAt')
    if b.operator_id:
        if str(b.operator.org_id) != str(b.org_id): raise bad('Operator must belong to this organisation', 'operatorId')
        if not b.operator_name: b.operator_name = who(b.operator)


@transaction.atomic
def booking_create(user, authz, d):
    m = d['machine']
    b = MachineBooking(org=m.org, entity=m.entity, project=d.get('project') or m.project, site=d.get('site'), machine=m, created_by=user, updated_by=user)
    need(authz, b, 'create_draft')
    _booking_fields(b, d)
    b.document_no = next_document_no(m.entity, b.DOC_TYPE)
    b.save()
    return stamp(b, user, 'create')


@transaction.atomic
def booking_update(user, authz, b, version, d):
    b = MachineBooking.objects.select_for_update().get(pk=b.pk)
    editable(user, authz, b, version, maker_only=False)
    d.pop('machine', None)
    _booking_fields(b, d)
    return stamp(b, user, 'update')


def _confirm(b, m, user):
    b.status, b.confirmed_at, b.confirmed_by, b.spec = 'confirmed', timezone.now(), user, m.active_spec


def _dispatch(b, m, user, start_meter=None):
    if b.status != 'confirmed': raise DomainError('Only a confirmed booking can be dispatched', code='INVALID_TRANSITION', status=409)
    d = open_downtime(m)
    if d: raise DomainError(f'{m.code} has an open breakdown ({d.document_no}) — it cannot be dispatched', code='MACHINE_DOWN', status=409)
    r = holding_repair(m)
    if r: raise DomainError(f'{m.code} is held for repair ({r.document_no})', code='MACHINE_IN_REPAIR', status=409)
    cert_check(m, business_date())
    other = m.bookings.filter(status='dispatched').exclude(pk=b.pk).first()
    if other: raise DomainError(f'{m.code} is still out on {other.document_no} — close that dispatch first', code='MACHINE_BUSY', status=409)
    if local_date(b.end_at) < business_date(): raise DomainError('This slot has already ended — reschedule it', code='SLOT_PAST', status=409)
    if start_meter is not None:
        if Decimal(start_meter) < m.current_meter:
            raise DomainError(f'Reading {start_meter} is below the last recorded {m.current_meter} — record a meter reset first', code='METER_RESET_REQUIRED', status=409)
        b.start_meter = start_meter
    b.status, b.dispatched_at, b.dispatched_by = 'dispatched', timezone.now(), user


@transaction.atomic
def booking_action(user, authz, b, version, action, note='', data=None):
    data = data or {}
    m = lock(b.machine)
    b = MachineBooking.objects.select_for_update().get(pk=b.pk)
    check_version(b, version)
    note = (note or '').strip()
    if action == 'confirm':
        need(authz, b, 'confirm')
        if b.status not in EDITABLE: raise DomainError(f'Cannot confirm a {b.status} booking', code='INVALID_TRANSITION', status=409)
        _booking_fields(b, {})
        slot_check(m, b.start_at, b.end_at, exclude=b.pk, operator=b.operator)
        if outside_rental(m, b.start_at, b.end_at):
            if note: b.exception_reason = note[:500]
            if not b.exception_reason:
                raise DomainError(f'{m.code} hire agreement is valid {m.rental_from:%d %b %Y} – {m.rental_to:%d %b %Y}; booking outside it needs an approved exception — give the reason',
                                  code='RENTAL_EXCEPTION_REQUIRED', status=409, field_errors={'exceptionReason': ['Required']})
            b.outside_rental = True
            engine.submit(b, user)
            b.status = 'in_review'
        else:
            b.outside_rental = False
            _confirm(b, m, user)
        stamp(b, user, action, note)
    elif action in ('approve', 'return', 'reject'):
        flow(user, authz, b, action, note, on_approve=with_precheck(lambda o: _confirm(o, m, user),
                                                                    lambda o: slot_check(m, o.start_at, o.end_at, exclude=o.pk, operator=o.operator)))
    elif action == 'cancel':
        if b.status in EDITABLE:
            return flow(user, authz, b, 'cancel', note, maker_only=False)
        if b.status not in ('confirmed', 'in_review'): raise DomainError(f'Cannot release a {b.status} booking', code='INVALID_TRANSITION', status=409)
        need(authz, b, 'confirm')
        if not note: raise bad('Record why the slot is released', 'note')
        if b.status == 'in_review': engine.cancel(b)
        b.status, b.release_reason = 'cancelled', note[:500]
        stamp(b, user, 'release', note)
    elif action == 'dispatch':
        need(authz, b, 'dispatch')
        _dispatch(b, m, user, data.get('meter'))
        stamp(b, user, 'dispatch', note)
    elif action == 'close':
        need(authz, b, 'dispatch')
        if b.status != 'dispatched': raise DomainError('Only a dispatched booking can be closed', code='INVALID_TRANSITION', status=409)
        em = data.get('meter')
        if em is not None and b.start_meter is not None and Decimal(em) < b.start_meter: raise bad('Closing reading is below the dispatch reading', 'meter')
        b.end_meter, b.status, b.closed_at = em, 'closed', timezone.now()
        stamp(b, user, 'close', note)
    elif action in ('reassign', 'reschedule'):
        need(authz, b, 'confirm')
        if b.status not in ('confirmed',) + EDITABLE: raise DomainError('Only a planned / confirmed booking can be changed', code='INVALID_TRANSITION', status=409)
        if not note: raise bad('Record the reason', 'note')
        before = {'machine': m.code, 'start': str(b.start_at), 'end': str(b.end_at)}
        target = m
        if action == 'reassign':
            target = data.get('machine')
            if not target or target.pk == m.pk: raise bad('Choose another machine', 'machineId')
            target = lock(target)
            if str(target.entity_id) != str(m.entity_id): raise bad('Machine belongs to another company', 'machineId')
            b.machine = target
        else:
            b.start_at, b.end_at = data.get('start_at') or b.start_at, data.get('end_at') or b.end_at
        if b.status == 'confirmed':
            slot_check(target, b.start_at, b.end_at, exclude=b.pk, operator=b.operator)
            if outside_rental(target, b.start_at, b.end_at):
                raise DomainError('The new slot is outside the hire agreement — release this booking and raise a new one with an exception', code='RENTAL_EXCEPTION_REQUIRED', status=409)
            b.spec = target.active_spec
        stamp(b, user, action, note, {'before': before})
        refresh(target)
    else:
        raise DomainError(f'Unknown action {action}', code='INVALID_TRANSITION', status=409)
    refresh(m)
    return b


def booking_transitions(b, authz, user):
    out = []
    if b.status in EDITABLE and authz.can(b.RESOURCE, 'confirm', b).allowed: out += ['confirm', 'reschedule', 'reassign']
    if b.status in EDITABLE and authz.can(b.RESOURCE, 'edit_draft', b).allowed: out += ['cancel']
    if b.status == 'in_review':
        if engine.eligible_task(b, user, authz)[0]: out += ['approve', 'return', 'reject']
        if authz.can(b.RESOURCE, 'confirm', b).allowed: out += ['cancel']
    if b.status == 'confirmed':
        if authz.can(b.RESOURCE, 'dispatch', b).allowed: out += ['dispatch']
        if authz.can(b.RESOURCE, 'confirm', b).allowed: out += ['reschedule', 'reassign', 'cancel']
    if b.status == 'dispatched' and authz.can(b.RESOURCE, 'dispatch', b).allowed: out += ['close']
    if b.work_order_id: out = [a for a in out if a in ('dispatch', 'close')]  # work-order bookings move with their work order
    return list(dict.fromkeys(out))


# ---- MC-05 daily log (meter, hours, fuel) + meter reset ------------------------------------------------------------------
LOG_FIELDS = ['booking', 'log_date', 'activity', 'operator', 'operator_name', 'start_meter', 'end_meter', 'hours', 'idle_hours', 'fuel_litres', 'remarks']


def _log_fields(l, d):
    _set(l, d, LOG_FIELDS, {'activity', 'operator_name', 'remarks'})
    m = l.machine
    today = business_date()
    if not l.log_date or l.log_date > today: raise bad('Log date cannot be in the future', 'logDate')
    if l.log_date < today - timedelta(days=45): raise bad('Logs older than 45 days need a correction through the plant office', 'logDate')
    if l.booking_id:
        if l.booking.machine_id != m.pk: raise bad('Booking is for another machine', 'bookingId')
        l.project, l.site = l.booking.project, l.booking.site
        if not l.activity: l.activity = l.booking.activity
    for k, f in (('start_meter', 'startMeter'), ('end_meter', 'endMeter'), ('idle_hours', 'idleHours'), ('fuel_litres', 'fuelLitres')):
        if getattr(l, k) is None: setattr(l, k, Z)
        if Decimal(getattr(l, k)) < 0: raise bad('Cannot be negative', f)
    if l.operator_id and not l.operator_name: l.operator_name = who(l.operator)
    if Decimal(l.end_meter) < Decimal(l.start_meter):
        raise DomainError('Closing reading is below the opening reading — a negative meter delta needs a reviewed meter reset; start the log from the new reading',
                          code='NEGATIVE_METER', status=409, field_errors={'endMeter': ['Below start']})
    l.meter_unit = m.meter_unit
    delta = q1(Decimal(l.end_meter) - Decimal(l.start_meter))
    if m.meter_unit == 'hours':
        l.hours = delta
        if delta > 24: raise DomainError(f'{delta} hours in one day is not possible — check the reading or record a meter reset', code='ABNORMAL_METER', status=409,
                                         field_errors={'endMeter': ['Abnormal']})
    else:
        if delta > 1200: raise DomainError(f'{delta} km in one day looks wrong — check the reading or record a meter reset', code='ABNORMAL_METER', status=409,
                                           field_errors={'endMeter': ['Abnormal']})
        if l.hours is None: l.hours = Z
    if Decimal(l.hours) + Decimal(l.idle_hours) > 24: raise bad('Working + idle hours exceed 24', 'idleHours')
    sp = m.active_spec
    l.spec, l.norm, l.tolerance_pct = sp, sp.fuel_norm if sp else None, sp.tolerance_pct if sp else None
    _efficiency(l, delta)


def _efficiency(l, delta):
    base = Decimal(l.hours) if l.meter_unit == 'hours' else delta
    fl = []
    l.efficiency = (Decimal(l.fuel_litres) / base).quantize(Decimal('0.001')) if base > 0 and l.fuel_litres else None
    if l.fuel_litres and base <= 0: fl.append('fuel_without_work')
    if l.efficiency is not None and l.norm:
        tol = Decimal(l.tolerance_pct or 20) / 100
        if l.efficiency > Decimal(l.norm) * (1 + tol): fl.append('high_consumption')
        elif l.efficiency < Decimal(l.norm) * (1 - tol): fl.append('low_consumption')
    if not l.norm: fl.append('no_norm')
    l.flags = fl


def _meter_continuity(l, m):
    """Readings move forward only. Lower start → reviewed reset needed; a jump beyond the elapsed time → reset / correction needed."""
    last = m.current_meter
    if Decimal(l.start_meter) < last:
        pending = m.resets.filter(status__in=['draft', 'in_review']).first()
        raise DomainError(f'Opening reading {l.start_meter} is below the last verified reading {last}. A reviewed meter reset is required'
                          + (f' ({pending.document_no} is pending review)' if pending else ''), code='METER_RESET_REQUIRED', status=409,
                          field_errors={'startMeter': ['Below last reading']})
    days = max(((l.log_date - m.meter_on).days if m.meter_on else 1), 1)
    limit = Decimal(24 * days if m.meter_unit == 'hours' else 1200 * days)
    if Decimal(l.start_meter) - last > limit:
        raise DomainError(f'Opening reading jumps {q1(Decimal(l.start_meter) - last)} {m.meter_unit} since the last verified log ({m.meter_on or "activation"}) — '
                          'record a reviewed meter reset / correction', code='ABNORMAL_JUMP', status=409, field_errors={'startMeter': ['Abnormal jump']})
    clash = MachineLog.objects.filter(machine=m, start_meter__lt=l.end_meter, end_meter__gt=l.start_meter).exclude(pk=l.pk) \
        .exclude(status__in=['cancelled', 'rejected']).first()
    if clash and Decimal(l.end_meter) > Decimal(l.start_meter):
        raise DomainError(f'Meter range overlaps {clash.document_no} ({clash.start_meter}–{clash.end_meter})', code='DUPLICATE_LOG', status=409)


@transaction.atomic
def log_create(user, authz, m, d):
    if m.status != 'active': raise bad('Choose an active machine', 'machineId')
    l = MachineLog(org=m.org, entity=m.entity, project=m.project, site=m.site, machine=m, created_by=user, updated_by=user, log_date=business_date(),
                   start_meter=m.current_meter, end_meter=m.current_meter)
    need(authz, l, 'create_draft')
    _log_fields(l, d)
    l.document_no = next_document_no(m.entity, l.DOC_TYPE)
    l.save()
    return stamp(l, user, 'create')


@transaction.atomic
def log_update(user, authz, l, version, d):
    l = MachineLog.objects.select_for_update().get(pk=l.pk)
    editable(user, authz, l, version)
    _log_fields(l, d)
    return stamp(l, user, 'update')


ABNORMAL = {'high_consumption', 'low_consumption', 'fuel_without_work'}


@transaction.atomic
def log_transition(user, authz, l, version, action, note):
    m = lock(l.machine)
    l = MachineLog.objects.select_for_update().get(pk=l.pk)
    check_version(l, version)
    if action == 'approve' and ABNORMAL & set(l.flags or []) and not (note or '').strip():
        raise DomainError('Abnormal fuel usage is flagged — record your review note before verifying', code='REVIEW_NOTE_REQUIRED', field_errors={'note': ['Required']})

    def submit(o):
        _log_fields(o, {})
        _meter_continuity(o, m)

    def verified(o):
        if Decimal(o.end_meter) > m.current_meter or m.meter_on is None or o.log_date > m.meter_on:
            Machine.objects.filter(pk=m.pk).update(current_meter=max(Decimal(o.end_meter), m.current_meter), meter_on=max(o.log_date, m.meter_on or o.log_date))
    flow(user, authz, l, action, note, on_submit=submit,
         on_approve=with_precheck(verified, lambda o: _meter_continuity(o, m) if Decimal(o.start_meter) < m.current_meter else None))
    return l


RESET_FIELDS = ['kind', 'reading_date', 'new_reading', 'reason']


def _reset_fields(r, d):
    _set(r, d, RESET_FIELDS, {'reason'})
    if r.kind not in RESET_KINDS: raise bad('Choose meter replaced, rollover or correction', 'kind')
    if not r.reading_date or r.reading_date > business_date(): raise bad('Reading date cannot be in the future', 'readingDate')
    if r.new_reading is None or Decimal(r.new_reading) < 0: raise bad('New reading is required', 'newReading')
    r.reason = (r.reason or '').strip()
    if len(r.reason) < 5: raise bad('Explain the reset / correction (meter photo and job card go in documents)', 'reason')
    r.old_reading = r.machine.current_meter
    if Decimal(r.new_reading) == r.old_reading: raise bad('New reading equals the current reading', 'newReading')


@transaction.atomic
def reset_create(user, authz, m, d):
    if m.status != 'active': raise bad('Choose an active machine', 'machineId')
    r = MeterReset(org=m.org, entity=m.entity, project=m.project, site=m.site, machine=m, created_by=user, updated_by=user, old_reading=m.current_meter)
    need(authz, r, 'create_draft')
    _reset_fields(r, d)
    r.document_no = next_document_no(m.entity, r.DOC_TYPE)
    r.save()
    return stamp(r, user, 'create')


@transaction.atomic
def reset_update(user, authz, r, version, d):
    r = MeterReset.objects.select_for_update().get(pk=r.pk)
    editable(user, authz, r, version)
    _reset_fields(r, d)
    return stamp(r, user, 'update')


@transaction.atomic
def reset_transition(user, authz, r, version, action, note):
    m = lock(r.machine)
    r = MeterReset.objects.select_for_update().get(pk=r.pk)
    check_version(r, version)

    def submit(o):
        _reset_fields(o, {})
        if m.resets.filter(status='in_review').exclude(pk=o.pk).exists(): raise DomainError('Another reset for this machine is pending review', code='RESET_PENDING', status=409)

    def apply(o):
        """MC-09 transparency: record next-due before / after. Replaced or rolled-over meters keep the hours already run since service."""
        o.old_reading = m.current_meter
        o.due_before = Decimal(service_state(m)['nextMeter']) if service_state(m)['nextMeter'] else None
        upd = {'current_meter': o.new_reading, 'meter_on': o.reading_date}
        if o.kind in ('meter_replaced', 'rollover') and m.last_service_meter is not None:
            upd['last_service_meter'] = q1(m.last_service_meter + Decimal(o.new_reading) - m.current_meter)
        Machine.objects.filter(pk=m.pk).update(**upd)
        m.refresh_from_db()
        nm = service_state(m)['nextMeter']
        o.due_after = Decimal(nm) if nm else None
        audit('machine.meter_reset', m, actor=user, reason=o.reason, data={'kind': o.kind, 'from': str(o.old_reading), 'to': str(o.new_reading),
                                                                          'dueBefore': str(o.due_before), 'dueAfter': str(o.due_after)})
    return flow(user, authz, r, action, note, on_submit=submit, on_approve=apply)


# ---- MC-06 downtime ------------------------------------------------------------------------------------------------------
def impacted(dt):
    return MachineBooking.objects.filter(machine_id=dt.machine_id, status__in=OPEN_BOOKING, end_at__gt=dt.start_at).order_by('start_at')


@transaction.atomic
def downtime_create(user, authz, m, d):
    m = lock(m)
    if m.status != 'active': raise bad('Choose an active machine', 'machineId')
    b = d.get('booking')
    if b and b.machine_id != m.pk: raise bad('Booking is for another machine', 'bookingId')
    dt = MachineDowntime(org=m.org, entity=m.entity, project=b.project if b else m.project, site=b.site if b else m.site, machine=m, booking=b,
                         created_by=user, updated_by=user, status='open', start_at=d.get('start_at') or timezone.now())
    need(authz, dt, 'create_draft')
    _set(dt, d, ['fault', 'severity', 'cause', 'action_taken'], {'fault', 'action_taken'})
    dt.fault = (dt.fault or '').strip()
    if not dt.fault: raise bad('Describe the fault', 'fault')
    if dt.severity not in SEVERITY: raise bad('Choose severity', 'severity')
    if dt.cause not in CAUSES: raise bad('Choose the cause', 'cause')
    if dt.start_at > timezone.now() + timedelta(minutes=5): raise bad('Breakdown start cannot be in the future', 'startAt')
    cur = open_downtime(m)
    if cur: raise DomainError(f'{m.code} already has open downtime {cur.document_no}', code='DOWNTIME_OPEN', status=409)
    dt.document_no = next_document_no(m.entity, dt.DOC_TYPE)
    _save_unique(dt, ['one_open_downtime_per_machine'], f'{m.code} already has open downtime', 'machineId')
    stamp(dt, user, 'report', dt.fault, {'machine': m.code, 'impacted': [x.document_no for x in impacted(dt)]})
    refresh(m)
    return dt


@transaction.atomic
def downtime_action(user, authz, dt, version, action, note='', data=None):
    data = data or {}
    m = lock(dt.machine)
    dt = MachineDowntime.objects.select_for_update().get(pk=dt.pk)
    check_version(dt, version)
    note = (note or '').strip()
    if action == 'update':
        need(authz, dt, 'edit_draft')
        if dt.status != 'open': raise DomainError('Only open downtime can be updated', code='INVALID_TRANSITION', status=409)
        _set(dt, data, ['fault', 'severity', 'cause', 'action_taken'], {'fault', 'action_taken'})
        if dt.severity not in SEVERITY or dt.cause not in CAUSES or not dt.fault.strip(): raise bad('Fault, severity and cause are required', 'fault')
        stamp(dt, user, 'update', note)
    elif action == 'restore':
        need(authz, dt, 'submit')
        if dt.status != 'open': raise DomainError('Only open downtime can be returned to service', code='INVALID_TRANSITION', status=409)
        end = data.get('end_at') or timezone.now()
        if end < dt.start_at or end > timezone.now() + timedelta(minutes=5): raise bad('End must be after the breakdown start and not in the future', 'endAt')
        act = (data.get('action_taken') or dt.action_taken or '').strip()
        if not act: raise bad('Record the repair / action taken', 'actionTaken')
        open_rep = m.repairs.filter(downtime=dt, status__in=('draft', 'returned', 'in_review', 'approved', 'in_progress', 'completed')).first()
        if open_rep: raise DomainError(f'Repair {open_rep.document_no} is still open — its verification returns the machine to service', code='OPEN_REPAIR', status=409)
        dt.end_at, dt.action_taken = end, act[:1000]
        engine.submit(dt, user)
        dt.status = 'in_review'
        stamp(dt, user, 'restore', note)
    elif action in ('approve', 'return'):
        def reopen(o, outcome):
            o.status, o.end_at = 'open', None
        flow(user, authz, dt, action, note, on_approve=lambda o: setattr(o, 'status', 'closed'), on_close=reopen)
    elif action == 'cancel':
        need(authz, dt, 'edit_draft')
        if dt.status != 'open' or dt.created_by_id != user.pk: raise DomainError('Only the reporter can withdraw open downtime logged by mistake', code='INVALID_TRANSITION', status=409)
        if not note: raise bad('Record why this was logged by mistake', 'note')
        dt.status = 'cancelled'
        stamp(dt, user, 'cancel', note)
    else:
        raise DomainError(f'Unknown action {action}', code='INVALID_TRANSITION', status=409)
    refresh(m)
    return dt


def downtime_transitions(dt, authz, user):
    out = []
    if dt.status == 'open':
        if authz.can(dt.RESOURCE, 'submit', dt).allowed: out.append('restore')
        if authz.can(dt.RESOURCE, 'edit_draft', dt).allowed: out.append('update')
        if dt.created_by_id == user.pk: out.append('cancel')
    if dt.status == 'in_review' and engine.eligible_task(dt, user, authz)[0]: out += ['approve', 'return']
    return out


def hours_between(a, b): return q1(Decimal((b - a).total_seconds()) / 3600) if a and b else None


# ---- MC-07 fuel issue ----------------------------------------------------------------------------------------------------
FUEL_FIELDS = ['lot', 'qty', 'issue_date', 'meter_reading', 'receiver', 'receiver_name', 'note']


def _fuel_fields(f, d):
    from procurement.stock import available
    _set(f, d, FUEL_FIELDS, {'receiver_name', 'note'})
    m, lot = f.machine, f.lot
    if m.status != 'active': raise bad('Choose an active machine', 'machineId')
    if not f.lot_id: raise bad('Choose the fuel stock lot', 'lotId')
    if str(lot.org_id) != str(f.org_id) or str(lot.entity_id) != str(m.entity_id): raise bad('Stock lot belongs to another company', 'lotId')
    if lot.ownership != 'own': raise bad('Client free-issue stock cannot be issued as machine fuel', 'lotId')
    if not lot.project_id: raise bad('Choose a project store lot', 'lotId')
    f.project, f.site = lot.project, f.site if f.site_id and f.site.project_id == lot.project_id else None
    if f.qty is None or Decimal(f.qty) <= 0 or Decimal(f.qty) != Decimal(f.qty).quantize(Decimal('0.001')): raise bad('Give a positive quantity (max 3 decimals)', 'qty')
    sp = m.active_spec
    if sp and sp.fuel_type in ('electric', 'none'): raise bad(f'{m.code} does not take fuel ({sp.fuel_type})', 'machineId')
    if sp and sp.tank_litres and Decimal(f.qty) > Decimal(sp.tank_litres):
        raise bad(f'Quantity exceeds the tank capacity ({sp.tank_litres} L) in the active specification', 'qty', 'OVER_TANK', 409)
    if not f.issue_date or f.issue_date > business_date(): raise bad('Issue date cannot be in the future', 'issueDate')
    if f.receiver_id:
        if str(f.receiver.org_id) != str(f.org_id): raise bad('Receiver must belong to this organisation', 'receiverId')
        if not f.receiver_name: f.receiver_name = who(f.receiver)
    if not (f.receiver_name or '').strip(): raise bad('Name the operator receiving the fuel', 'receiverName')
    if f.status in EDITABLE:
        from procurement.receipts import balance
        if balance(lot, 'accepted') <= 0:
            raise DomainError('This lot has no QC-accepted stock (quarantine / hold / rejected cannot be issued)', code='LOT_NOT_ACCEPTED', status=409,
                              field_errors={'lotId': ['Not accepted']})
        if Decimal(f.qty) > available(lot):
            raise DomainError(f'Only {available(lot)} available (accepted, unreserved) in this lot', code='INSUFFICIENT_STOCK', status=409, field_errors={'qty': ['Too much']})


@transaction.atomic
def fuel_create(user, authz, m, d):
    lot = d.get('lot')
    f = FuelIssue(org=m.org, entity=m.entity, project=lot.project if lot else m.project, machine=m, created_by=user, updated_by=user, issue_date=business_date())
    need(authz, f, 'create_draft')
    _fuel_fields(f, d)
    f.document_no = next_document_no(m.entity, f.DOC_TYPE)
    f.save()
    return stamp(f, user, 'create')


@transaction.atomic
def fuel_update(user, authz, f, version, d):
    f = FuelIssue.objects.select_for_update().get(pk=f.pk)
    editable(user, authz, f, version)
    _fuel_fields(f, d)
    return stamp(f, user, 'update')


def stock_debit(user, lot, qty, source_key, extra_reserved=Z):
    """Single inventory debit at the moving weighted average of the bin (same rule as PR-12 material issue)."""
    from procurement.models import StockLot, StockEvent
    from procurement.receipts import balance
    from procurement.stock import live_location, reserved
    live_location(lot.bin)
    lot = StockLot.objects.select_for_update().get(pk=lot.pk)
    free = balance(lot, 'accepted') - (reserved(lot) - extra_reserved)
    if Decimal(qty) > free: raise DomainError(f'Only {max(free, Z)} accepted stock is free in lot {lot.document_no or lot.batch}', code='INSUFFICIENT_STOCK', status=409)
    total = value = Z
    for e in StockEvent.objects.filter(lot__bin=lot.bin, lot__item=lot.item, lot__ownership=lot.ownership, condition='accepted'):
        total += e.qty; value += e.qty * e.unit_cost
    cost = (value / total).quantize(Decimal('.000001')) if total > 0 else Z
    StockEvent.objects.create(lot=lot, condition='accepted', qty=-Decimal(qty), unit_cost=cost, source_key=source_key, actor=user)
    return cost


@transaction.atomic
def fuel_transition(user, authz, f, version, action, note):
    f = FuelIssue.objects.select_for_update().get(pk=f.pk)
    check_version(f, version)

    def post(o):
        cost = stock_debit(user, o.lot, o.qty, f'fuel:{o.pk}', extra_reserved=o.qty)
        o.unit_cost, o.amount, o.status, o.posted_at = cost, r2(Decimal(o.qty) * cost), 'posted', timezone.now()
        emit('machine.fuel_issued', f'fuel:{o.pk}', {'id': str(o.pk), 'machineId': str(o.machine_id), 'machine': o.machine.code, 'entityId': str(o.entity_id),
                                                     'projectId': str(o.project_id), 'qty': str(o.qty), 'amount': s(o.amount), 'issueDate': str(o.issue_date)})
    return flow(user, authz, f, action, note, on_submit=lambda o: _fuel_fields(o, {}), on_approve=post)


def fuel_reconcile(machines, start, end):
    """Issued (posted fuel) vs consumed (verified daily logs) per machine for the period."""
    rows = []
    for m in machines:
        issued = FuelIssue.objects.filter(machine=m, status='posted', issue_date__range=(start, end)).aggregate(q=Sum('qty'), a=Sum('amount'))
        logs = MachineLog.objects.filter(machine=m, status='approved', log_date__range=(start, end)).aggregate(f=Sum('fuel_litres'), h=Sum('hours'))
        i, c = Decimal(issued['q'] or 0), Decimal(logs['f'] or 0)
        if not i and not c: continue
        var = q1(i - c)
        pct = (var / i * 100).quantize(Decimal('0.1')) if i else None
        rows.append({'machineId': str(m.pk), 'machine': m.code, 'name': m.name, 'issued': s(i), 'consumed': s(c), 'variance': s(var), 'variancePct': str(pct) if pct is not None else None,
                     'amount': s(issued['a'] or 0), 'hours': s(logs['h'] or 0), 'flag': bool(pct is not None and abs(pct) > 10) or (not i and c > 0)})
    return rows


# ---- MC-08 repair & maintenance ------------------------------------------------------------------------------------------
REPAIR_FIELDS = ['downtime', 'fault', 'vendor', 'holds_machine', 'estimate_parts', 'estimate_labour']


def _repair_fields(r, d):
    _set(r, d, REPAIR_FIELDS, {'fault'})
    r.fault = (r.fault or '').strip()
    if not r.fault: raise bad('Describe the fault / repair scope', 'fault')
    if r.downtime_id and r.downtime.machine_id != r.machine_id: raise bad('Downtime is for another machine', 'downtimeId')
    check_vendor(r.vendor, r.entity_id)
    for k, fld in (('estimate_parts', 'estimateParts'), ('estimate_labour', 'estimateLabour')):
        if getattr(r, k) is None: setattr(r, k, Z)
        if Decimal(getattr(r, k)) < 0: raise bad('Cannot be negative', fld)


def repair_totals(r):
    parts = sum((p.amount for p in r.parts.all()), Z) + r.outside_parts_cost
    return {'partsIssued': s(sum((p.amount for p in r.parts.all()), Z)), 'parts': s(parts), 'labour': s(r.labour_cost), 'total': s(parts + r.labour_cost),
            'estimate': s(r.estimate_parts + r.estimate_labour), 'variance': s(parts + r.labour_cost - r.estimate_parts - r.estimate_labour)}


@transaction.atomic
def repair_create(user, authz, m, d):
    if m.status != 'active': raise bad('Choose an active machine', 'machineId')
    r = RepairJob(org=m.org, entity=m.entity, project=m.project, site=m.site, machine=m, created_by=user, updated_by=user)
    need(authz, r, 'create_draft')
    _repair_fields(r, d)
    r.document_no = next_document_no(m.entity, r.DOC_TYPE)
    r.save()
    return stamp(r, user, 'create')


@transaction.atomic
def repair_update(user, authz, r, version, d):
    r = RepairJob.objects.select_for_update().get(pk=r.pk)
    editable(user, authz, r, version, maker_only=False)
    _repair_fields(r, d)
    return stamp(r, user, 'update')


@transaction.atomic
def repair_action(user, authz, r, version, action, note='', data=None):
    data = data or {}
    m = lock(r.machine)
    r = RepairJob.objects.select_for_update().get(pk=r.pk)
    check_version(r, version)
    note = (note or '').strip()
    if action in ('submit', 'approve', 'return', 'reject', 'cancel'):
        flow(user, authz, r, action, note, on_submit=lambda o: _repair_fields(o, {}), maker_only=False)
    elif action == 'start':
        need(authz, r, 'work')
        if r.status != 'approved': raise DomainError('Only an approved repair can start', code='INVALID_TRANSITION', status=409)
        r.status, r.started_at = 'in_progress', timezone.now()
        stamp(r, user, 'start', note)
    elif action == 'issue_part':
        need(authz, r, 'issue_parts')
        if r.status not in ('approved', 'in_progress'): raise DomainError('Parts can be issued only to an approved / running repair', code='INVALID_TRANSITION', status=409)
        lot, qty = data.get('lot'), Decimal(str(data.get('qty') or 0))
        if not lot: raise bad('Choose the spare-part stock lot', 'lotId')
        if str(lot.entity_id) != str(r.entity_id) or lot.project_id != r.project_id: raise bad("Issue spares from this machine's project store", 'lotId')
        if lot.ownership != 'own': raise bad('Client free-issue stock cannot be used for repairs', 'lotId')
        if qty <= 0 or qty != qty.quantize(Decimal('0.001')): raise bad('Give a positive quantity (max 3 decimals)', 'qty')
        p = RepairPart.objects.create(job=r, lot=lot, qty=qty, issued_by=user)
        cost = stock_debit(user, lot, qty, f'repair:{r.pk}:{p.pk}')
        p.unit_cost, p.amount = cost, r2(qty * cost)
        p.save(update_fields=['unit_cost', 'amount'])
        if r.status == 'approved': r.status, r.started_at = 'in_progress', timezone.now()
        stamp(r, user, 'issue_part', note, {'lot': str(lot.pk), 'item': lot.item.code, 'qty': str(qty), 'amount': s(p.amount)})
        emit('machine.repair_part', f'repair:{r.pk}:{p.pk}', {'jobId': str(r.pk), 'machineId': str(m.pk), 'projectId': str(r.project_id), 'amount': s(p.amount)})
    elif action == 'complete':
        need(authz, r, 'work')
        if r.status not in ('approved', 'in_progress'): raise DomainError('Only a running repair can be completed', code='INVALID_TRANSITION', status=409)
        _set(r, data, ['work_done', 'labour_cost', 'outside_parts_cost', 'vendor_invoice', 'readiness', 'readiness_note'], {'work_done', 'vendor_invoice', 'readiness_note', 'readiness'})
        if not (r.work_done or '').strip(): raise bad('Record the work done', 'workDone')
        if r.readiness not in READINESS: raise bad('Record the service-readiness outcome', 'readiness')
        if r.readiness != 'fit' and not (r.readiness_note or '').strip(): raise bad('Explain the restriction / why the machine is not fit', 'readinessNote')
        for k in ('labour_cost', 'outside_parts_cost'):
            if getattr(r, k) is None: setattr(r, k, Z)
            if Decimal(getattr(r, k)) < 0: raise bad('Cannot be negative', 'labourCost')
        r.status, r.completed_at, r.completed_by = 'completed', timezone.now(), user
        if not r.started_at: r.started_at = r.completed_at
        stamp(r, user, 'complete', note)
    elif action in ('verify', 'rework'):
        need(authz, r, 'verify')
        if r.status != 'completed': raise DomainError('Only a completed repair can be verified', code='INVALID_TRANSITION', status=409)
        if user.pk in (r.completed_by_id,): raise Forbidden('The person who completed the repair cannot verify it', code='SELF_APPROVAL')
        if action == 'rework':
            if not note: raise bad('Record what must be redone', 'note')
            r.status = 'in_progress'
            stamp(r, user, 'rework', note)
        else:
            if not r.readiness: raise bad('Readiness outcome is required to close', 'readiness')
            r.status, r.verified_at, r.verified_by, r.verify_note = 'closed', timezone.now(), user, note[:500]
            stamp(r, user, 'verify', note, {'readiness': r.readiness})
            t = repair_totals(r)
            emit('machine.repair_cost', f'mrj:{r.pk}:cost', {'id': str(r.pk), 'machineId': str(m.pk), 'machine': m.code, 'entityId': str(r.entity_id),
                                                            'projectId': str(r.project_id), 'amount': t['total'], 'parts': t['parts'], 'labour': t['labour']})
            dt = r.downtime
            if dt and r.readiness in ('fit', 'fit_restricted') and dt.status in OPEN_DOWN:
                dt = MachineDowntime.objects.select_for_update().get(pk=dt.pk)
                if dt.status == 'in_review': engine.cancel(dt)
                dt.status, dt.end_at = 'closed', dt.end_at or r.completed_at
                dt.action_taken = dt.action_taken or r.work_done[:1000]
                dt.approved_at = timezone.now()
                stamp(dt, user, 'closed_by_repair', f'Returned to service by verified repair {r.document_no} ({r.readiness})')
    else:
        raise DomainError(f'Unknown action {action}', code='INVALID_TRANSITION', status=409)
    refresh(m)
    return r


def repair_transitions(r, authz, user):
    out = transitions(r, authz, user, maker_only=False)
    if r.status == 'approved' and authz.can(r.RESOURCE, 'work', r).allowed: out += ['start', 'complete']
    if r.status == 'in_progress' and authz.can(r.RESOURCE, 'work', r).allowed: out += ['complete']
    if r.status in ('approved', 'in_progress') and authz.can(r.RESOURCE, 'issue_parts', r).allowed: out += ['issue_part']
    if r.status == 'completed' and authz.can(r.RESOURCE, 'verify', r).allowed and user.pk != r.completed_by_id: out += ['verify', 'rework']
    return out


# ---- MC-09 servicing -----------------------------------------------------------------------------------------------------
SERVICE_FIELDS = ['service_type', 'planned_on', 'done_on', 'meter_at_service', 'checklist', 'vendor', 'cost', 'remarks']


def _service_fields(sv, d, final=False):
    _set(sv, d, SERVICE_FIELDS, {'service_type', 'remarks'})
    m = sv.machine
    sv.service_type = (sv.service_type or '').strip()
    if not sv.service_type: raise bad('Name the service (e.g. 500-hour service)', 'serviceType')
    check_vendor(sv.vendor, sv.entity_id)
    if sv.cost is None or Decimal(sv.cost) < 0: sv.cost = max(Decimal(sv.cost or 0), Z)
    items = []
    for x in (sv.checklist or [])[:60]:
        if not isinstance(x, dict) or not str(x.get('item', '')).strip(): continue
        res = str(x.get('result') or '')
        if res not in ('', 'ok', 'attention', 'na'): raise bad('Checklist result must be OK, attention or N/A', 'checklist')
        items.append({'item': str(x['item'])[:120], 'result': res, 'remark': str(x.get('remark') or '')[:300]})
    sv.checklist = items
    if final:
        if not sv.done_on or sv.done_on > business_date(): raise bad('Service date is required and cannot be in the future', 'doneOn')
        if sv.meter_at_service is None: raise bad('Record the meter reading at service', 'meterAtService')
        if Decimal(sv.meter_at_service) > m.current_meter: raise bad(f'Reading is above the last verified meter ({m.current_meter}) — verify the daily log first', 'meterAtService')
        if m.last_service_meter is not None and Decimal(sv.meter_at_service) < m.last_service_meter: raise bad('Reading is below the previous service reading', 'meterAtService')
        if not items: raise bad('Complete the service checklist', 'checklist')
        if any(not x['result'] for x in items): raise bad('Every checklist item needs OK, attention or N/A', 'checklist')
        if any(x['result'] == 'attention' and not x['remark'] for x in items): raise bad('Explain each item marked "attention"', 'checklist')


@transaction.atomic
def service_create(user, authz, m, d):
    if m.status != 'active': raise bad('Choose an active machine', 'machineId')
    st = service_state(m)
    sv = ServiceRecord(org=m.org, entity=m.entity, project=m.project, site=m.site, machine=m, created_by=user, updated_by=user,
                       due_basis='+'.join(st['basis']) or ('meter' if st['nextMeter'] else 'calendar' if st['nextOn'] else ''),
                       due_meter=Decimal(st['nextMeter']) if st['nextMeter'] else None, due_on=st['nextOn'], checklist=checklist_for(m))
    need(authz, sv, 'create_draft')
    if not d.get('checklist'): d.pop('checklist', None)
    _service_fields(sv, d)
    sv.document_no = next_document_no(m.entity, sv.DOC_TYPE)
    sv.save()
    return stamp(sv, user, 'create')


@transaction.atomic
def service_update(user, authz, sv, version, d):
    sv = ServiceRecord.objects.select_for_update().get(pk=sv.pk)
    editable(user, authz, sv, version, maker_only=False)
    _service_fields(sv, d)
    return stamp(sv, user, 'update')


@transaction.atomic
def service_transition(user, authz, sv, version, action, note):
    m = lock(sv.machine)
    sv = ServiceRecord.objects.select_for_update().get(pk=sv.pk)
    check_version(sv, version)

    def done(o):
        o.status = 'closed'
        Machine.objects.filter(pk=m.pk).update(last_service_meter=o.meter_at_service, last_service_on=o.done_on)
        m.refresh_from_db()
        st = service_state(m)
        o.next_meter, o.next_on = (Decimal(st['nextMeter']) if st['nextMeter'] else None), st['nextOn']
    return flow(user, authz, sv, action, note, on_submit=lambda o: _service_fields(o, {}, final=True), maker_only=False,
                on_approve=with_precheck(done, lambda o: _service_fields(o, {}, final=True)))


def service_due_list(machines):
    out = []
    for m in machines:
        st = service_state(m)
        if st['state'] in ('due', 'overdue'): out.append((m, st))
    return out


# ---- MC-10 machine work order --------------------------------------------------------------------------------------------
WO_FIELDS = ['job_type', 'project', 'site', 'wbs', 'activity', 'operator', 'operator_name', 'planned_start', 'planned_end', 'rate_basis', 'rate', 'est_qty',
             'exception_reason']


def default_rate(m):
    return (m.rental_rate, m.rate_basis) if m.ownership == 'rented' else (m.cost_rate, m.rate_basis)


def _wo_fields(w, d):
    _set(w, d, WO_FIELDS, {'activity', 'operator_name', 'exception_reason'})
    m = w.machine
    w.activity = (w.activity or '').strip()
    if w.job_type not in JOB_TYPES: raise bad('Choose the job type', 'jobType')
    if not w.activity: raise bad('Describe the job', 'activity')
    if not w.project_id: raise bad('Choose the project', 'projectId')
    check_place(w)
    if str(w.project.entity_id) != str(m.entity_id): raise bad('Machine belongs to another company', 'machineId')
    check_wbs(w)
    if not w.planned_start or not w.planned_end or w.planned_end <= w.planned_start: raise bad('Planned end must be after start', 'plannedEnd')
    if w.planned_end - w.planned_start > timedelta(days=62): raise bad('One work order covers at most 62 days', 'plannedEnd')
    if w.rate_basis not in RATE_BASIS: raise bad('Choose the rate basis', 'rateBasis')
    if w.rate is None or Decimal(w.rate) <= 0:
        rate, basis = default_rate(m)
        if rate and Decimal(rate) > 0: w.rate, w.rate_basis = rate, basis
        else: raise bad('Give the charge rate (machine has no hire / internal rate)', 'rate')
    if w.est_qty is None or Decimal(w.est_qty) < 0: w.est_qty = Z
    if w.operator_id:
        if str(w.operator.org_id) != str(w.org_id): raise bad('Operator must belong to this organisation', 'operatorId')
        if not w.operator_name: w.operator_name = who(w.operator)


@transaction.atomic
def wo_create(user, authz, m, d):
    if m.status != 'active': raise bad('Choose an active machine', 'machineId')
    w = MachineWorkOrder(org=m.org, entity=m.entity, project=d.get('project') or m.project, machine=m, created_by=user, updated_by=user)
    need(authz, w, 'create_draft')
    _wo_fields(w, d)
    w.document_no = next_document_no(m.entity, w.DOC_TYPE)
    w.save()
    return stamp(w, user, 'create')


@transaction.atomic
def wo_update(user, authz, w, version, d):
    w = MachineWorkOrder.objects.select_for_update().get(pk=w.pk)
    editable(user, authz, w, version)
    _wo_fields(w, d)
    return stamp(w, user, 'update')


def _wo_check(w, m, exclude=None):
    slot_check(m, w.planned_start, w.planned_end, exclude=exclude, operator=w.operator)
    if outside_rental(m, w.planned_start, w.planned_end) and not (w.exception_reason or '').strip():
        raise DomainError(f'{m.code} hire agreement is valid {m.rental_from:%d %b %Y} – {m.rental_to:%d %b %Y}; give the exception reason for PM approval',
                          code='RENTAL_EXCEPTION_REQUIRED', status=409, field_errors={'exceptionReason': ['Required']})


@transaction.atomic
def wo_action(user, authz, w, version, action, note='', data=None):
    data = data or {}
    m = lock(w.machine)
    w = MachineWorkOrder.objects.select_for_update().get(pk=w.pk)
    check_version(w, version)
    note = (note or '').strip()
    b = MachineBooking.objects.select_for_update().get(pk=w.booking_id) if w.booking_id else None
    if action in ('submit', 'approve', 'return', 'reject') or (action == 'cancel' and w.status in EDITABLE):
        def book(o):
            nb = MachineBooking(org=o.org, entity=o.entity, project=o.project, site=o.site, machine=m, activity=o.activity, wbs=o.wbs, start_at=o.planned_start,
                                end_at=o.planned_end, operator=o.operator, operator_name=o.operator_name, work_order=o, created_by=user, updated_by=user,
                                outside_rental=outside_rental(m, o.planned_start, o.planned_end), exception_reason=o.exception_reason,
                                document_no=next_document_no(o.entity, MachineBooking.DOC_TYPE))
            _confirm(nb, m, user)
            nb.save()
            stamp(nb, user, 'confirm', f'Booked by approved work order {o.document_no}')
            o.booking = nb
        flow(user, authz, w, action, note, on_submit=lambda o: (_wo_fields(o, {}), _wo_check(o, m)), on_approve=with_precheck(book, lambda o: _wo_check(o, m)))
    elif action == 'dispatch':
        need(authz, w, 'dispatch')
        if w.status != 'approved' or not b: raise DomainError('Only an approved work order can be dispatched', code='INVALID_TRANSITION', status=409)
        _dispatch(b, m, user, data.get('meter'))
        stamp(b, user, 'dispatch', f'Dispatched against {w.document_no}')
        w.status, w.dispatched_at = 'dispatched', timezone.now()
        stamp(w, user, 'dispatch', note)
    elif action == 'reschedule':
        need(authz, w, 'dispatch')
        if w.status != 'approved' or not b: raise DomainError('Only an approved, not-yet-dispatched work order can be rescheduled', code='INVALID_TRANSITION', status=409)
        if not note: raise bad('Record the reason for rescheduling', 'note')
        before = {'start': str(w.planned_start), 'end': str(w.planned_end)}
        w.planned_start, w.planned_end = data.get('start_at') or w.planned_start, data.get('end_at') or w.planned_end
        if w.planned_end <= w.planned_start: raise bad('Planned end must be after start', 'plannedEnd')
        slot_check(m, w.planned_start, w.planned_end, exclude=b.pk, operator=w.operator)
        if outside_rental(m, w.planned_start, w.planned_end) and not b.outside_rental:
            raise DomainError('The new dates fall outside the hire agreement — cancel and raise a new work order with an exception', code='RENTAL_EXCEPTION_REQUIRED', status=409)
        b.start_at, b.end_at = w.planned_start, w.planned_end
        stamp(b, user, 'reschedule', note, {'before': before})
        stamp(w, user, 'reschedule', note, {'before': before})
    elif action == 'cancel':
        need(authz, w, 'dispatch')
        if w.status != 'approved': raise DomainError('A dispatched work order must be closed, not cancelled', code='INVALID_TRANSITION', status=409)
        if not note: raise bad('Record the cancellation reason', 'note')
        if b and b.status == 'confirmed':
            b.status, b.release_reason = 'cancelled', f'Work order {w.document_no} cancelled: {note}'[:500]
            stamp(b, user, 'release', note)
        w.status = 'cancelled'
        stamp(w, user, 'cancel', note)
    elif action == 'close':
        need(authz, w, 'close')
        if w.status != 'dispatched': raise DomainError('Only a dispatched work order can be closed', code='INVALID_TRANSITION', status=409)
        qty = data.get('actual_qty')
        if qty is None or Decimal(qty) <= 0: raise bad(f'Record the actual {w.rate_basis}s worked', 'actualQty')
        oc = Decimal(data.get('other_charges') or 0)
        if oc < 0: raise bad('Other charges cannot be negative', 'otherCharges')
        w.actual_qty, w.other_charges, w.charges_note = Decimal(qty), oc, (data.get('charges_note') or '')[:500]
        if oc > 0 and not w.charges_note.strip(): raise bad('Describe the other charges (mobilisation, shifting, operator bata…)', 'chargesNote')
        w.cost = r2(Decimal(qty) * Decimal(w.rate) + oc)
        if b and b.status == 'dispatched':
            em = data.get('meter')
            if em is not None and b.start_meter is not None and Decimal(em) < b.start_meter: raise bad('Closing reading is below the dispatch reading', 'meter')
            b.status, b.closed_at, b.end_meter = 'closed', timezone.now(), em
            stamp(b, user, 'close', f'Closed with {w.document_no}')
        w.status, w.closed_at, w.closed_by, w.cost_event_key = 'closed', timezone.now(), user, f'mwo:{w.pk}:cost'
        stamp(w, user, 'close', note, {'cost': s(w.cost)})
        emit('machine.work_cost', w.cost_event_key, {'id': str(w.pk), 'documentNo': w.document_no, 'machineId': str(m.pk), 'machine': m.code,
                                                     'ownership': m.ownership, 'vendorId': str(m.vendor_id) if m.vendor_id else None, 'entityId': str(w.entity_id),
                                                     'projectId': str(w.project_id), 'wbsId': str(w.wbs_id) if w.wbs_id else None, 'qty': str(w.actual_qty),
                                                     'basis': w.rate_basis, 'rate': s(w.rate), 'otherCharges': s(oc), 'amount': s(w.cost)})
    else:
        raise DomainError(f'Unknown action {action}', code='INVALID_TRANSITION', status=409)
    refresh(m)
    return w


def wo_transitions(w, authz, user):
    out = transitions(w, authz, user)
    if w.status == 'approved' and authz.can(w.RESOURCE, 'dispatch', w).allowed: out += ['dispatch', 'reschedule', 'cancel']
    if w.status == 'dispatched' and authz.can(w.RESOURCE, 'close', w).allowed: out += ['close']
    return out


def generic_transitions(obj, authz, user, maker_only=True): return transitions(obj, authz, user, maker_only)
