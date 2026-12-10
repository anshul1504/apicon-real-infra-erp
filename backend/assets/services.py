"""AS-01–06 asset services.

Lock order: asset → issue / disposal / job → depreciation run → lines. Money is server computed (2 dp half-up).
Availability is always derived (refresh) from status, open custody and blocking maintenance — never set by hand.
"""
import re
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from core.services import DomainError, Forbidden, audit, bump, business_date, check_version, emit, next_document_no
from iam.models import User
from workflow import engine
from .models import (AssetVerification, VerificationLine, Asset, AssetIssue, AssetDisposal, DepreciationRun, DepreciationLine, MaintenanceJob, CATEGORY_POLICY, METHODS, CONDITIONS,
                     RECIPIENT_TYPES, DISPOSAL_TYPES, JOB_KINDS, JOB_STAGES, PRIORITIES, OPEN_CUSTODY, OPEN_JOB)

Z = Decimal('0')
EDITABLE = ('draft', 'returned', 'rejected')


def r2(v): return Decimal(v or 0).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
def s(v): return f'{Decimal(v).quantize(Decimal("0.01"))}' if v is not None else None
def who(u): return (u.get_full_name() or u.username) if u else None


def need(authz, obj, action):
    if not authz.can(obj.RESOURCE, action, obj).allowed:
        raise Forbidden('Not permitted for this record')


def stamp(obj, user, action, note='', data=None):
    obj.save()
    bump(obj, user)
    audit(f'{obj.RESOURCE}.{action}', obj, actor=user, reason=note, data=data or {})
    emit(f'{obj.RESOURCE}.{action}', f'{obj.RESOURCE}:{obj.pk}:{obj.version}:{action}',
         {'id': str(obj.pk), 'entityId': str(obj.entity_id), 'projectId': str(obj.project_id) if obj.project_id else None, **(data or {})})
    return obj


def flow(user, authz, obj, action, note='', on_submit=None, on_approve=None, on_close=None, maker_only=True):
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
        if maker_only and obj.created_by_id != user.pk: raise Forbidden('Only the maker can cancel this draft')
        if not (note or '').strip(): raise DomainError('Record the cancellation reason', field_errors={'note': ['Required']})
        engine.cancel(obj)
        obj.status = 'cancelled'
        if on_close: on_close(obj, 'cancelled')
    else:
        raise DomainError(f'Cannot {action} a {obj.status.replace("_", " ")} record', code='INVALID_TRANSITION', status=409)
    return stamp(obj, user, action, note)


def with_precheck(fn, pre):
    fn.precheck = pre
    return fn


def transitions(obj, authz, user, maker_only=True):
    out = []
    if obj.status in EDITABLE and (obj.created_by_id == user.pk or not maker_only) and authz.can(obj.RESOURCE, 'submit', obj).allowed:
        out += ['submit', 'cancel']
    if obj.status == 'in_review' and engine.eligible_task(obj, user, authz)[0]:
        out += ['approve', 'return', 'reject']
    return out


def editable(user, authz, obj, version, maker_only=True):
    need(authz, obj, 'edit_draft')
    check_version(obj, version)
    if obj.status not in EDITABLE: raise DomainError('Only drafts can be edited', code='INVALID_TRANSITION', status=409)
    if maker_only and obj.created_by_id != user.pk: raise Forbidden('Only the maker can edit this draft')


def org_user(org_id, pk, field):
    if not pk: return None
    u = User.objects.filter(pk=pk, org_id=org_id, is_active=True).first()
    if not u: raise DomainError('Choose an active user of this organisation', field_errors={field: ['Invalid']})
    return u


def check_vendor(vendor, entity_id, field='vendorId'):
    if vendor is None: return None
    if str(vendor.entity_id) != str(entity_id) or vendor.status != 'active':
        raise DomainError('Choose an active vendor of this company', field_errors={field: ['Invalid']})
    return vendor


def check_place(obj):
    if obj.site_id and (not obj.project_id or str(obj.site.project_id) != str(obj.project_id)):
        raise DomainError('Site does not belong to the chosen project', field_errors={'siteId': ['Invalid']})
    if obj.project_id:
        if str(obj.project.entity_id) != str(obj.entity_id): raise DomainError('Project belongs to another company', field_errors={'projectId': ['Invalid']})
        if obj.project.status == 'closed': raise DomainError('This project is closed', code='PROJECT_CLOSED', status=409)


# ---- availability ------------------------------------------------------------------------------------------------------
def open_custody(asset):
    return asset.issues.filter(status__in=OPEN_CUSTODY).first()


def blocking_jobs(asset):
    return asset.jobs.filter(status__in=OPEN_JOB, blocks_issue=True)


def refresh(asset):
    if asset.status == 'disposed': a = 'disposed'
    elif asset.status != 'active': a = 'not_commissioned'
    else:
        c = open_custody(asset)
        if c: a = 'issued' if c.status == 'issued' else 'reserved'
        elif blocking_jobs(asset).exists(): a = 'maintenance'
        else: a = 'available'
    if a != asset.availability:
        Asset.objects.filter(pk=asset.pk).update(availability=a)
        asset.availability = a
    return a


def flags(a, today=None):
    """Exceptions shown on the register: calibration / insurance / service due, overdue custody, open blocking jobs."""
    today = today or business_date()
    out = []
    if a.status in ('active', 'approved'):
        if a.calibration_required:
            if not a.calibration_valid_to or a.calibration_valid_to < today: out.append('calibration_expired')
            elif a.calibration_valid_to <= today + timedelta(days=30): out.append('calibration_due')
        if a.insurance_valid_to:
            if a.insurance_valid_to < today: out.append('insurance_expired')
            elif a.insurance_valid_to <= today + timedelta(days=30): out.append('insurance_due')
        if a.next_service_due and a.next_service_due <= today + timedelta(days=15):
            out.append('service_overdue' if a.next_service_due < today else 'service_due')
    if a.availability == 'issued':
        c = a.issues.filter(status='issued').first()
        if c and c.due_return and c.due_return < today: out.append('return_overdue')
    if a.availability == 'maintenance': out.append('under_maintenance')
    if a.status == 'active':
        if a.last_verification == 'missing': out.append('verification_missing')
        elif (not a.last_verified_on or a.last_verified_on < today - timedelta(days=365)) and a.put_to_use_on and a.put_to_use_on < today - timedelta(days=365):
            out.append('verification_due')
    return out


# ---- AS-01 asset master ------------------------------------------------------------------------------------------------
def default_wdv_rate(life_months, cost, residual):
    years = Decimal(life_months) / 12
    if years <= 0 or not cost: return Z
    ratio = (Decimal(residual or 0) / Decimal(cost)) if residual and Decimal(residual) > 0 else Decimal('0.05')
    return r2((1 - Decimal(float(ratio) ** (1 / float(years)))) * 100)


def policy_defaults(category, cost):
    name, years, calib = CATEGORY_POLICY.get(category, CATEGORY_POLICY['other'])
    residual = r2(Decimal(cost or 0) * Decimal('0.05'))
    return {'life_months': years * 12, 'residual_value': residual, 'calibration_required': calib,
            'wdv_rate': default_wdv_rate(years * 12, cost, residual), 'policy_basis': f'Companies Act 2013 Sch. II — {name}: {years} years, 5% residual'}


FIELDS = ['tag', 'name', 'category', 'make', 'model_no', 'serial_no', 'location', 'invoice_no', 'po_ref', 'acquisition_date', 'cost', 'method',
          'life_months', 'wdv_rate', 'residual_value', 'policy_basis', 'opening_accumulated', 'opening_as_of', 'critical', 'calibration_required', 'calibration_valid_to',
          'calibration_cert_no', 'insurance_policy', 'insurance_valid_to', 'service_interval_days', 'next_service_due', 'notes', 'custodian', 'vendor',
          'project', 'site']
