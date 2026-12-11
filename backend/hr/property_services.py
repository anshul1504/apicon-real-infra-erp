"""HR-17 tenant / R&R cases, rehab units, allotments · HR-18 parking bays and allocations."""
import re
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from core.services import DomainError, Forbidden, audit, business_date, check_version, next_document_no
from sales.services import require_proof
from . import access as acc
from .services import EDITABLE, bad, editable, flow, lock, stamp, transitions as base_transitions
from .property_models import (TenantCase, RehabUnit, TenantAllotment, ParkingBay, ParkingAllocation, USAGE, OCCUPANCY, ELIGIBILITY, MILESTONES,
                              ALLOT_KINDS, ACTIVE_ALLOT, BAY_CATEGORIES, PARTY_KINDS, Z)

D2 = Decimal('0.01')
def r2(v): return Decimal(v or 0).quantize(D2)


# ---- HR-17 tenant cases ------------------------------------------------------------------------------------------------
CASE_FIELDS = ['survey_ref', 'head_name', 'origin_structure', 'origin_address', 'chainage', 'cts_no', 'usage', 'occupancy', 'carpet_area', 'occupied_since',
               'cut_off_date', 'contact', 'id_kind', 'id_last4', 'members', 'bank_last4', 'eligibility', 'eligibility_note', 'entitled_usage', 'entitled_area',
               'transit_rent', 'shifting_allowance']
MANUAL_MILESTONES = ['survey', 'notice_served', 'vacated', 'transit']
RELATIONS = ['self', 'spouse', 'son', 'daughter', 'father', 'mother', 'brother', 'sister', 'other']


def _members(rows):
    out = []
    for i, m in enumerate(rows or []):
        name = (m.get('name') or '').strip()[:120]
        rel = m.get('relation') or 'other'
        if not name: raise bad('Enter the member name', f'members[{i}]')
        if rel not in RELATIONS: raise bad('Choose the relation', f'members[{i}]')
        age = m.get('age')
        if age not in (None, '') and not (0 <= int(age) <= 120): raise bad('Check the age', f'members[{i}]')
        out.append({'name': name, 'relation': rel, 'age': int(age) if age not in (None, '') else None})
    return out


def _case_clean(c):
    for f in ('survey_ref', 'head_name', 'origin_structure'):
        setattr(c, f, (getattr(c, f) or '').strip())
    if not c.project_id: raise bad('Choose the project (alignment) the household is affected by', 'projectId')
    if c.project.entity_id != c.entity_id: raise bad('Project belongs to another company', 'projectId')
    if not c.survey_ref: raise bad('Enter the survey / PAH number', 'surveyRef')
    if not c.head_name: raise bad('Enter the head of household / shop owner', 'headName')
    if not c.origin_structure: raise bad('Enter the origin structure / door number', 'originStructure')
    if c.usage not in USAGE: raise bad('Choose the usage', 'usage')
    if c.occupancy not in OCCUPANCY: raise bad('Choose the occupancy', 'occupancy')
    if c.eligibility not in ELIGIBILITY: raise bad('Choose the eligibility', 'eligibility')
    if c.occupied_since and c.occupied_since > business_date(): raise bad('Occupancy date cannot be in the future', 'occupiedSince')
    for f, lab in (('id_last4', 'idLast4'), ('bank_last4', 'bankLast4')):
        v = (getattr(c, f) or '').strip()
        if v and not re.fullmatch(r'\d{4}', v): raise bad('Only the last 4 digits are stored', lab)
        setattr(c, f, v)
    c.contact = re.sub(r'[^\d+]', '', c.contact or '')[:15]
    if c.contact and not re.fullmatch(r'(\+91)?[6-9]\d{9}', c.contact): raise bad('Enter a valid 10-digit mobile', 'contact')
    c.members = _members(c.members)
    for f in ('carpet_area', 'entitled_area', 'transit_rent', 'shifting_allowance'):
        if Decimal(getattr(c, f) or 0) < 0: raise bad('Cannot be negative', f)


