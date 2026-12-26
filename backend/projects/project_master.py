"""PL-01 Project Master: draft → mandatory-setup review → active → open-item review → closed (+ approved corrections).

Rules (SRS PL-01):
  * project code is unique inside its legal entity (case / punctuation-insensitive) — duplicates are rejected;
  * activation requires every *blocking* readiness check (client, dates, site, store, project manager, calendar);
  * closure requires an open-item review with zero blocking items (unfinished documents, procurement pipeline,
    stock on hand); warnings (live securities, missing agreement link) must be acknowledged with a reason;
  * after closure every project-bound transaction save is frozen unless an approved, dated correction window is open.
"""
import re
from datetime import date, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.apps import apps
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from core.models import Envelope, LegalEntity, Project, Site
from core.services import DomainError, audit, business_date, check_version, emit, next_document_no
from iam.authz import Decision
from iam.models import Role, RoleAssignment, User
from masters.models import Bin, Warehouse
from workflow import engine

from .models import (CLIENT_AUTHORITIES, CONTRACT_MODES, WORK_TYPES, ClientAgreement, ProjectCalendar, ProjectCorrection,
                     ProjectLifecycleEvent, ProjectProfile, WbsNode)

RESOURCE = 'project_master'
EDITABLE = ('draft', 'returned', 'rejected')
UNFINISHED = ('draft', 'returned', 'in_review', 'submitted')
PROFILE_FIELDS = ['client_authority', 'client_division', 'contract_mode', 'work_type', 'contract_value', 'state', 'district',
                  'location', 'chainage_from', 'chainage_to', 'map_link', 'engineer', 'description']
PROJECT_FIELDS = ['code', 'name', 'client_name', 'timezone', 'start_date', 'end_date']
CORRECTION_MAX_DAYS = 30


def code_key(v):
    return re.sub(r'[^A-Z0-9]', '', (v or '').upper())


COMMERCIAL_ROLES = {'SUPER_ADMIN', 'ORG_ADMIN', 'PMO_PLANNER', 'MANAGEMENT_VIEWER', 'FINANCE_CHECKER', 'AUDITOR'}


def sees_commercials(authz):
    """Client rule: contract mode and contract value only for management, admins, PMO and finance / audit — not other team members."""
    return bool(authz.user.is_superuser or (authz.roles() & COMMERCIAL_ROLES))


def require(authz, project, action):
    d = authz.check(RESOURCE, action, entity_id=project.entity_id, project_id=project.pk)
    if not d.allowed and action == 'manage_team':  # whoever may create projects may also build their teams
        d = authz.check(RESOURCE, 'create_draft', entity_id=project.entity_id, project_id=project.pk)
    if not d.allowed:
        from rest_framework.exceptions import PermissionDenied
        raise PermissionDenied(f'Not permitted to {action.replace("_", " ")} this project')
    return d


def log(project, user, kind, reason='', snapshot=None):
    ProjectLifecycleEvent.objects.create(project=project, kind=kind, reason=reason, snapshot=snapshot or {}, actor=user)
    audit(f'project.{kind}', project, actor=user, reason=reason, data=snapshot or {}, object_type='core.project', object_id=str(project.pk))
    emit(f'project.{kind}', f'project:{project.pk}:{kind}:{project.version}:{ProjectLifecycleEvent.objects.filter(project=project).count()}',
         {'id': str(project.pk)})


def bump(project):
    project.version += 1
    project.save()


def profile_of(project):
    return ProjectProfile.objects.filter(project=project).first() or ProjectProfile(project=project)


def current_calendar(project):
    return ProjectCalendar.objects.filter(project=project).order_by('-version_no').first()