DETAIL_FIELDS = ['location', 'custodian', 'project', 'site', 'critical', 'calibration_valid_to', 'calibration_cert_no', 'insurance_policy',
                 'insurance_valid_to', 'service_interval_days', 'next_service_due', 'notes']


def _asset_fields(a, d, allowed=FIELDS):
    for k in allowed:
        if k in d: setattr(a, k, d[k] if d[k] is not None or k not in ('tag', 'name', 'make', 'model_no', 'serial_no', 'location', 'invoice_no', 'po_ref',
                                                                          'policy_basis', 'calibration_cert_no', 'insurance_policy', 'notes') else '')
    a.tag = re.sub(r'[^A-Z0-9/_-]', '', (a.tag or '').upper())
    a.name = (a.name or '').strip()
    if not a.tag or not a.name: raise DomainError('Asset tag and name are required', field_errors={'tag': ['Required']})
    if a.category not in CATEGORY_POLICY: raise DomainError('Choose an asset category', field_errors={'category': ['Invalid']})
    if a.method not in METHODS: raise DomainError('Choose SLM or WDV', field_errors={'method': ['Invalid']})
    if not a.cost or Decimal(a.cost) <= 0: raise DomainError('Capitalised cost must be more than zero', field_errors={'cost': ['Invalid']})
    if not a.acquisition_date: raise DomainError('Acquisition date is required', field_errors={'acquisitionDate': ['Required']})
    if a.acquisition_date > business_date(): raise DomainError('Acquisition date cannot be in the future', field_errors={'acquisitionDate': ['Future']})
    pol = policy_defaults(a.category, a.cost)
    if not a.life_months: a.life_months = pol['life_months']
    if a.life_months > 600: raise DomainError('Useful life looks wrong (over 50 years)', field_errors={'lifeMonths': ['Invalid']})
    if a.residual_value is None: a.residual_value = pol['residual_value']
    a.residual_value = r2(a.residual_value)
    if a.residual_value < 0 or a.residual_value >= Decimal(a.cost): raise DomainError('Residual value must be below cost', field_errors={'residualValue': ['Invalid']})
    if a.wdv_rate is None: a.wdv_rate = Z
    if a.opening_accumulated is None: a.opening_accumulated = Z
    if a.method == 'wdv' and (not a.wdv_rate or Decimal(a.wdv_rate) <= 0):
        a.wdv_rate = default_wdv_rate(a.life_months, a.cost, a.residual_value)
    if a.method == 'wdv' and Decimal(a.wdv_rate) >= 100: raise DomainError('WDV rate must be below 100%', field_errors={'wdvRate': ['Invalid']})
    a.opening_accumulated = r2(a.opening_accumulated)
    if a.opening_accumulated < 0 or a.opening_accumulated > Decimal(a.cost) - a.residual_value:
        raise DomainError('Opening accumulated depreciation cannot exceed cost less residual', field_errors={'openingAccumulated': ['Invalid']})
    if a.opening_accumulated > 0:
        if not a.opening_as_of: raise DomainError('Give the date the opening depreciation is computed up to', field_errors={'openingAsOf': ['Required']})
        if a.opening_as_of < a.acquisition_date or a.opening_as_of > business_date():
            raise DomainError('Opening depreciation date must be between acquisition and today', field_errors={'openingAsOf': ['Invalid']})
    else:
        a.opening_as_of = None
    if not a.policy_basis:
        a.policy_basis = pol['policy_basis'] if a.life_months == pol['life_months'] else f'Management estimate: {a.life_months} months'
    if a.service_interval_days and not a.next_service_due and a.acquisition_date:
        a.next_service_due = a.acquisition_date + timedelta(days=a.service_interval_days)
    if a.custodian_id and str(a.custodian.org_id) != str(a.org_id): raise DomainError('Custodian must belong to this organisation', field_errors={'custodianId': ['Invalid']})
    check_vendor(a.vendor, a.entity_id)
    check_place(a)
    clash = Asset.objects.filter(entity_id=a.entity_id, tag=a.tag).exclude(status__in=['cancelled', 'rejected']).exclude(pk=a.pk)
    if clash.exists(): raise DomainError(f'Asset tag {a.tag} already exists in this company', code='DUPLICATE_TAG', status=409, field_errors={'tag': ['Duplicate']})


@transaction.atomic
def asset_create(user, authz, entity, d):
    a = Asset(org=entity.org, entity=entity, created_by=user, updated_by=user, effective_date=business_date(), residual_value=None,
              calibration_required=CATEGORY_POLICY.get(d.get('category'), CATEGORY_POLICY['other'])[2])
    for k in ('project', 'site'):
        if d.get(k): setattr(a, k, d[k])
    need(authz, a, 'create_draft')
    _asset_fields(a, d)
    a.document_no = next_document_no(entity, a.DOC_TYPE)
    try:
        with transaction.atomic(): a.save()
    except IntegrityError as e:
        if 'unique_asset_tag' not in str(e): raise
        raise DomainError(f'Asset tag {a.tag} already exists in this company', code='DUPLICATE_TAG', status=409, field_errors={'tag': ['Duplicate']})
    return stamp(a, user, 'create')


@transaction.atomic
def asset_update(user, authz, a, version, d):
    a = Asset.objects.select_for_update().get(pk=a.pk)
    editable(user, authz, a, version)
    _asset_fields(a, d)
    return stamp(a, user, 'update')


@transaction.atomic
def asset_transition(user, authz, a, version, action, note):
    a = Asset.objects.select_for_update().get(pk=a.pk)
    check_version(a, version)

    def approved(o):
        o.accumulated = o.opening_accumulated
        if o.opening_accumulated > 0: o.dep_posted_to = o.opening_as_of  # migrated asset: next run continues after the opening date
    return flow(user, authz, a, action, note, on_submit=lambda o: _asset_fields(o, {}), on_approve=approved)


@transaction.atomic
def asset_commission(user, authz, a, version, put_to_use_on, note=''):
    """Commissioning is a separate, audited step after finance verifies cost: depreciation starts from put-to-use date."""
    a = Asset.objects.select_for_update().get(pk=a.pk)
    need(authz, a, 'commission')
    check_version(a, version)
    if a.status != 'approved': raise DomainError('Only a verified (approved) asset can be commissioned', code='INVALID_TRANSITION', status=409)
    if not put_to_use_on: raise DomainError('Put-to-use date is required', field_errors={'putToUseOn': ['Required']})
    if put_to_use_on < a.acquisition_date or put_to_use_on > business_date():
        raise DomainError('Put-to-use date must be between acquisition and today', field_errors={'putToUseOn': ['Invalid']})
    if a.opening_accumulated > 0 and a.opening_as_of and put_to_use_on > a.opening_as_of:
        raise DomainError('A migrated asset must have been in use by its opening depreciation date', field_errors={'putToUseOn': ['Invalid']})
    if a.calibration_required and (not a.calibration_valid_to or a.calibration_valid_to < put_to_use_on):
        raise DomainError('Record a valid calibration certificate before commissioning this instrument', code='CALIBRATION_REQUIRED', status=409,
                          field_errors={'calibrationValidTo': ['Required']})
    a.status, a.put_to_use_on, a.commissioned_at, a.commissioned_by, a.commission_note = 'active', put_to_use_on, timezone.now(), user, (note or '').strip()
    if a.service_interval_days and not a.next_service_due: a.next_service_due = put_to_use_on + timedelta(days=a.service_interval_days)
    stamp(a, user, 'commission', note, {'putToUseOn': str(put_to_use_on)})
    refresh(a)
    return a