def _case_submit(c):
    _case_clean(c)
    if c.eligibility == 'pending': raise bad('Record the eligibility finding before verification', 'eligibility')
    if c.eligibility == 'eligible':
        if not c.entitled_usage or c.entitled_usage not in USAGE: raise bad('Set the entitled usage', 'entitledUsage')
        if not c.entitled_area or c.entitled_area <= 0: raise bad('Set the entitled rehab carpet area', 'entitledArea')
        late = c.cut_off_date and (not c.occupied_since or c.occupied_since > c.cut_off_date)
        if late and not (c.eligibility_note or '').strip():
            raise bad('Occupied after the cut-off date (or date unknown) — record the basis for eligibility', 'eligibilityNote')
    elif not (c.eligibility_note or '').strip(): raise bad('Record why the household is ineligible', 'eligibilityNote')
    require_proof(c, 'eligibility documents (survey form, cut-off proof, ID)')


def _case_approved(c):
    ms = dict(c.milestones)
    ms['eligibility_verified'] = {'on': str(business_date()), 'note': c.eligibility}
    if c.eligibility == 'eligible': ms['entitlement_approved'] = {'on': str(business_date()), 'note': f'{c.entitled_usage} {c.entitled_area} sq m'}
    c.milestones = ms


@transaction.atomic
def case_create(user, authz, entity, d):
    c = TenantCase(org_id=entity.org_id, entity=entity, created_by=user, updated_by=user)
    for f in CASE_FIELDS:
        if f in d: setattr(c, f, d[f])
    c.project, c.site = d.get('project'), d.get('site')
    acc.need(authz, c, 'create_draft')
    _case_clean(c)
    c.milestones = {'survey': {'on': str(business_date()), 'note': c.survey_ref}}
    c.effective_date = business_date()
    c.document_no = next_document_no(entity, c.DOC_TYPE)
    try:
        with transaction.atomic(): c.save()
    except IntegrityError: raise DomainError('This survey / PAH number is already registered on the project', code='DUPLICATE', status=409)
    return stamp(c, user, 'create')


@transaction.atomic
def case_update(user, authz, c, version, d):
    c = lock(c)
    editable(user, authz, c, version)
    for f in CASE_FIELDS:
        if f in d: setattr(c, f, d[f])
    if 'project' in d: c.project, c.site = d['project'], d.get('site')
    _case_clean(c)
    try:
        with transaction.atomic(): c.save()
    except IntegrityError: raise DomainError('This survey / PAH number is already registered on the project', code='DUPLICATE', status=409)
    return stamp(c, user, 'update')


@transaction.atomic
def case_transition(user, authz, c, version, action, note):
    c = lock(c)
    check_version(c, version)
    flow(user, authz, c, action, note, on_submit=_case_submit, on_approve=_case_approved)
    return c


@transaction.atomic
def milestone(user, authz, c, version, code, on, note):
    c = lock(c)
    check_version(c, version)
    if not acc.can(authz, 'tenant_case', 'manage', c): raise Forbidden('Not permitted')
    if code not in MANUAL_MILESTONES: raise bad('Choose a milestone', 'code')
    if c.status != 'approved' and code not in ('survey', 'notice_served'): raise DomainError('Verify the case first', code='INVALID_TRANSITION', status=409)
    on = on or business_date()
    if on > business_date(): raise bad('Milestone date cannot be in the future', 'on')
    ms = dict(c.milestones)
    ms[code] = {'on': str(on), 'note': (note or '')[:300], 'by': user.get_full_name() or user.username}
    c.milestones = ms
    return stamp(c, user, f'milestone', note, {'code': code})


# ---- rehab units -------------------------------------------------------------------------------------------------------
UNIT_FIELDS = ['building', 'unit_no', 'floor', 'usage', 'carpet_area']