# ---- create / update ------------------------------------------------------------------------------------------------
def _apply(project, profile, data):
    for k in PROJECT_FIELDS:
        if k in data:
            setattr(project, k, data[k].strip() if isinstance(data[k], str) and k != 'timezone' else data[k])
    for k in PROFILE_FIELDS:
        if k in data:
            setattr(profile, k, data[k] if data[k] is not None or k == 'contract_value' else '')
    if 'agreement' in data:
        profile.agreement = data['agreement']
    project.code = project.code.upper()
    if not re.fullmatch(r'[A-Z0-9_-]{1,30}', project.code):
        raise DomainError('Project code may use A–Z, 0–9, hyphen and underscore (max 30)', field_errors={'code': ['Invalid code']})
    if not project.name.strip():
        raise DomainError('Enter the project name', field_errors={'name': ['Required']})
    try:
        ZoneInfo(project.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise DomainError('Choose a valid timezone', field_errors={'timezone': ['Invalid timezone']})
    if project.start_date and project.end_date and project.end_date < project.start_date:
        raise DomainError('Completion date cannot precede the start date', code='INVALID_DATES', field_errors={'end_date': ['Before start']})
    if profile.client_authority not in CLIENT_AUTHORITIES:
        raise DomainError('Choose a client authority', field_errors={'clientAuthority': ['Invalid']})
    if profile.work_type not in WORK_TYPES:
        raise DomainError('Choose a work type', field_errors={'workType': ['Invalid']})
    if profile.contract_mode not in CONTRACT_MODES:
        raise DomainError('Choose a contract mode', field_errors={'contractMode': ['Invalid']})
    if profile.contract_value is not None and profile.contract_value <= 0:
        raise DomainError('Contract value must be positive', field_errors={'contractValue': ['Must be positive']})
    a = profile.agreement
    if a and (a.project_id != project.pk or a.status != 'approved'):
        raise DomainError('Link an approved client agreement of this project', code='AGREEMENT_SCOPE', field_errors={'agreementId': ['Not an approved agreement of this project']})
    key = code_key(project.code)
    for other in Project.objects.filter(entity_id=project.entity_id).exclude(pk=project.pk).only('code'):
        if code_key(other.code) == key:
            raise DomainError(f'Project code {project.code} already exists in this legal entity as {other.code}',
                              code='DUPLICATE_PROJECT_CODE', status=409, field_errors={'code': ['Duplicate in legal entity']})


@transaction.atomic
def create(user, authz, entity_id, data, reason=''):
    entity = LegalEntity.objects.select_for_update().filter(pk=entity_id, org=user.org, is_active=True).first()
    if not entity:
        raise DomainError('Choose an active legal entity', field_errors={'entityId': ['Invalid entity']})
    if not authz.check(RESOURCE, 'create_draft', entity_id=entity.pk).allowed:
        from rest_framework.exceptions import PermissionDenied
        raise PermissionDenied('Not permitted to create projects in this legal entity')
    project = Project(org=user.org, entity=entity, status='draft', code='', name='')
    profile = ProjectProfile()
    data = dict(data)
    data.pop('agreement', None)  # agreements belong to an existing project; link after creation
    _apply(project, profile, data)
    try:
        with transaction.atomic():
            project.save()
    except IntegrityError:
        raise DomainError('Project code already exists in this legal entity', code='DUPLICATE_PROJECT_CODE', status=409)
    profile.project = project
    profile.save()
    ProjectCalendar.objects.create(project=project, version_no=1, weekly_off=[7], holidays=[], hours_per_day=Decimal('8'),
                                   effective_from=project.start_date or business_date(), note='Default six-day site week', created_by=user)
    log(project, user, 'created', reason, {'code': project.code, 'entity': entity.code})
    return project


@transaction.atomic
def update(user, authz, project, version, data, reason=''):
    project = Project.objects.select_for_update().get(pk=project.pk)
    check_version(project, version)
    require(authz, project, 'edit_draft')
    if project.status == 'closed':
        raise DomainError('A closed project cannot be edited', code='PROJECT_CLOSED', status=409)
    if project.status == 'active':
        frozen = [k for k in ('code',) if k in data and data[k] and data[k].upper() != project.code]
        if frozen:
            raise DomainError('The project code is fixed after activation', code='NOT_EDITABLE', status=409)
        if 'start_date' in data and data['start_date'] != project.start_date:
            raise DomainError('The start date is fixed after activation; record a schedule revision instead', code='NOT_EDITABLE', status=409)
    profile = profile_of(project)
    before = {k: str(getattr(project, k)) for k in PROJECT_FIELDS} | {k: str(getattr(profile, k)) for k in PROFILE_FIELDS}
    _apply(project, profile, data)
    profile.save()
    bump(project)
    after = {k: str(getattr(project, k)) for k in PROJECT_FIELDS} | {k: str(getattr(profile, k)) for k in PROFILE_FIELDS}
    log(project, user, 'updated', reason, {'changes': {k: [before[k], after[k]] for k in after if before[k] != after[k]}})
    return project


# ---- readiness / activation -----------------------------------------------------------------------------------------
def team_q(project):
    return (RoleAssignment.objects.filter(RoleAssignment.active_q(), entity_id=project.entity_id, user__is_active=True)
            .filter(Q(all_projects=True) | Q(projects=project)).distinct())


def readiness(project):
    profile = profile_of(project)
    sites = Site.objects.filter(project=project, is_active=True).count()
    stores = Warehouse.objects.filter(project=project, status='active').count()
    pm = team_q(project).filter(role_id='PROJECT_MANAGER').filter(Q(all_projects=False)).exists()
    cal = current_calendar(project)
    agreement = profile.agreement or ClientAgreement.objects.filter(project=project, status='approved').first()
    checks = [
        ('entity', 'Legal entity active', project.entity.is_active, project.entity.code, True),
        ('client', 'Client authority and client name', bool(project.client_name.strip()),
         f'{profile.client_authority.replace("_", " ")} · {project.client_name or "client name missing"}', True),
        ('dates', 'Start and completion dates', bool(project.start_date and project.end_date and project.end_date >= project.start_date),
         f'{project.start_date or "—"} → {project.end_date or "—"}', True),
        ('sites', 'At least one active site', sites > 0, f'{sites} active site(s)', True),
        ('stores', 'At least one project store', stores > 0, f'{stores} active store(s)', True),
        ('manager', 'Project manager assigned to this project', pm, 'Named PROJECT_MANAGER assignment' if pm else 'No project-scoped project manager', True),
        ('calendar', 'Working calendar defined', bool(cal), f'Version {cal.version_no}' if cal else 'No calendar', True),
        ('agreement', 'Approved client agreement linked', bool(agreement), agreement.agreement_no if agreement else 'Not linked (allowed for departmental / pre-award work)', False),
        ('contract_value', 'Contract value recorded', profile.contract_value is not None, f'₹{profile.contract_value:,.2f}' if profile.contract_value else 'Not recorded', False),
        ('wbs', 'WBS created', WbsNode.objects.filter(project=project, is_active=True).exists(), f'{WbsNode.objects.filter(project=project, is_active=True).count()} node(s)', False),
    ]
    items = [{'key': k, 'label': lbl, 'ok': bool(ok), 'detail': detail, 'blocking': blocking} for k, lbl, ok, detail, blocking in checks]
    return {'items': items, 'ready': all(i['ok'] for i in items if i['blocking']),
            'score': round(100 * sum(1 for i in items if i['ok']) / len(items))}


@transaction.atomic
def activate(user, authz, project, version, reason=''):
    project = Project.objects.select_for_update().get(pk=project.pk)
    check_version(project, version)
    require(authz, project, 'activate')
    if project.status != 'draft':
        raise DomainError('Only a draft project can be activated', code='INVALID_TRANSITION', status=409)
    review = readiness(project)
    if not review['ready']:
        missing = ', '.join(i['label'] for i in review['items'] if i['blocking'] and not i['ok'])
        raise DomainError(f'Complete mandatory setup before activation: {missing}', code='SETUP_INCOMPLETE', status=409)
    project.status = 'active'
    bump(project)
    log(project, user, 'activated', reason, {'readiness': review})
    return project


# ---- closure review / close -----------------------------------------------------------------------------------------
class _Unscoped:
    """Closure must see every open item of the project, not only what the closer may view."""

    def scope_q(self, *a, **k):
        return Q()

    def can(self, *a, **k):
        return Decision(True)

    def check(self, *a, **k):
        return Decision(True)


def _envelope_models():
    skip = {ProjectCorrection}
    return [m for m in apps.get_models() if issubclass(m, Envelope) and m not in skip and m._meta.label != 'procurement.StockLot']


def closure_review(project, cutoff=None):
    from procurement.models import StockEvent
    from procurement.pending import build
    from workflow.engine import record_link
    from .models import ContractSecurity
    cutoff = cutoff or business_date()
    groups = []
    unfinished, seen = [], set()
    for m in _envelope_models():
        for d in m.objects.filter(project=project, status__in=UNFINISHED).order_by('created_at')[:200]:
            seen.add(str(d.pk))
            unfinished.append({'recordId': str(d.pk), 'documentNo': d.document_no or 'Draft', 'type': m._meta.verbose_name.title(),
                               'resource': m.RESOURCE, 'status': d.status, 'link': record_link(m.RESOURCE, d.pk)})
    groups.append({'key': 'unfinished', 'label': 'Unfinished documents (draft / returned / in approval)', 'blocking': True,
                   'hint': 'Submit, decide, cancel or reject each document.', 'items': unfinished})
    pipe = [r for r in build(_Unscoped(), project, cutoff) if r['recordId'] not in seen]
    groups.append({'key': 'procurement', 'label': 'Open procurement pipeline', 'blocking': True,
                   'hint': 'Short-close POs, receive / return in-transit material and settle invoices.',
                   'items': [{'recordId': r['recordId'], 'documentNo': r['documentNo'], 'type': r['stageLabel'], 'resource': r['resource'],
                              'status': r['status'], 'detail': r.get('action', ''), 'link': record_link(r['resource'], r['recordId'])} for r in pipe]})
    stock = (StockEvent.objects.filter(lot__project=project).values('lot__item__code', 'lot__item__name', 'lot__uom__code', 'lot__ownership')
             .annotate(q=Sum('qty')).filter(q__gt=0).order_by('lot__item__code'))
    groups.append({'key': 'stock', 'label': 'Stock on hand in project stores', 'blocking': True,
                   'hint': 'Transfer, consume, return to client or adjust remaining stock before closure.',
                   'items': [{'recordId': s['lot__item__code'], 'documentNo': s['lot__item__code'], 'type': s['lot__item__name'],
                              'resource': 'stock_lot', 'status': 'client-owned' if s['lot__ownership'] == 'client' else 'own',
                              'detail': f"{Decimal(s['q']).normalize():f} {s['lot__uom__code']}", 'link': '/stock'} for s in stock]})
    secs = ContractSecurity.objects.filter(project=project).exclude(status__in=['released', 'invoked', 'cancelled', 'rejected', 'returned', 'closed'])
    secs = [s for s in secs if s.status not in UNFINISHED]
    groups.append({'key': 'securities', 'label': 'Live EMD / BG / security deposits', 'blocking': False,
                   'hint': 'Performance BG may run through the defect liability period — acknowledge and track release.',
                   'items': [{'recordId': str(s.pk), 'documentNo': s.document_no, 'type': {'emd': 'EMD', 'performance_bg': 'Performance BG', 'security_deposit': 'Security deposit'}.get(s.kind, s.kind), 'resource': s.RESOURCE,
                              'status': s.status, 'detail': f'{s.instrument_no} · expires {s.expiry_date or "—"}', 'link': record_link(s.RESOURCE, s.pk)} for s in secs]})
    stores = Warehouse.objects.filter(project=project, status='active')
    groups.append({'key': 'stores', 'label': 'Project stores that will be closed', 'blocking': False, 'info': True,
                   'hint': 'Closing the project closes these stores for new movements.',
                   'items': [{'recordId': str(w.pk), 'documentNo': w.code, 'type': 'Store', 'resource': 'warehouse', 'status': w.status,
                              'detail': w.name, 'link': ''} for w in stores]})
    from core.quality_gates import completion_issues
    quality = completion_issues(project)
    groups.append({'key':'quality','label':'Unresolved QC / snags / bridge QA holds','blocking':True,
                   'hint':'Verify corrective work or approve the applicable waiver before project closure.',
                   'items':[{'recordId':q['code'],'documentNo':'Quality hold','type':q['code'],'resource':'qc_inspection',
                             'status':'blocked','detail':q['message'],'link':'/quality/checklists'} for q in quality]})
    for g in groups:
        g['count'] = len(g['items'])
    blocking = sum(g['count'] for g in groups if g['blocking'])
    warnings = sum(g['count'] for g in groups if not g['blocking'] and not g.get('info'))
    return {'cutoff': str(cutoff), 'groups': groups, 'blocking': blocking, 'warnings': warnings, 'canClose': blocking == 0}


@transaction.atomic
def close(user, authz, project, version, reason, acknowledge_warnings=False):
    project = Project.objects.select_for_update().get(pk=project.pk)
    check_version(project, version)
    require(authz, project, 'close')
    if project.status != 'active':
        raise DomainError('Only an active project can be closed', code='INVALID_TRANSITION', status=409)
    if not (reason or '').strip():
        raise DomainError('Record the closure note (completion certificate / handover reference)', field_errors={'reason': ['Required']})
    review = closure_review(project)
    if review['blocking']:
        raise DomainError(f'{review["blocking"]} open item(s) block closure; resolve them first', code='OPEN_ITEMS', status=409)
    if review['warnings'] and not acknowledge_warnings:
        raise DomainError('Acknowledge the open warnings (e.g. live securities) to close', code='WARNINGS_UNACKNOWLEDGED', status=409)
    Warehouse.objects.filter(project=project, status='active').update(status='closed')
    project.status = 'closed'
    bump(project)
    log(project, user, 'closed', reason, {'review': review})
    return project


# ---- calendar ---------------------------------------------------------------------------------------------------------
@transaction.atomic
def set_calendar(user, authz, project, weekly_off, holidays, hours_per_day, effective_from, note=''):
    project = Project.objects.select_for_update().get(pk=project.pk)
    require(authz, project, 'edit_draft')
    if project.status == 'closed':
        raise DomainError('A closed project calendar cannot change', code='PROJECT_CLOSED', status=409)
    days = sorted(set(int(d) for d in weekly_off))
    if any(d < 1 or d > 7 for d in days) or len(days) > 3:
        raise DomainError('Choose at most three weekly off days', field_errors={'weeklyOff': ['Invalid']})
    if not (Decimal('1') <= Decimal(hours_per_day) <= Decimal('24')):
        raise DomainError('Working hours per day must be 1–24', field_errors={'hoursPerDay': ['Invalid']})
    clean, dates = [], set()
    for h in holidays:
        d, name = h.get('date'), (h.get('name') or '').strip()
        if not d or not name:
            raise DomainError('Each holiday needs a date and a name', field_errors={'holidays': ['Date and name required']})
        d = date.fromisoformat(str(d))
        if d in dates:
            raise DomainError(f'Holiday {d} is listed twice', field_errors={'holidays': ['Duplicate date']})
        dates.add(d)
        clean.append({'date': str(d), 'name': name[:120]})
    clean.sort(key=lambda h: h['date'])
    prev = current_calendar(project)
    if prev and effective_from < prev.effective_from:
        raise DomainError('A new calendar version cannot be effective before the current version', code='INVALID_DATES')
    cal = ProjectCalendar.objects.create(project=project, version_no=(prev.version_no + 1) if prev else 1, weekly_off=days,
                                         holidays=clean, hours_per_day=hours_per_day, effective_from=effective_from,
                                         note=note[:1000], created_by=user)
    log(project, user, 'calendar', note, {'version': cal.version_no, 'weeklyOff': days, 'holidays': len(clean)})
    return cal


def working_days(cal, start, end):
    """Working days between two dates (inclusive) for a calendar version; used by readiness and schedules."""
    if not cal or end < start:
        return 0
    off, hol = set(cal.weekly_off), {h['date'] for h in cal.holidays}
    n, d = 0, start
    while d <= end:
        if d.isoweekday() not in off and str(d) not in hol:
            n += 1
        d += timedelta(days=1)
    return n


# ---- sites & stores ---------------------------------------------------------------------------------------------------
@transaction.atomic
def add_site(user, authz, project, code, name, address='', latitude=None, longitude=None, geofence_m=300):
    project = Project.objects.select_for_update().get(pk=project.pk)
    require(authz, project, 'edit_draft')
    if project.status == 'closed':
        raise DomainError('Sites cannot be added to a closed project', code='PROJECT_CLOSED', status=409)
    code = code.strip().upper()
    if not re.fullmatch(r'[A-Z0-9_-]{1,30}', code):
        raise DomainError('Site code may use A–Z, 0–9, hyphen and underscore', field_errors={'code': ['Invalid']})
    if Site.objects.filter(project=project, code=code).exists():
        raise DomainError('Site code already exists in this project', code='DUPLICATE_SITE', status=409, field_errors={'code': ['Duplicate']})
    if (latitude is None) != (longitude is None):
        raise DomainError('Provide both latitude and longitude', field_errors={'latitude': ['Both required']})
    site = Site.objects.create(project=project, code=code, name=name.strip(), address=address, latitude=latitude, longitude=longitude, geofence_m=geofence_m)
    log(project, user, 'site_added', '', {'site': code, 'name': site.name})
    return site


@transaction.atomic
def add_store(user, authz, project, code, name, site=None):
    project = Project.objects.select_for_update().get(pk=project.pk)
    require(authz, project, 'edit_draft')
    if project.status == 'closed':
        raise DomainError('Stores cannot be added to a closed project', code='PROJECT_CLOSED', status=409)
    code = code.strip().upper()
    if not re.fullmatch(r'[A-Z0-9_-]{1,20}', code):
        raise DomainError('Store code may use A–Z, 0–9, hyphen and underscore (max 20)', field_errors={'code': ['Invalid']})
    if site and site.project_id != project.pk:
        raise DomainError('Choose a site of this project', field_errors={'siteId': ['Other project']})
    if Warehouse.objects.filter(entity_id=project.entity_id, code=code).exists():
        raise DomainError('Store code already exists in this legal entity', code='DUPLICATE_STORE', status=409, field_errors={'code': ['Duplicate']})
    wh = Warehouse.objects.create(org_id=project.org_id, entity_id=project.entity_id, project=project, site=site, code=code, name=name.strip()[:100])
    Bin.objects.get_or_create(warehouse=wh, code='RECEIVING')
    log(project, user, 'store_added', '', {'store': code, 'site': site.code if site else None})
    return wh


# ---- project team (scope role assignments) ---------------------------------------------------------------------------
@transaction.atomic
def add_member(user, authz, project, member, role, sites=(), valid_from=None, valid_to=None):
    project = Project.objects.select_for_update().get(pk=project.pk)
    require(authz, project, 'manage_team')
    if project.status == 'closed':
        raise DomainError('A closed project team cannot change', code='PROJECT_CLOSED', status=409)
    if member.org_id != user.org_id or not member.is_active:
        raise DomainError('Choose an active user of the organisation', field_errors={'userId': ['Invalid user']})
    if member.pk == user.pk:
        raise DomainError('Another administrator must change your own authority', code='SELF_ASSIGNMENT', status=403)
    if role.is_privileged or role.is_external:
        raise DomainError('Privileged and external roles are granted from Settings › Access with MFA', code='ROLE_NOT_ALLOWED', status=403)
    valid_from = valid_from or timezone.localdate()  # same clock as RoleAssignment.active_q
    if valid_to and valid_to < valid_from:
        raise DomainError('Valid-to cannot precede valid-from', code='INVALID_DATES')
    sites = list(sites)
    if any(s.project_id != project.pk for s in sites):
        raise DomainError('Choose sites of this project', field_errors={'siteIds': ['Other project']})
    if team_q(project).filter(user=member, role=role).exists():
        raise DomainError(f'{member.get_full_name() or member.username} already holds {role.name} on this project', code='TEAM_DUPLICATE', status=409)
    a = RoleAssignment.objects.create(user=member, role=role, org_id=project.org_id, entity_id=project.entity_id, all_projects=False,
                                      valid_from=valid_from, valid_to=valid_to, granted_by=user)
    a.projects.set([project])
    a.sites.set(sites)
    audit('role_assignment.create', None, actor=user, org_id=project.org_id, object_type='iam.roleassignment', object_id=str(a.pk),
          data={'user': member.username, 'role': role.code, 'project': project.code, 'sites': [s.code for s in sites]})
    log(project, user, 'team_added', '', {'user': member.username, 'role': role.code, 'sites': [s.code for s in sites]})
    return a


def current_role(member, project):
    """The person's present (non-privileged) role in the project's company — used when adding many people at once."""
    a = (RoleAssignment.objects.filter(RoleAssignment.active_q(), user=member, entity_id=project.entity_id, role__is_privileged=False, role__is_external=False)
         .exclude(role_id='EMPLOYEE_SELF').select_related('role').order_by('-all_projects', 'created_at').first())
    return a.role if a else None


def role_by_designation(designation, org_id):
    """Access for someone with no role yet: the project role of their designation's job profile (never privileged)."""
    from iam import job_profiles as jp
    codes = jp.BY_KEY[jp.suggest(designation, org_id)][4]
    roles = {r.code: r for r in Role.objects.filter(code__in=list(codes) + ['EMPLOYEE_SELF'], is_privileged=False, is_external=False)}
    return next((roles[c] for c in codes if c in roles and c != 'EMPLOYEE_SELF'), roles.get('EMPLOYEE_SELF'))


def revocable(a, project):
    return (not a.all_projects and not a.role.is_privileged and [p.pk for p in a.projects.all()] == [project.pk])


@transaction.atomic
def revoke_member(user, authz, project, assignment, reason):
    project = Project.objects.select_for_update().get(pk=project.pk)
    require(authz, project, 'manage_team')
    a = RoleAssignment.objects.select_for_update().get(pk=assignment.pk)
    if a.is_revoked:
        raise DomainError('Assignment already revoked', code='NOT_EDITABLE', status=409)
    if not revocable(a, project):
        raise DomainError('This assignment covers other projects; change it from Settings › Access', code='ROLE_NOT_ALLOWED', status=403)
    if a.user_id == user.pk:
        raise DomainError('Another administrator must change your own authority', code='SELF_ASSIGNMENT', status=403)
    if not (reason or '').strip():
        raise DomainError('Record why the member leaves the project', field_errors={'reason': ['Required']})
    a.is_revoked = True
    a.version += 1
    a.save(update_fields=['is_revoked', 'version'])
    audit('role_assignment.revoke', None, actor=user, org_id=project.org_id, reason=reason, object_type='iam.roleassignment', object_id=str(a.pk),
          data={'user': a.user.username, 'role': a.role_id, 'project': project.code})
    log(project, user, 'team_revoked', reason, {'user': a.user.username, 'role': a.role_id})
    return a


# ---- closed-project correction window --------------------------------------------------------------------------------
def active_correction(project_id, on=None):
    on = on or business_date()
    return ProjectCorrection.objects.filter(project_id=project_id, status='approved', valid_from__lte=on, valid_until__gte=on).first()


def _check_window(valid_from, valid_until):
    today = business_date()
    if valid_from < today or valid_until < valid_from or (valid_until - valid_from).days >= CORRECTION_MAX_DAYS:
        raise DomainError(f'Correction window must start today or later and last at most {CORRECTION_MAX_DAYS} days', code='INVALID_DATES')


@transaction.atomic
def correction_create(user, authz, project, reason, valid_from, valid_until):
    project = Project.objects.select_for_update().get(pk=project.pk)
    obj = ProjectCorrection(org_id=project.org_id, entity_id=project.entity_id, project=project, created_by=user, updated_by=user,
                            reason=(reason or '').strip(), valid_from=valid_from, valid_until=valid_until)
    if not authz.can(obj.RESOURCE, 'create_draft', obj).allowed:
        from rest_framework.exceptions import PermissionDenied
        raise PermissionDenied('Not permitted to request a correction window')
    if project.status != 'closed':
        raise DomainError('Correction windows apply only to closed projects', code='PROJECT_NOT_CLOSED', status=409)
    if not obj.reason:
        raise DomainError('Explain what must be corrected', field_errors={'reason': ['Required']})
    _check_window(valid_from, valid_until)
    if ProjectCorrection.objects.filter(project=project, status__in=['draft', 'returned', 'in_review']).exists():
        raise DomainError('Continue the open correction request of this project', code='CORRECTION_OPEN', status=409)
    obj.document_no = next_document_no(project.entity, obj.DOC_TYPE)
    obj.save()
    audit('project_correction.create', obj, actor=user, reason=obj.reason)
    return obj


@transaction.atomic
def correction_transition(user, authz, correction, action, version, note=''):
    obj = ProjectCorrection.objects.select_for_update().get(pk=correction.pk)
    check_version(obj, version)

    def need(act):
        if not authz.can(obj.RESOURCE, act, obj).allowed:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied('Not permitted')
    if action == 'submit' and obj.status in EDITABLE:
        need('submit')
        _check_window(obj.valid_from, obj.valid_until)
        engine.submit(obj, user)
        obj.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and obj.status == 'in_review':
        if action != 'approve' and not note.strip():
            raise DomainError('Record the reason', field_errors={'note': ['Required']})
        if action == 'approve' and obj.valid_until < business_date():
            raise DomainError('The requested window has already passed', code='INVALID_DATES', status=409)
        outcome = engine.decide(obj, user, action, note, authz=authz)
        if outcome in ('approved', 'returned', 'rejected'):
            obj.status = outcome
            if outcome == 'approved':
                obj.approved_at = timezone.now()
    elif action == 'cancel' and obj.status in EDITABLE:
        need('edit_draft')
        obj.status = 'cancelled'
    elif action == 'end' and obj.status == 'approved':
        if not (authz.can(obj.RESOURCE, 'edit_draft', obj).allowed or authz.can(obj.RESOURCE, 'approve', obj).allowed):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied('Not permitted')
        obj.status = 'ended'
        obj.valid_until = min(obj.valid_until, business_date())
    else:
        raise DomainError('Invalid correction transition', code='INVALID_TRANSITION', status=409)
    obj.version += 1
    obj.updated_by = user
    obj.save()
    audit(f'project_correction.{action}', obj, actor=user, reason=note)
    emit(f'project_correction.{action}', f'project_correction:{obj.pk}:{obj.version}', {'id': str(obj.pk)})
    if obj.status in ('approved', 'ended') and action in ('approve', 'end'):
        log(obj.project, user, 'correction_opened' if action == 'approve' else 'correction_ended', note,
            {'documentNo': obj.document_no, 'from': str(obj.valid_from), 'until': str(obj.valid_until)})
    return obj


# ---- freeze guard ------------------------------------------------------------------------------------------------------
def guard_closed_project(sender, instance, **kwargs):
    """pre_save: freeze project-bound transactions after closure unless an approved correction window is open."""
    if not isinstance(instance, Envelope) or isinstance(instance, ProjectCorrection):
        return
    pid = getattr(instance, 'project_id', None)
    if not pid:
        return
    status = Project.objects.filter(pk=pid).values_list('status', flat=True).first()
    if status == 'closed' and not active_correction(pid):
        raise DomainError('This project is closed; entries need an approved correction window', code='PROJECT_CLOSED', status=409)


def guard_closed_wbs(sender, instance, **kwargs):
    if instance.project_id and Project.objects.filter(pk=instance.project_id, status='closed').exists() and not active_correction(instance.project_id):
        raise DomainError('This project is closed; WBS changes need an approved correction window', code='PROJECT_CLOSED', status=409)