@transaction.atomic
def asset_details(user, authz, a, version, d):
    """Non-financial upkeep after verification (location, custodian, calibration, insurance, service plan). Cost / policy stay frozen."""
    a = Asset.objects.select_for_update().get(pk=a.pk)
    need(authz, a, 'commission')
    check_version(a, version)
    if a.status not in ('approved', 'active'): raise DomainError('Details can only be maintained on a verified asset', code='INVALID_TRANSITION', status=409)
    before = {k: str(getattr(a, k + '_id' if k in ('custodian', 'project', 'site') else k)) for k in DETAIL_FIELDS if k in d}
    for k in DETAIL_FIELDS:
        if k in d: setattr(a, k, d[k] if d[k] is not None or k not in ('location', 'calibration_cert_no', 'insurance_policy', 'notes') else '')
    if a.custodian_id and str(a.custodian.org_id) != str(a.org_id): raise DomainError('Custodian must belong to this organisation', field_errors={'custodianId': ['Invalid']})
    check_place(a)
    stamp(a, user, 'details', d.get('reason', ''), {'before': before})
    refresh(a)
    return a


@transaction.atomic
def asset_archive(user, authz, a, version, reason):
    a = Asset.objects.select_for_update().get(pk=a.pk)
    need(authz, a, 'archive')
    check_version(a, version)
    if not (reason or '').strip(): raise DomainError('Record why the asset is archived', field_errors={'reason': ['Required']})
    if a.status == 'approved' and (a.issues.exclude(status__in=['cancelled', 'rejected']).exists() or a.depreciation.filter(posted=True).exists()):
        raise DomainError('Asset has custody or depreciation history; dispose it instead', code='ASSET_IN_USE', status=409)
    if a.status not in ('disposed', 'approved'):
        raise DomainError('Archive only after disposal (or an uncommissioned registration error)', code='INVALID_TRANSITION', status=409)
    if open_custody(a): raise DomainError('Close the open custody first', code='CUSTODY_OPEN', status=409)
    a.status, a.archived_at, a.archive_reason = 'archived', timezone.now(), reason.strip()
    stamp(a, user, 'archive', reason)
    return a


# ---- AS-02 / AS-03 custody ---------------------------------------------------------------------------------------------
def _issuable(a, on=None):
    if a.status != 'active': raise DomainError('Only a commissioned asset can be issued', code='ASSET_NOT_ACTIVE', status=409)
    other = open_custody(a)
    if other: raise DomainError(f'{a.tag} is already {other.status.replace("_", " ")} under {other.document_no}', code='CUSTODY_OPEN', status=409)
    if blocking_jobs(a).exists():
        raise DomainError(f'{a.tag} has open maintenance that blocks issue', code='MAINTENANCE_OPEN', status=409)
    if a.calibration_required and (not a.calibration_valid_to or a.calibration_valid_to < (on or business_date())):
        raise DomainError(f'{a.tag} calibration has expired; calibrate before issue', code='CALIBRATION_EXPIRED', status=409)


def _issue_fields(i, d):
    for k in ['recipient_type', 'recipient', 'recipient_vendor', 'recipient_name', 'location', 'purpose', 'issue_date', 'due_return', 'condition_out',
              'accessories', 'project', 'site']:
        if k in d: setattr(i, k, d[k] if d[k] is not None or k not in ('recipient_name', 'location', 'purpose', 'accessories') else '')
    if i.recipient_type not in RECIPIENT_TYPES: raise DomainError('Choose employee, sub-contractor or site', field_errors={'recipientType': ['Invalid']})
    if i.recipient_type == 'employee':
        if not i.recipient_id: raise DomainError('Choose the employee receiving the asset', field_errors={'recipientId': ['Required']})
        if str(i.recipient.org_id) != str(i.org_id): raise DomainError('Recipient must belong to this organisation', field_errors={'recipientId': ['Invalid']})
        i.recipient_name = who(i.recipient)
        i.recipient_vendor = None
    elif i.recipient_type == 'subcontractor':
        if not i.recipient_vendor_id: raise DomainError('Choose the sub-contractor', field_errors={'recipientVendorId': ['Required']})
        check_vendor(i.recipient_vendor, i.entity_id, 'recipientVendorId')
        i.recipient_name = i.recipient_vendor.legal_name
        i.recipient = None
    else:
        i.recipient = i.recipient_vendor = None
        if not i.site_id: raise DomainError('Choose the receiving site', field_errors={'siteId': ['Required']})
        i.recipient_name = f'Site {i.site.code}'
    i.recipient_name = (i.recipient_name or '').strip()
    if not i.issue_date: raise DomainError('Issue date is required', field_errors={'issueDate': ['Required']})
    if i.due_return and i.due_return < i.issue_date: raise DomainError('Due return is before the issue date', field_errors={'dueReturn': ['Invalid']})
    if i.condition_out not in CONDITIONS or i.condition_out == 'unserviceable':
        raise DomainError('Record a serviceable condition at issue', field_errors={'conditionOut': ['Invalid']})
    if i.issue_date < (i.asset.put_to_use_on or i.issue_date): raise DomainError('Issue date is before the asset was commissioned', field_errors={'issueDate': ['Invalid']})
    check_place(i)


@transaction.atomic
def issue_create(user, authz, asset, d):
    a = Asset.objects.select_for_update().get(pk=asset.pk)
    i = AssetIssue(org=a.org, entity=a.entity, asset=a, created_by=user, updated_by=user, effective_date=business_date(),
                   project=d.get('project') or a.project, site=d.get('site') if 'site' in d else a.site)
    need(authz, i, 'create_draft')
    _issue_fields(i, {k: v for k, v in d.items() if k not in ('project', 'site')})
    _issuable(a, i.issue_date)
    i.document_no = next_document_no(a.entity, i.DOC_TYPE)
    i.save()
    return stamp(i, user, 'create', data={'assetId': str(a.pk)})


@transaction.atomic
def issue_update(user, authz, i, version, d):
    i = AssetIssue.objects.select_for_update().get(pk=i.pk)
    editable(user, authz, i, version)
    _issue_fields(i, d)
    return stamp(i, user, 'update')


@transaction.atomic
def issue_transition(user, authz, i, version, action, note):
    a = Asset.objects.select_for_update().get(pk=i.asset_id)  # asset lock serialises concurrent reservations
    i = AssetIssue.objects.select_for_update().get(pk=i.pk)
    check_version(i, version)

    def reserve(o):
        _issue_fields(o, {})
        _issuable(a, o.issue_date)

    def released(o, outcome): pass
    try:
        with transaction.atomic():
            out = flow(user, authz, i, action, note, on_submit=reserve, on_close=released)
    except IntegrityError as e:
        if 'one_open_custody_per_asset' not in str(e): raise
        raise DomainError(f'{a.tag} was just reserved by another issue', code='CUSTODY_OPEN', status=409)
    refresh(a)
    return out


@transaction.atomic
def issue_handover(user, authz, i, version, acknowledged_by, condition=None):
    a = Asset.objects.select_for_update().get(pk=i.asset_id)
    i = AssetIssue.objects.select_for_update().get(pk=i.pk)
    need(authz, i, 'handover')
    check_version(i, version)
    if i.status != 'approved': raise DomainError('Only an approved issue can be handed over', code='INVALID_TRANSITION', status=409)
    if not (acknowledged_by or '').strip(): raise DomainError('Record who signed for the asset', field_errors={'acknowledgedBy': ['Required']})
    if condition:
        if condition not in CONDITIONS or condition == 'unserviceable': raise DomainError('Invalid handover condition', field_errors={'conditionOut': ['Invalid']})
        i.condition_out = condition
    i.status, i.handed_over_at, i.handed_over_by, i.acknowledged_by = 'issued', timezone.now(), user, acknowledged_by.strip()
    stamp(i, user, 'handover', data={'assetId': str(a.pk), 'recipient': i.recipient_name})
    refresh(a)
    return i