@transaction.atomic
def unit_save(user, authz, project, d, unit=None):
    probe = TenantCase(org_id=project.org_id, entity_id=project.entity_id, project=project)
    if not acc.can(authz, 'tenant_case', 'manage', probe): raise Forbidden('Not permitted')
    u = unit or RehabUnit(org_id=project.org_id, entity_id=project.entity_id, project=project)
    if unit:
        u = RehabUnit.objects.select_for_update().get(pk=unit.pk)
        if d.get('expected_version') is not None and int(d['expected_version']) != u.version: raise DomainError('Changed by someone else — reload', code='VERSION_CONFLICT', status=409)
        if u.status in ('allotted', 'handed_over') and any(k in d for k in ('usage', 'carpet_area')): raise bad('An allotted unit cannot change usage / area', 'carpetArea')
    for f in UNIT_FIELDS:
        if f in d: setattr(u, f, (d[f].strip() if isinstance(d[f], str) else d[f]))
    if 'blocked' in d and u.status in ('available', 'blocked'):
        u.status = 'blocked' if d['blocked'] else 'available'
        u.blocked_reason = (d.get('blocked_reason') or '').strip()[:200] if d['blocked'] else ''
        if d['blocked'] and not u.blocked_reason: raise bad('Record why the unit is blocked', 'blockedReason')
    if not u.building or not u.unit_no: raise bad('Enter the building and unit number', 'unitNo')
    if u.usage not in USAGE: raise bad('Choose the usage', 'usage')
    if not u.carpet_area or Decimal(u.carpet_area) <= 0: raise bad('Carpet area must be positive', 'carpetArea')
    u.version += 1 if unit else 0
    try:
        with transaction.atomic(): u.save()
    except IntegrityError: raise DomainError('This unit already exists in the building', code='DUPLICATE', status=409)
    audit('rehab_unit.save', probe, actor=user, data={'unit': str(u), 'status': u.status})
    return u


def _sync_unit(unit):
    """Unit status follows its allotments (handover > final > provisional reservation)."""
    a = unit.allotments.filter(status__in=ACTIVE_ALLOT)
    if a.filter(status='handed_over').exists(): s = 'handed_over'
    elif a.filter(kind='final').exists(): s = 'allotted'
    elif a.exists(): s = 'reserved'
    else: s = 'blocked' if unit.status == 'blocked' else 'available'
    if s != unit.status:
        unit.status = s
        unit.save(update_fields=['status'])


# ---- allotments --------------------------------------------------------------------------------------------------------
def conflicts(a):
    """Active final allotments that this one would clash with (same unit, or the same case's other unit)."""
    if a.kind != 'final': return []
    qs = TenantAllotment.objects.filter(kind='final', status__in=ACTIVE_ALLOT).exclude(pk=a.pk)
    return list(qs.filter(unit_id=a.unit_id)) + [x for x in qs.filter(case_id=a.case_id) if x.unit_id != a.unit_id]


def _allot_clean(a):
    c, u = a.case, a.unit
    if a.kind not in ALLOT_KINDS: raise bad('Choose provisional or final', 'kind')
    if c.status != 'approved' or c.eligibility != 'eligible': raise DomainError('Only a verified, eligible case can be allotted', code='CASE_NOT_ELIGIBLE', status=409)
    if u.project_id != c.project_id: raise bad('Unit belongs to another project', 'unitId')
    if u.status == 'blocked': raise DomainError(f'Unit {u} is blocked — {u.blocked_reason}', code='UNIT_BLOCKED', status=409)
    if c.entitled_usage and u.usage != c.entitled_usage and u.usage != 'mixed': raise bad(f'Entitlement is {c.entitled_usage}; unit is {u.usage}', 'unitId')
    if u.carpet_area < c.entitled_area and not (a.reason or '').strip():
        raise bad(f'Unit is {u.carpet_area} sq m — below the {c.entitled_area} sq m entitlement; record the reason', 'reason')
    clash = conflicts(a)
    if clash:
        if not (a.override_reason or '').strip():
            nos = ', '.join(f'{x.document_no} ({x.case.head_name if x.case_id != a.case_id else "this case"} → {x.unit})' for x in clash)
            raise DomainError(f'Active final allotment exists: {nos}. Record an override reason — it needs override approval', code='ALLOTMENT_CONFLICT', status=409)
        a.override_of = clash[0]
    else:
        a.override_of, a.override_reason = None, ''