@transaction.atomic
def issue_return(user, authz, i, version, d):
    """AS-03. A repeat acknowledgement of an already-returned issue returns the existing result (no new custody change)."""
    a = Asset.objects.select_for_update().get(pk=i.asset_id)
    i = AssetIssue.objects.select_for_update().get(pk=i.pk)
    need(authz, i, 'return')
    if i.status == 'closed': return i
    check_version(i, version)
    if i.status != 'issued': raise DomainError('Only an issued asset can be returned', code='INVALID_TRANSITION', status=409)
    on = d.get('returned_on') or business_date()
    cond = d.get('condition_in') or ''
    if on < i.issue_date or on > business_date(): raise DomainError('Return date must be between issue and today', field_errors={'returnedOn': ['Invalid']})
    if cond not in CONDITIONS: raise DomainError('Record the condition on return', field_errors={'conditionIn': ['Required']})
    damaged = cond in ('damaged', 'unserviceable')
    note = (d.get('damage_note') or '').strip()
    if damaged and not note: raise DomainError('Describe the damage', field_errors={'damageNote': ['Required']})
    outcome = 'maintenance' if damaged or d.get('outcome') == 'maintenance' else 'available'
    i.status, i.returned_on, i.condition_in, i.damage_note, i.return_outcome = 'closed', on, cond, note, outcome
    i.received_by, i.received_at = user, timezone.now()
    if outcome == 'maintenance':
        job = MaintenanceJob(org=a.org, entity=a.entity, project=a.project, site=a.site, asset=a, created_by=user, updated_by=user,
                             effective_date=business_date(), kind='corrective', priority='critical' if cond == 'unserviceable' else 'normal',
                             blocks_issue=True, task=f'Return inspection {i.document_no}: {note or "quarantined for check"}'[:500],
                             due_date=business_date() + timedelta(days=7))
        job.document_no = next_document_no(a.entity, job.DOC_TYPE)
        job.save()
        stamp(job, user, 'create', data={'assetId': str(a.pk), 'from': i.document_no})
        i.maintenance_job = job
    late = bool(i.due_return and on > i.due_return)
    stamp(i, user, 'return', note, {'assetId': str(a.pk), 'condition': cond, 'late': late, 'outcome': outcome})
    refresh(a)
    return i


def issue_exceptions(i, today=None):
    today = today or business_date()
    out = []
    if i.status == 'issued' and i.due_return and i.due_return < today: out.append('overdue')
    if i.status == 'closed':
        if i.due_return and i.returned_on and i.returned_on > i.due_return: out.append('late_return')
        if i.condition_in in ('damaged', 'unserviceable'): out.append('damaged')
    return out


# ---- AS-04 disposal ----------------------------------------------------------------------------------------------------
def _disposal_fields(x, d):
    for k in ['disposal_type', 'value', 'buyer_name', 'buyer_gstin', 'gst_rate', 'reference', 'reason', 'effective_date']:
        if k in d: setattr(x, k, d[k] if d[k] is not None or k not in ('buyer_name', 'buyer_gstin', 'reference', 'reason') else '')
    x.reason = (x.reason or '').strip()
    x.buyer_gstin = (x.buyer_gstin or '').strip().upper()
    x.value = r2(x.value)
    if x.disposal_type not in DISPOSAL_TYPES: raise DomainError('Choose sale, scrap or write-off', field_errors={'disposalType': ['Invalid']})
    if not x.reason: raise DomainError('Record the disposal reason / committee decision', field_errors={'reason': ['Required']})
    if x.value < 0: raise DomainError('Value cannot be negative', field_errors={'value': ['Invalid']})
    if x.disposal_type == 'sale' and (x.value <= 0 or not x.buyer_name.strip()):
        raise DomainError('A sale needs the buyer and sale value', field_errors={'buyerName': ['Required']})
    if x.disposal_type == 'write_off' and x.value: raise DomainError('Write-off has no proceeds', field_errors={'value': ['Must be 0']})
    if x.buyer_gstin and not re.fullmatch(r'\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]', x.buyer_gstin):
        raise DomainError('Invalid GSTIN', field_errors={'buyerGstin': ['Invalid']})
    if not x.effective_date: raise DomainError('Effective date is required', field_errors={'effectiveDate': ['Required']})
    if x.effective_date > business_date(): raise DomainError('Effective date cannot be in the future', field_errors={'effectiveDate': ['Future']})
    a = x.asset
    if x.effective_date < a.acquisition_date: raise DomainError('Effective date is before acquisition', field_errors={'effectiveDate': ['Invalid']})


def _disposable(x):
    a = x.asset
    if a.status not in ('active', 'approved'): raise DomainError(f'{a.tag} is not an active asset', code='ASSET_NOT_ACTIVE', status=409)
    c = open_custody(a)
    if c: raise DomainError(f'{a.tag} is in custody under {c.document_no}; close the custody (return) first', code='CUSTODY_OPEN', status=409)
    if a.dep_posted_to and a.dep_posted_to > x.effective_date:
        raise DomainError(f'Depreciation is posted up to {a.dep_posted_to}; reverse that run or use a later effective date', code='DEPRECIATION_AFTER_DISPOSAL', status=409)
    dup = AssetDisposal.objects.filter(asset=a).exclude(status__in=['cancelled', 'rejected']).exclude(pk=x.pk).first()
    if dup: raise DomainError(f'{a.tag} already has disposal {dup.document_no}', code='DUPLICATE_DISPOSAL', status=409)


def _freeze(x):
    a = x.asset
    x.cost_at, x.accumulated_at = a.cost, a.accumulated
    x.book_value_at = r2(a.cost - a.accumulated)
    x.gain_loss = r2(x.value - x.book_value_at)


@transaction.atomic
def disposal_create(user, authz, asset, d):
    a = Asset.objects.select_for_update().get(pk=asset.pk)
    x = AssetDisposal(org=a.org, entity=a.entity, project=a.project, site=a.site, asset=a, created_by=user, updated_by=user)
    need(authz, x, 'create_draft')
    _disposal_fields(x, d)
    _disposable(x)
    _freeze(x)
    x.document_no = next_document_no(a.entity, x.DOC_TYPE)
    try:
        with transaction.atomic(): x.save()
    except IntegrityError as e:
        if 'one_disposal_per_asset' not in str(e): raise
        raise DomainError(f'{a.tag} already has a disposal in progress', code='DUPLICATE_DISPOSAL', status=409)
    return stamp(x, user, 'create', data={'assetId': str(a.pk)})


@transaction.atomic
def disposal_update(user, authz, x, version, d):
    Asset.objects.select_for_update().get(pk=x.asset_id)
    x = AssetDisposal.objects.select_for_update().get(pk=x.pk)
    editable(user, authz, x, version)
    _disposal_fields(x, d)
    _freeze(x)
    return stamp(x, user, 'update')


@transaction.atomic
def disposal_transition(user, authz, x, version, action, note):
    a = Asset.objects.select_for_update().get(pk=x.asset_id)
    x = AssetDisposal.objects.select_for_update().get(pk=x.pk)
    check_version(x, version)

    def pre(o):
        _disposal_fields(o, {})
        _disposable(o)
        _freeze(o)

    def approved(o):
        a.status, a.disposed_on = 'disposed', o.effective_date
        a.save(update_fields=['status', 'disposed_on'])
        refresh(a)
        audit('asset.dispose', a, actor=user, reason=o.reason, data={'disposal': o.document_no})
        # Finance event for Phase E posting: retire cost + accumulated, book proceeds, recognise gain / loss.
        emit('asset.disposal_posted', f'asset_disposal:{o.pk}:posted',
             {'id': str(o.pk), 'assetId': str(a.pk), 'entityId': str(a.entity_id), 'type': o.disposal_type, 'effectiveDate': str(o.effective_date),
              'cost': s(o.cost_at), 'accumulated': s(o.accumulated_at), 'bookValue': s(o.book_value_at), 'proceeds': s(o.value),
              'gstRate': s(o.gst_rate), 'gainLoss': s(o.gain_loss)})
    return flow(user, authz, x, action, note, on_submit=pre, on_approve=with_precheck(approved, pre))


# ---- AS-05 depreciation ------------------------------------------------------------------------------------------------
def charge_for(a, start, end):
    """Day-based charge for one asset within [start, end]. Returns dict or None when nothing is eligible."""
    if a.status != 'active' or not a.put_to_use_on: return None
    begin = max(start, a.put_to_use_on, (a.dep_posted_to + timedelta(days=1)) if a.dep_posted_to else start)
    if begin > end: return None
    days = (end - begin).days + 1
    book = r2(a.cost - a.accumulated)
    room = book - r2(a.residual_value)
    if room <= 0: return None
    if a.method == 'slm':
        annual = (Decimal(a.cost) - Decimal(a.residual_value)) * 12 / Decimal(a.life_months)
        basis = f'SLM {a.life_months} months, residual {s(a.residual_value)}'
    else:
        annual = book * Decimal(a.wdv_rate) / 100
        basis = f'WDV {s(a.wdv_rate)}% p.a., residual {s(a.residual_value)}'
    charge = min(r2(annual * days / 365), room)
    if charge <= 0: return None
    return {'begin': begin, 'days': days, 'opening': book, 'charge': charge, 'closing': book - charge, 'basis': basis}


def eligible_assets(entity_id):
    return Asset.objects.filter(entity_id=entity_id, status='active').select_related('project').order_by('tag')


def _compute(run):
    run.lines.all().delete()
    total = Z
    for a in eligible_assets(run.entity_id):
        c = charge_for(a, run.period_start, run.period_end)
        if not c: continue
        DepreciationLine.objects.create(run=run, asset=a, period_start=c['begin'], period_end=run.period_end, days=c['days'], method=a.method,
                                        basis=c['basis'], opening_book=c['opening'], charge=c['charge'], closing_book=c['closing'],
                                        prev_posted_to=a.dep_posted_to)
        total += c['charge']
    run.total = r2(total)