@transaction.atomic
def allot_create(user, authz, c, unit, d):
    a = TenantAllotment(org_id=c.org_id, entity_id=c.entity_id, project_id=c.project_id, site_id=c.site_id, case=c, unit=unit, created_by=user, updated_by=user,
                        kind=d.get('kind') or 'final', reason=(d.get('reason') or '').strip()[:500], override_reason=(d.get('override_reason') or '').strip()[:500],
                        lottery_ref=(d.get('lottery_ref') or '').strip()[:60])
    acc.need(authz, a, 'create_draft')
    _allot_clean(a)
    a.effective_date = business_date()
    a.document_no = next_document_no(c.entity, a.DOC_TYPE)
    a.save()
    return stamp(a, user, 'create', data={'unit': str(unit), 'override': bool(a.override_of_id)})


@transaction.atomic
def allot_update(user, authz, a, version, d):
    a = lock(a)
    editable(user, authz, a, version)
    for f in ('kind', 'reason', 'override_reason', 'lottery_ref'):
        if f in d: setattr(a, f, (d[f] or '').strip() if isinstance(d[f], str) else d[f])
    if 'unit' in d: a.unit = d['unit']
    _allot_clean(a)
    return stamp(a, user, 'update')


def _allot_submit(a):
    _allot_clean(a)


def _allot_approved(a, user):
    RehabUnit.objects.select_for_update().filter(pk=a.unit_id).first()
    clash = conflicts(a)
    allowed = {a.override_of_id} if a.override_of_id else set()
    if any(x.pk not in allowed for x in clash):
        raise DomainError('Another final allotment became active for this unit / case — return and re-check', code='ALLOTMENT_CONFLICT', status=409)
    now = timezone.now()
    for x in clash:  # authorised override: the earlier allotment is superseded in the same transaction
        x.status, x.superseded_at = 'superseded', now
        x.save(update_fields=['status', 'superseded_at', 'updated_at'])
        audit('tenant_allotment.superseded', x, actor=user, reason=a.override_reason, data={'by': a.document_no})
        _sync_unit(x.unit)
    a.approved_at = now
    if a.kind == 'final':
        ms = dict(a.case.milestones)
        ms['allotted'] = {'on': str(business_date()), 'note': f'{a.unit} ({a.document_no})'}
        TenantCase.objects.filter(pk=a.case_id).update(milestones=ms)


def allot_transitions(a, authz, user):
    out = base_transitions(a, authz, user)
    if a.status == 'approved' and a.kind == 'final' and acc.can(authz, 'tenant_allotment', 'handover', a): out.append('handover')
    if a.status == 'approved' and acc.can(authz, 'tenant_allotment', 'revoke', a): out.append('revoke')
    return out


@transaction.atomic
def allot_transition(user, authz, a, version, action, note):
    a = lock(a)
    check_version(a, version)
    if action == 'handover':
        if not acc.can(authz, 'tenant_allotment', 'handover', a): raise Forbidden('Not permitted')
        if a.status != 'approved' or a.kind != 'final': raise DomainError('Only an approved final allotment is handed over', code='INVALID_TRANSITION', status=409)
        if not (note or '').strip(): raise DomainError('Record the possession / key receipt reference', field_errors={'note': ['Required']})
        require_proof(a, 'handover proof (possession letter, key receipt or photo)')
        a.status, a.handed_over_at, a.handover_note = 'handed_over', timezone.now(), note.strip()[:500]
        ms = dict(a.case.milestones)
        ms['handed_over'] = {'on': str(business_date()), 'note': a.handover_note}
        TenantCase.objects.filter(pk=a.case_id).update(milestones=ms)
        stamp(a, user, 'handover', note)
        _sync_unit(a.unit)
        return a
    if action == 'revoke':
        if not acc.can(authz, 'tenant_allotment', 'revoke', a): raise Forbidden('Not permitted')
        if a.status != 'approved': raise DomainError('Only an approved, not handed-over allotment can be revoked', code='INVALID_TRANSITION', status=409)
        if not (note or '').strip(): raise DomainError('Record the reason', field_errors={'note': ['Required']})
        a.status = 'cancelled'
        stamp(a, user, 'revoke', note)
        _sync_unit(a.unit)
        return a
    try:
        with transaction.atomic():
            flow(user, authz, a, action, note, on_submit=_allot_submit, on_approve=lambda o: _allot_approved(o, user),
                 amount=lambda o: Decimal('1') if o.override_of_id else Z)
    except IntegrityError:
        raise DomainError('A unit cannot have two active final allotments', code='ALLOTMENT_CONFLICT', status=409)
    if a.status == 'approved': _sync_unit(a.unit)
    return a


# ---- HR-18 parking -----------------------------------------------------------------------------------------------------
PLATE = re.compile(r'^([A-Z]{2}\d{1,2}[A-Z]{0,3}\d{1,4}|\d{2}BH\d{4}[A-Z]{1,2})$')
FITS = {'car': {'car', 'ev'}, 'ev': {'ev'}, 'two_wheeler': {'two_wheeler'}, 'truck': {'truck', 'car'}, 'visitor': {'car', 'ev', 'two_wheeler'}, 'official': {'car', 'ev'}}
VEHICLE_KINDS = ['car', 'ev', 'two_wheeler', 'truck']


def plate(v):
    p = re.sub(r'[\s\-.]', '', (v or '').upper())
    if not PLATE.fullmatch(p): raise bad('Enter a valid registration number (e.g. MH12AB1234 or 22BH1234AA)', 'vehicleNo')
    return p


@transaction.atomic
def bay_save(user, authz, entity, d, bay=None):
    probe = ParkingAllocation(org_id=entity.org_id, entity=entity, project=d.get('project') if 'project' in d else (bay.project if bay else None))
    if not acc.can(authz, 'parking_allocation', 'manage', probe): raise Forbidden('Not permitted')
    b = ParkingBay.objects.select_for_update().get(pk=bay.pk) if bay else ParkingBay(org_id=entity.org_id, entity=entity)
    if bay and d.get('expected_version') is not None and int(d['expected_version']) != b.version: raise DomainError('Changed by someone else — reload', code='VERSION_CONFLICT', status=409)
    for f in ('building', 'level', 'code', 'category', 'covered', 'ev_charger', 'is_active', 'notes', 'project', 'site'):
        if f in d: setattr(b, f, d[f].strip() if isinstance(d[f], str) else d[f])
    b.code = (b.code or '').upper()
    if not b.building or not b.code: raise bad('Enter the building / yard and bay code', 'code')
    if b.category not in BAY_CATEGORIES: raise bad('Choose the bay category', 'category')
    if b.site_id and b.site.project_id != b.project_id: raise bad('Site does not belong to the project', 'siteId')
    if b.category == 'ev' and not b.ev_charger: raise bad('An EV bay needs a charger', 'evCharger')
    if bay and not b.is_active and b.allocations.filter(status='approved', end_date__gte=business_date()).exists():
        raise DomainError('Release the confirmed allocations before deactivating the bay', code='BAY_IN_USE', status=409)
    if bay: b.version += 1
    try:
        with transaction.atomic(): b.save()
    except IntegrityError: raise DomainError('This bay code already exists in the building', code='DUPLICATE', status=409)
    audit('parking_bay.save', probe, actor=user, data={'bay': f'{b.building}/{b.code}', 'active': b.is_active})
    return b


def overlaps(bay_id, start, end, exclude=None):
    qs = ParkingAllocation.objects.filter(bay_id=bay_id, status='approved', start_date__lte=end, end_date__gte=start)
    if exclude: qs = qs.exclude(pk=exclude)
    return qs


def _vehicle_overlaps(a, start, end):
    return ParkingAllocation.objects.filter(entity_id=a.entity_id, vehicle_no=a.vehicle_no, status='approved', start_date__lte=end, end_date__gte=start).exclude(pk=a.pk)