def _period(run, d):
    for k in ('period_start', 'period_end', 'note'):
        if k in d: setattr(run, k, d[k] if d[k] is not None or k != 'note' else '')
    if not run.period_start or not run.period_end: raise DomainError('Choose the period', field_errors={'periodStart': ['Required']})
    if run.period_end < run.period_start: raise DomainError('Period end is before start', field_errors={'periodEnd': ['Invalid']})
    if (run.period_end - run.period_start).days > 366: raise DomainError('A run covers at most one year', field_errors={'periodEnd': ['Too long']})
    today = business_date()
    month_end = (today.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    if run.period_end > month_end: raise DomainError('Cannot depreciate beyond the current month', field_errors={'periodEnd': ['Future']})


@transaction.atomic
def run_create(user, authz, entity, d):
    run = DepreciationRun(org=entity.org, entity=entity, created_by=user, updated_by=user, effective_date=business_date())
    need(authz, run, 'create_draft')
    _period(run, d)
    run.document_no = next_document_no(entity, run.DOC_TYPE)
    run.save()
    _compute(run)
    return stamp(run, user, 'create', data={'total': s(run.total)})


@transaction.atomic
def run_update(user, authz, run, version, d):
    run = DepreciationRun.objects.select_for_update().get(pk=run.pk)
    editable(user, authz, run, version)
    _period(run, d)
    _compute(run)
    return stamp(run, user, 'recompute', data={'total': s(run.total)})


@transaction.atomic
def run_transition(user, authz, run, version, action, note):
    run = DepreciationRun.objects.select_for_update().get(pk=run.pk)
    check_version(run, version)

    def pre_submit(o):
        _compute(o)
        if not o.lines.exists(): raise DomainError('No asset is eligible for depreciation in this period', code='NOTHING_TO_POST', status=409)

    def check(o):
        for l in o.lines.select_related('asset'):
            a = Asset.objects.select_for_update().get(pk=l.asset_id)
            if a.dep_posted_to and a.dep_posted_to >= l.period_start:
                raise DomainError(f'{a.tag} is already depreciated up to {a.dep_posted_to}; this period was posted by another run',
                                  code='DUPLICATE_POSTING', status=409)
            if a.dep_posted_to != l.prev_posted_to or a.status != 'active':
                raise DomainError(f'{a.tag} changed after the preview; return the run to recompute', code='STALE_PREVIEW', status=409)

    def post(o):
        for l in o.lines.select_related('asset'):
            a = Asset.objects.select_for_update().get(pk=l.asset_id)
            a.accumulated = r2(a.accumulated + l.charge)
            a.dep_posted_to = l.period_end
            a.save(update_fields=['accumulated', 'dep_posted_to'])
            l.posted = True
            try:
                with transaction.atomic(): l.save(update_fields=['posted'])
            except IntegrityError:
                raise DomainError(f'{a.tag} already has depreciation posted for this period', code='DUPLICATE_POSTING', status=409)
        o.status = 'posted'
        emit('asset.depreciation_posted', f'asset_depreciation:{o.pk}:posted',
             {'id': str(o.pk), 'entityId': str(o.entity_id), 'periodStart': str(o.period_start), 'periodEnd': str(o.period_end), 'total': s(o.total),
              'byCategory': {c['asset__category']: s(c['t']) for c in o.lines.values('asset__category').annotate(t=Sum('charge'))}})
    return flow(user, authz, run, action, note, on_submit=pre_submit, on_approve=with_precheck(post, check))


@transaction.atomic
def run_reverse(user, authz, run, version, reason):
    run = DepreciationRun.objects.select_for_update().get(pk=run.pk)
    need(authz, run, 'reverse')
    check_version(run, version)
    if run.status != 'posted': raise DomainError('Only a posted run can be reversed', code='INVALID_TRANSITION', status=409)
    if not (reason or '').strip(): raise DomainError('Record the reversal reason', field_errors={'reason': ['Required']})
    for l in run.lines.filter(posted=True).select_related('asset'):
        a = Asset.objects.select_for_update().get(pk=l.asset_id)
        if a.dep_posted_to != l.period_end: raise DomainError(f'{a.tag} has a later posting; reverse the later run first', code='LATER_POSTING', status=409)
        if a.status == 'disposed': raise DomainError(f'{a.tag} is disposed; its depreciation basis is frozen', code='ASSET_DISPOSED', status=409)
        a.accumulated = r2(a.accumulated - l.charge)
        a.dep_posted_to = l.prev_posted_to
        a.save(update_fields=['accumulated', 'dep_posted_to'])
        l.posted, l.reversed = False, True
        l.save(update_fields=['posted', 'reversed'])
    run.status, run.reversed_at, run.reversed_by, run.reversal_reason = 'reversed', timezone.now(), user, reason.strip()
    emit('asset.depreciation_reversed', f'asset_depreciation:{run.pk}:reversed', {'id': str(run.pk), 'total': s(run.total), 'reason': reason.strip()})
    return stamp(run, user, 'reverse', reason)


def schedule(a, years=None):
    """Projected depreciation by financial year (Apr–Mar) from the current book value; history comes from posted lines."""
    if not a.put_to_use_on: return []
    out, book = [], r2(a.cost - a.accumulated)
    start = (a.dep_posted_to + timedelta(days=1)) if a.dep_posted_to else a.put_to_use_on
    fy = start.year if start.month >= 4 else start.year - 1
    from datetime import date
    for _ in range(years or max(1, a.life_months // 12 + 1)):
        fs, fe = max(start, date(fy, 4, 1)), date(fy + 1, 3, 31)
        room = book - a.residual_value
        if room <= 0: break
        days = (fe - fs).days + 1
        annual = (a.cost - a.residual_value) * 12 / Decimal(a.life_months) if a.method == 'slm' else book * Decimal(a.wdv_rate) / 100
        charge = min(r2(annual * days / 365), room)
        out.append({'fy': f'{fy}-{str(fy + 1)[2:]}', 'opening': s(book), 'charge': s(charge), 'closing': s(book - charge)})
        book -= charge
        fy += 1
    return out


# ---- AS-06 maintenance -------------------------------------------------------------------------------------------------
def _job_fields(j, d):
    for k in ['kind', 'task', 'priority', 'blocks_issue', 'stage', 'due_date', 'scheduled_on', 'vendor', 'started_on', 'completed_on', 'findings',
              'parts_cost', 'labour_cost', 'vendor_invoice', 'calibration_cert_no', 'calibration_valid_to']:
        if k in d: setattr(j, k, d[k] if d[k] is not None or k not in ('task', 'findings', 'vendor_invoice', 'calibration_cert_no') else '')
    j.task = (j.task or '').strip()
    if j.kind not in JOB_KINDS: raise DomainError('Choose preventive, corrective, breakdown or calibration', field_errors={'kind': ['Invalid']})
    if not j.task: raise DomainError('Describe the service task / fault', field_errors={'task': ['Required']})
    if j.priority not in PRIORITIES: raise DomainError('Invalid priority', field_errors={'priority': ['Invalid']})
    if j.stage not in JOB_STAGES: raise DomainError('Invalid stage', field_errors={'stage': ['Invalid']})
    if j.priority == 'critical' or j.kind == 'breakdown': j.blocks_issue = True
    j.parts_cost, j.labour_cost = r2(j.parts_cost), r2(j.labour_cost)
    if j.parts_cost < 0 or j.labour_cost < 0: raise DomainError('Costs cannot be negative', field_errors={'partsCost': ['Invalid']})
    j.total_cost = j.parts_cost + j.labour_cost
    today = business_date()
    for f in ('started_on', 'completed_on'):
        if getattr(j, f) and getattr(j, f) > today: raise DomainError('Work dates cannot be in the future', field_errors={f: ['Future']})
    if j.started_on and j.completed_on and j.completed_on < j.started_on: raise DomainError('Completed before it started', field_errors={'completedOn': ['Invalid']})
    if j.vendor_id: check_vendor(j.vendor, j.entity_id)


def _job_complete(j):
    _job_fields(j, {})
    if not j.completed_on: raise DomainError('Record the completion date', field_errors={'completedOn': ['Required']})
    if not j.findings.strip(): raise DomainError('Record the work done / completion check', field_errors={'findings': ['Required']})
    if j.kind == 'calibration':
        if not j.calibration_cert_no or not j.calibration_valid_to or j.calibration_valid_to <= j.completed_on:
            raise DomainError('Record the calibration certificate number and validity', code='CALIBRATION_CERT_REQUIRED', status=409,
                              field_errors={'calibrationCertNo': ['Required']})
    j.stage = 'completed'


@transaction.atomic
def job_create(user, authz, asset, d):
    a = Asset.objects.select_for_update().get(pk=asset.pk)
    if a.status not in ('active', 'approved'): raise DomainError('Maintenance can only be logged on a verified, non-disposed asset', code='ASSET_NOT_ACTIVE', status=409)
    j = MaintenanceJob(org=a.org, entity=a.entity, project=a.project, site=a.site, asset=a, created_by=user, updated_by=user, effective_date=business_date())
    need(authz, j, 'create_draft')
    _job_fields(j, d)
    j.document_no = next_document_no(a.entity, j.DOC_TYPE)
    j.save()
    stamp(j, user, 'create', data={'assetId': str(a.pk)})
    refresh(a)
    return j


@transaction.atomic
def job_update(user, authz, j, version, d):
    a = Asset.objects.select_for_update().get(pk=j.asset_id)
    j = MaintenanceJob.objects.select_for_update().get(pk=j.pk)
    editable(user, authz, j, version, maker_only=False)  # maintenance coordinators share the job
    _job_fields(j, d)
    stamp(j, user, 'update')
    refresh(a)
    return j


@transaction.atomic
def job_transition(user, authz, j, version, action, note):
    a = Asset.objects.select_for_update().get(pk=j.asset_id)
    j = MaintenanceJob.objects.select_for_update().get(pk=j.pk)
    check_version(j, version)

    def verified(o):
        o.status = 'closed'
        if o.kind == 'calibration':
            a.calibration_cert_no, a.calibration_valid_to = o.calibration_cert_no, o.calibration_valid_to
        if o.kind in ('preventive', 'calibration') and a.service_interval_days:
            a.next_service_due = o.completed_on + timedelta(days=a.service_interval_days)
        a.save(update_fields=['calibration_cert_no', 'calibration_valid_to', 'next_service_due'])
        emit('asset.maintenance_cost', f'asset_maintenance:{o.pk}:closed',
             {'id': str(o.pk), 'assetId': str(a.pk), 'entityId': str(a.entity_id), 'projectId': str(o.project_id) if o.project_id else None,
              'vendorId': str(o.vendor_id) if o.vendor_id else None, 'total': s(o.total_cost)})
    if action == 'submit' and j.created_by_id != user.pk: need(authz, j, 'submit')
    out = flow(user, authz, j, action, note, on_submit=_job_complete, on_approve=verified, maker_only=False)
    refresh(a)
    return out


def due_list(entity_ids=None, qs=None, today=None):
    today = today or business_date()
    qs = qs if qs is not None else Asset.objects.all()
    qs = qs.filter(status='active').filter(Q(next_service_due__lte=today + timedelta(days=15)) |
                                           Q(calibration_required=True, calibration_valid_to__lte=today + timedelta(days=30)) |
                                           Q(calibration_required=True, calibration_valid_to__isnull=True) |
                                           Q(insurance_valid_to__lte=today + timedelta(days=30)))
    return qs


def register_summary(qs):
    rows = list(qs.filter(status__in=['approved', 'active']))
    by = {}
    for a in rows:
        c = by.setdefault(a.category, {'category': a.category, 'count': 0, 'cost': Z, 'accumulated': Z, 'book': Z})
        c['count'] += 1; c['cost'] += a.cost; c['accumulated'] += a.accumulated; c['book'] += a.cost - a.accumulated
    avail = {}
    for a in rows: avail[a.availability] = avail.get(a.availability, 0) + 1
    return {'count': len(rows), 'cost': s(sum((a.cost for a in rows), Z)), 'accumulated': s(sum((a.accumulated for a in rows), Z)),
            'book': s(sum((a.cost - a.accumulated for a in rows), Z)), 'availability': avail,
            'byCategory': [{**c, 'cost': s(c['cost']), 'accumulated': s(c['accumulated']), 'book': s(c['book'])} for c in sorted(by.values(), key=lambda x: x['category'])]}


# ---- ⭐ bulk import of an existing register ------------------------------------------------------------------------------
IMPORT_COLUMNS = ['tag', 'name', 'category', 'make', 'model', 'serial', 'project_code', 'site_code', 'location', 'custodian_username', 'supplier',
                  'invoice_no', 'po_ref', 'acquisition_date', 'cost', 'method', 'life_months', 'residual_value', 'wdv_rate', 'opening_accumulated',
                  'opening_as_of', 'put_to_use_on', 'critical', 'calibration_required', 'calibration_cert_no', 'calibration_valid_to',
                  'insurance_policy', 'insurance_valid_to', 'service_interval_days', 'notes']
IMPORT_SAMPLE = ['TS-01', 'Leica TS07 total station', 'survey_instrument', 'Leica', 'TS07', 'SN12345', 'SKY', 'S1', 'Site store rack B', 'asset.sky', '',
                 'INV-778', 'PO-221', '2024-04-15', '450000', 'slm', '', '', '', '62000', '2026-03-31', '2024-04-20', 'no', 'yes', 'NABL/CAL/2291',
                 '2027-03-31', '', '', '180', 'Migrated from old register']
MAX_IMPORT = 2000


class _Rollback(Exception): pass


def _date(v, col):
    from datetime import date
    v = (v or '').strip()
    if not v: return None
    for fmt in ('%Y-%m-%d', '%d-%m-%Y', '%d/%m/%Y', '%d.%m.%Y'):
        try:
            from datetime import datetime
            return datetime.strptime(v, fmt).date()
        except ValueError: continue
    raise DomainError(f'{col}: use YYYY-MM-DD or DD-MM-YYYY', field_errors={col: ['Invalid date']})


def _dec(v, col):
    v = (v or '').replace(',', '').replace('₹', '').strip()
    if not v: return None
    try: return Decimal(v)
    except Exception: raise DomainError(f'{col}: not a number', field_errors={col: ['Invalid']})


def _bool(v): return (v or '').strip().lower() in ('y', 'yes', 'true', '1')


def _import_row(org, entity, row, users, projects, vendors):
    from core.models import Site
    g = lambda k: (row.get(k) or '').strip()
    d = {'tag': g('tag'), 'name': g('name'), 'category': g('category').lower().replace(' ', '_') or 'other', 'make': g('make'), 'model_no': g('model'),
         'serial_no': g('serial'), 'location': g('location'), 'invoice_no': g('invoice_no'), 'po_ref': g('po_ref'), 'notes': g('notes'),
         'acquisition_date': _date(g('acquisition_date'), 'acquisition_date'), 'cost': _dec(g('cost'), 'cost'), 'method': (g('method') or 'slm').lower(),
         'life_months': int(_dec(g('life_months'), 'life_months')) if g('life_months') else None, 'residual_value': _dec(g('residual_value'), 'residual_value'),
         'wdv_rate': _dec(g('wdv_rate'), 'wdv_rate'), 'opening_accumulated': _dec(g('opening_accumulated'), 'opening_accumulated') or Z,
         'opening_as_of': _date(g('opening_as_of'), 'opening_as_of'), 'critical': _bool(g('critical')), 'calibration_cert_no': g('calibration_cert_no'),
         'calibration_valid_to': _date(g('calibration_valid_to'), 'calibration_valid_to'), 'insurance_policy': g('insurance_policy'),
         'insurance_valid_to': _date(g('insurance_valid_to'), 'insurance_valid_to'),
         'service_interval_days': int(_dec(g('service_interval_days'), 'service_interval_days')) if g('service_interval_days') else None}
    if g('calibration_required'): d['calibration_required'] = _bool(g('calibration_required'))
    if d['category'] not in CATEGORY_POLICY: raise DomainError(f"Unknown category '{d['category']}'", field_errors={'category': ['Invalid']})
    if g('project_code'):
        p = projects.get(g('project_code').upper())
        if not p: raise DomainError(f"Unknown project code {g('project_code')} for this company", field_errors={'project_code': ['Invalid']})
        d['project'] = p
        if g('site_code'):
            st = Site.objects.filter(project=p, code__iexact=g('site_code')).first()
            if not st: raise DomainError(f"Unknown site {g('site_code')} in {p.code}", field_errors={'site_code': ['Invalid']})
            d['site'] = st
    elif g('site_code'): raise DomainError('site_code needs a project_code', field_errors={'site_code': ['Invalid']})
    if g('custodian_username'):
        u = users.get(g('custodian_username').lower())
        if not u: raise DomainError(f"Unknown user {g('custodian_username')}", field_errors={'custodian_username': ['Invalid']})
        d['custodian'] = u
    if g('supplier'):
        v = vendors.get(g('supplier').lower())
        if not v: raise DomainError(f"Unknown supplier {g('supplier')} (use the exact vendor name)", field_errors={'supplier': ['Invalid']})
        d['vendor'] = v
    put = _date(g('put_to_use_on'), 'put_to_use_on')
    if put and d['acquisition_date'] and (put < d['acquisition_date'] or put > business_date()):
        raise DomainError('put_to_use_on must be between acquisition and today', field_errors={'put_to_use_on': ['Invalid']})
    if put and d['opening_accumulated'] and d['opening_as_of'] and put > d['opening_as_of']:
        raise DomainError('put_to_use_on is after opening_as_of', field_errors={'put_to_use_on': ['Invalid']})
    return d, put


def import_assets(user, authz, entity, rows, commit=False):
    """All-or-nothing import of an existing register as drafts. Dry run validates every row with the same rules as the form."""
    from core.models import Project
    from vendors.models import Vendor
    if not rows: raise DomainError('The file has no data rows', code='EMPTY_IMPORT')
    if len(rows) > MAX_IMPORT: raise DomainError(f'At most {MAX_IMPORT} rows per file', code='IMPORT_TOO_LARGE')
    probe = Asset(org=entity.org, entity=entity, created_by=user, updated_by=user)
    need(authz, probe, 'create_draft')
    users = {u.username.lower(): u for u in User.objects.filter(org=entity.org, is_active=True)}
    projects = {p.code.upper(): p for p in Project.objects.filter(entity=entity)}
    vendors = {v.legal_name.lower(): v for v in Vendor.objects.filter(entity=entity, status='active')}
    out, errors, created = [], 0, []
    try:
        with transaction.atomic():
            for n, row in enumerate(rows, start=2):  # row 1 is the header
                try:
                    with transaction.atomic():
                        d, put = _import_row(entity.org, entity, row, users, projects, vendors)
                        a = asset_create(user, authz, entity, d)
                        if put: Asset.objects.filter(pk=a.pk).update(put_to_use_on=put)
                        out.append({'row': n, 'tag': a.tag, 'ok': True, 'lifeMonths': a.life_months, 'residualValue': s(a.residual_value),
                                    'bookValue': s(a.cost - a.opening_accumulated)})
                        created.append(a.pk)
                except DomainError as e:
                    errors += 1
                    fe = getattr(e, 'field_errors', None) or {}
                    out.append({'row': n, 'tag': (row.get('tag') or '').strip(), 'ok': False, 'error': str(getattr(e, 'detail', None) or e),
                                'fields': list(fe.keys())})
            if errors or not commit: raise _Rollback()
    except _Rollback:
        created = []
    return {'rows': len(rows), 'valid': len(rows) - errors, 'errors': errors, 'committed': bool(commit and not errors), 'results': out,
            'ids': [str(x) for x in created]}


# ---- bulk actions on the register ---------------------------------------------------------------------------------------
@transaction.atomic
def _one(user, authz, a, action, note):
    a = Asset.objects.get(pk=a.pk)
    if action == 'commission':
        return asset_commission(user, authz, a, a.version, a.put_to_use_on or a.acquisition_date, note or 'Bulk commissioning of migrated asset')
    return asset_transition(user, authz, a, a.version, action, note)


def bulk(user, authz, assets, action, note=''):
    if action not in ('submit', 'approve', 'commission'): raise DomainError('Unknown bulk action', field_errors={'action': ['Invalid']})
    if len(assets) > 500: raise DomainError('At most 500 assets per bulk action', code='BULK_TOO_LARGE')
    out = []
    for a in assets:
        try:
            r = _one(user, authz, a, action, note)
            out.append({'id': str(a.pk), 'tag': a.tag, 'ok': True, 'status': r.status})
        except (DomainError, Forbidden) as e:
            out.append({'id': str(a.pk), 'tag': a.tag, 'ok': False, 'error': str(getattr(e, 'detail', None) or e)})
    return {'done': sum(1 for x in out if x['ok']), 'failed': sum(1 for x in out if not x['ok']), 'results': out}


# ---- ⭐ physical verification -------------------------------------------------------------------------------------------
def _expected(a):
    c = open_custody(a)
    loc = f"{a.project.code if a.project_id else 'Head office'}{' · ' + a.site.code if a.site_id else ''}{' — ' + a.location if a.location else ''}"
    return loc, (c.recipient_name if c and c.status == 'issued' else '')


@transaction.atomic
def verification_create(user, authz, entity, d):
    v = AssetVerification(org=entity.org, entity=entity, project=d.get('project'), site=d.get('site'), created_by=user, updated_by=user,
                          effective_date=business_date(), as_of=d.get('as_of') or business_date(), note=(d.get('note') or '').strip(),
                          team=(d.get('team') or '').strip())
    need(authz, v, 'create_draft')
    check_place(v)
    if v.as_of > business_date(): raise DomainError('Verification date cannot be in the future', field_errors={'asOf': ['Future']})
    qs = Asset.objects.filter(entity=entity, status__in=['approved', 'active']).select_related('project', 'site')
    if v.project_id: qs = qs.filter(project_id=v.project_id)
    if v.site_id: qs = qs.filter(site_id=v.site_id)
    assets = list(qs.order_by('tag'))
    if not assets: raise DomainError('No verified asset at this location to count', code='NOTHING_TO_VERIFY', status=409)
    v.document_no = next_document_no(entity, v.DOC_TYPE)
    v.save()
    for a in assets:
        loc, holder = _expected(a)
        VerificationLine.objects.create(verification=v, asset=a, expected_location=loc[:300], expected_holder=holder[:160])
    return stamp(v, user, 'create', data={'assets': len(assets)})


def _line_update(l, user, d, method):
    res = d.get('result', 'found')
    if res not in ('found', 'missing', 'pending'): raise DomainError('Result is found, missing or pending', field_errors={'result': ['Invalid']})
    cond = d.get('condition') or ''
    if cond and cond not in CONDITIONS: raise DomainError('Invalid condition', field_errors={'condition': ['Invalid']})
    if res == 'missing' and not (d.get('note') or '').strip(): raise DomainError(f'{l.asset.tag}: record where it was last seen / why missing', field_errors={'note': ['Required']})
    l.result, l.condition = res, (cond if res == 'found' else '')
    l.found_location = (d.get('found_location') or '').strip()[:300] if res == 'found' else ''
    l.note = (d.get('note') or '').strip()[:500]
    l.method = method if res != 'pending' else ''
    l.checked_at, l.checked_by = (timezone.now(), user) if res != 'pending' else (None, None)
    l.save()


def _open_draft(user, authz, v, version=None):
    need(authz, v, 'edit_draft')
    if version is not None: check_version(v, version)
    if v.status not in EDITABLE: raise DomainError('This verification is no longer open for counting', code='INVALID_TRANSITION', status=409)


@transaction.atomic
def verification_lines(user, authz, v, version, items):
    v = AssetVerification.objects.select_for_update().get(pk=v.pk)
    _open_draft(user, authz, v, version)
    lines = {str(l.pk): l for l in v.lines.select_related('asset')}
    for it in items:
        l = lines.get(str(it.get('id')))
        if not l: raise DomainError('Unknown verification line', field_errors={'lines': ['Invalid']})
        _line_update(l, user, it, 'manual')
    return stamp(v, user, 'count', data={'lines': len(items)})


def parse_code(code):
    """Accepts a tag, an asset id or a scanned label URL (…/assets/register/<id>)."""
    import re as _re
    code = (code or '').strip()
    m = _re.search(r'/assets/register/([0-9a-fA-F-]{36})', code) or _re.fullmatch(r'([0-9a-fA-F-]{36})', code)
    return ('id', m.group(1)) if m else ('tag', code.upper())


@transaction.atomic
def verification_scan(user, authz, v, d):
    """QR / tag scan: marks the listed line found; an asset of the company found here but listed elsewhere is added as 'not on list'."""
    v = AssetVerification.objects.select_for_update().get(pk=v.pk)
    _open_draft(user, authz, v)
    kind, val = parse_code(d.get('code'))
    if not val: raise DomainError('Scan a QR label or type the tag', field_errors={'code': ['Required']})
    q = Asset.objects.filter(entity_id=v.entity_id).exclude(status__in=['cancelled', 'rejected'])
    a = q.filter(pk=val).first() if kind == 'id' else q.filter(tag=val).first()
    if not a: raise DomainError(f'No asset {val} in this company', code='UNKNOWN_ASSET', status=404)
    l = v.lines.filter(asset=a).first()
    added = False
    if not l:
        if a.status not in ('approved', 'active'): raise DomainError(f'{a.tag} is {a.status} — not a countable asset', code='ASSET_NOT_ACTIVE', status=409)
        loc, holder = _expected(a)
        l = VerificationLine.objects.create(verification=v, asset=a, expected_location=loc[:300], expected_holder=holder[:160], listed=False)
        added = True
    _line_update(l, user, {'result': 'found', 'condition': d.get('condition') or 'good', 'found_location': d.get('found_location') or '',
                           'note': d.get('note') or ('Not on this list — expected at ' + l.expected_location if added else '')}, 'scan')
    stamp(v, user, 'scan', data={'assetId': str(a.pk), 'added': added})
    return v, l, added


def line_outcome(l):
    if l.result == 'missing': return 'missing'
    if l.result != 'found': return 'pending'
    if l.condition in ('damaged', 'unserviceable'): return 'damaged'
    if not l.listed or l.found_location: return 'relocated'
    return 'found'


def verification_summary(v):
    out = {'listed': 0, 'pending': 0, 'found': 0, 'missing': 0, 'damaged': 0, 'relocated': 0, 'extra': 0, 'bookValueMissing': Z}
    for l in v.lines.select_related('asset'):
        if l.listed: out['listed'] += 1
        else: out['extra'] += 1
        o = line_outcome(l)
        out[o] += 1
        if o == 'missing': out['bookValueMissing'] += l.asset.cost - l.asset.accumulated
    out['bookValueMissing'] = s(out['bookValueMissing'])
    return out


@transaction.atomic
def verification_transition(user, authz, v, version, action, note):
    v = AssetVerification.objects.select_for_update().get(pk=v.pk)
    check_version(v, version)

    def ready(o):
        n = o.lines.filter(result='pending').count()
        if n: raise DomainError(f'{n} asset(s) still not counted — mark each found or missing', code='PENDING_LINES', status=409)

    def approved(o):
        o.status = 'closed'
        for l in o.lines.select_related('asset'):
            Asset.objects.filter(pk=l.asset_id).update(last_verified_on=o.as_of, last_verification=line_outcome(l))
        sm = verification_summary(o)
        emit('asset.verification_closed', f'asset_verification:{o.pk}:closed', {'id': str(o.pk), 'entityId': str(o.entity_id), **sm})
    return flow(user, authz, v, action, note, on_submit=ready, on_approve=with_precheck(approved, ready), maker_only=False)