def _alloc_clean(a):
    b = a.bay
    if not b.is_active: raise DomainError('This bay is not in use', code='BAY_INACTIVE', status=409)
    if a.party_kind not in PARTY_KINDS: raise bad('Choose who the bay is for', 'partyKind')
    if a.party_kind == 'employee':
        if not a.employee_id: raise bad('Choose the employee', 'employeeId')
        if a.employee.status not in ('active', 'notice') or a.employee.entity_id != a.entity_id: raise bad('Employee must be active in this company', 'employeeId')
        a.party_name = a.employee.name
    else:
        a.employee = None
    if a.party_kind == 'tenant':
        c = a.tenant_case
        if not c: raise bad('Choose the R&R case', 'tenantCaseId')
        if c.entity_id != a.entity_id or c.status != 'approved': raise bad('The R&R case must be verified in this company', 'tenantCaseId')
        if not c.allotments.filter(status__in=['approved', 'handed_over']).exists(): raise bad('Parking is given only after a rehab unit is allotted to this case', 'tenantCaseId')
        a.party_name = f'R&R {c.document_no}'  # never the household name: parking staff do not see tenant PII
    else:
        a.tenant_case = None
    a.party_name = (a.party_name or '').strip()[:120]
    if not a.party_name: raise bad('Enter the party / driver name', 'partyName')
    a.vehicle_no = plate(a.vehicle_no)
    if a.vehicle_kind not in VEHICLE_KINDS: raise bad('Choose the vehicle type', 'vehicleKind')
    if a.vehicle_kind not in FITS.get(b.category, set()): raise bad(f'A {a.vehicle_kind.replace("_", " ")} cannot use a {b.category.replace("_", " ")} bay', 'bayId')
    if b.category == 'visitor' and a.party_kind not in ('visitor', 'client_official', 'contractor'): raise bad('Visitor bays are for visitors / client officials / contractors', 'bayId')
    if b.category == 'official' and a.party_kind not in ('client_official', 'company_vehicle'): raise bad('Official bays are for client officials and company vehicles', 'bayId')
    if not a.start_date or not a.end_date or a.end_date < a.start_date: raise bad('End date must be on or after the start', 'endDate')
    if a.end_date < business_date(): raise bad('Allocation is already over', 'endDate')
    if (a.end_date - a.start_date).days > 366: raise bad('Allocate at most one year at a time — extend later', 'endDate')
    if a.party_kind == 'visitor' and (a.end_date - a.start_date).days > 30: raise bad('Visitor bays are for at most 30 days', 'endDate')


def _confirm_check(a, start, end):
    ParkingBay.objects.select_for_update().get(pk=a.bay_id)  # serialise confirmations of the same bay
    clash = overlaps(a.bay_id, start, end, exclude=a.pk).first()
    if clash:
        raise DomainError(f'Bay {a.bay.code} is already confirmed to {clash.party_name} ({clash.vehicle_no}) {clash.start_date:%d %b} – {clash.end_date:%d %b %Y} ({clash.document_no})',
                          code='BAY_OVERLAP', status=409)
    v = _vehicle_overlaps(a, start, end).select_related('bay').first()
    if v: raise DomainError(f'{a.vehicle_no} already holds bay {v.bay.code} for these dates ({v.document_no})', code='VEHICLE_ALREADY_ALLOCATED', status=409)


def _hist(a, user, action, frm=None, to=None, note=''):
    a.history = list(a.history) + [{'at': timezone.now().isoformat(), 'by': user.get_full_name() or user.username, 'action': action,
                                    'from': str(frm) if frm else None, 'to': str(to) if to else None, 'note': (note or '')[:300]}]


@transaction.atomic
def alloc_create(user, authz, bay, d):
    a = ParkingAllocation(org_id=bay.org_id, entity_id=bay.entity_id, project_id=bay.project_id, site_id=bay.site_id, bay=bay, created_by=user, updated_by=user)
    for f in ('party_kind', 'employee', 'tenant_case', 'party_name', 'vehicle_no', 'vehicle_kind', 'start_date', 'end_date', 'purpose'):
        if f in d: setattr(a, f, d[f])
    acc.need(authz, a, 'create_draft')
    _alloc_clean(a)
    a.effective_date = a.start_date
    a.document_no = next_document_no(bay.entity, a.DOC_TYPE)
    _hist(a, user, 'requested', a.start_date, a.end_date)
    a.save()
    return stamp(a, user, 'create', data={'bay': bay.code, 'vehicle': a.vehicle_no})


@transaction.atomic
def alloc_update(user, authz, a, version, d):
    a = lock(a)
    editable(user, authz, a, version)
    for f in ('party_kind', 'employee', 'tenant_case', 'party_name', 'vehicle_no', 'vehicle_kind', 'start_date', 'end_date', 'purpose', 'bay'):
        if f in d: setattr(a, f, d[f])
    _alloc_clean(a)
    a.effective_date = a.start_date
    return stamp(a, user, 'update')


def alloc_transitions(a, authz, user):
    out = base_transitions(a, authz, user)
    if a.status == 'approved':
        if acc.can(authz, 'parking_allocation', 'release', a) or (a.employee_id and a.employee.user_id == user.pk): out.append('release')
        if acc.can(authz, 'parking_allocation', 'approve', a): out.append('extend')
    return out


@transaction.atomic
def alloc_transition(user, authz, a, version, action, note, new_end=None):
    a = lock(a)
    check_version(a, version)
    if action == 'release':
        mine = a.employee_id and a.employee.user_id == user.pk
        if not (acc.can(authz, 'parking_allocation', 'release', a) or mine): raise Forbidden('Not permitted')
        if a.status != 'approved': raise DomainError('Only a confirmed allocation is released', code='INVALID_TRANSITION', status=409)
        old = a.end_date
        a.end_date = max(min(a.end_date, business_date()), a.start_date)
        a.status, a.released_at = 'released', timezone.now()
        _hist(a, user, 'released', old, a.end_date, note)
        return stamp(a, user, 'release', note, {'bay': a.bay.code})
    if action == 'extend':
        if not acc.can(authz, 'parking_allocation', 'approve', a): raise Forbidden('Extensions are confirmed by the parking approver')
        if a.status != 'approved': raise DomainError('Only a confirmed allocation is extended', code='INVALID_TRANSITION', status=409)
        if not new_end or new_end <= a.end_date: raise bad('New end date must be after the current end', 'endDate')
        if (new_end - a.start_date).days > 366 * 2: raise bad('Re-allocate for periods beyond two years', 'endDate')
        _confirm_check(a, a.end_date + timedelta(days=1), new_end)  # extension uses the same overlap rule
        old = a.end_date
        a.end_date = new_end
        _hist(a, user, 'extended', old, new_end, note)
        return stamp(a, user, 'extend', note, {'bay': a.bay.code, 'to': str(new_end)})
    def on_approve(o):
        if o.created_by_id == user.pk and not acc.can(authz, 'parking_allocation', 'manage', o): raise Forbidden('You cannot confirm your own request')
        _alloc_clean(o)
        _confirm_check(o, o.start_date, o.end_date)  # checked at confirmation, under the bay lock
        _hist(o, user, 'confirmed', o.start_date, o.end_date, note)
    flow(user, authz, a, action, note, on_submit=_alloc_clean, pre_approve=lambda o: _alloc_clean(o) or _confirm_check(o, o.start_date, o.end_date), on_approve=on_approve)
    return a


def expire_parking(today=None):
    today = today or business_date()
    n = 0
    for a in ParkingAllocation.objects.filter(status='approved', end_date__lt=today):
        a.status = 'expired'
        a.history = list(a.history) + [{'at': timezone.now().isoformat(), 'by': 'system', 'action': 'expired', 'from': None, 'to': str(a.end_date), 'note': ''}]
        a.save(update_fields=['status', 'history', 'updated_at']); n += 1
    return n


def availability(entity_id, start, end, project_id=None, category=None, building=None):
    qs = ParkingBay.objects.filter(entity_id=entity_id, is_active=True).select_related('project', 'site')
    if project_id == 'HO': qs = qs.filter(project__isnull=True)
    elif project_id: qs = qs.filter(project_id=project_id)
    if category: qs = qs.filter(category=category)
    if building: qs = qs.filter(building=building)
    busy = {}
    for a in ParkingAllocation.objects.filter(bay__in=qs, status__in=['approved', 'in_review'], start_date__lte=end, end_date__gte=start).order_by('start_date'):
        busy.setdefault(a.bay_id, []).append(a)
    out = []
    for b in qs:
        al = busy.get(b.pk, [])
        conf = [x for x in al if x.status == 'approved']
        out.append((b, 'occupied' if conf else 'requested' if al else 'free', al))
    return out
