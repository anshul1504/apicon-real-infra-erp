"""IT-01..06 services.

Tickets are visible to their requester, their watchers and IT support (it_ticket grants, entity scope). Requesters need no grant:
any signed-in user can report an issue. Access requests never grant anything themselves; on final approval the same validations as
Settings → Role assignments run and a dated RoleAssignment is created (privileged roles bump the user's security version).
Lock order: ticket → access request.
"""
from datetime import date, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, F, Max, Q
from django.utils import timezone

from core.models import LegalEntity, OutboxEvent, Project, Site
from core.services import DomainError, Forbidden, audit, bump, check_version, emit, next_document_no
from iam.authz import Authz
from iam.models import Role, RoleAssignment, TrustedDevice, User
from workflow import engine
from .models import (AccessRequest, BackupRun, HealthEvent, SlaPolicy, Ticket, TicketComment, ACTIVE, CATEGORIES, DEFAULT_SLA,
                     HEALTH_KINDS, IT_ASSET_CATEGORIES, PRIORITIES)

AUTO_CLOSE_DAYS = 7
ADMIN_ROLES = {'SUPER_ADMIN', 'ORG_ADMIN'}


def who(u): return (u.get_full_name() or u.username) if u else None
def bad(msg, field, code='VALIDATION', status=422): return DomainError(msg, code=code, status=status, field_errors={field: [msg]})


def has_grant(authz, resource, action):
    return any((g.role, resource, action) in authz.grants for g in authz.grantables)


def is_it(authz, t, action='view'):
    return authz.can('it_ticket', action, t).allowed


def visible_q(user, authz):
    """Requester + watchers + IT support scope."""
    return Q(created_by=user) | Q(watchers__contains=[str(user.pk)]) | authz.scope_q('it_ticket', 'view')


def can_see(user, authz, t):
    return t.created_by_id == user.pk or str(user.pk) in (t.watchers or []) or is_it(authz, t)


def default_entity(user, authz):
    ids = [g.entity_id for g in authz.grantables]
    e = LegalEntity.objects.filter(org=user.org, is_active=True, pk__in=ids).order_by('code').first()
    return e or LegalEntity.objects.filter(org=user.org, is_active=True).order_by('code').first()


def sla_for(org, priority):
    p = SlaPolicy.objects.filter(org=org, priority=priority).first()
    return (p.response_hours, p.resolve_hours) if p else DEFAULT_SLA[priority]


def sla_table(org):
    have = {p.priority: p for p in SlaPolicy.objects.filter(org=org)}
    return [{'priority': k, 'responseHours': have[k].response_hours if k in have else DEFAULT_SLA[k][0],
             'resolveHours': have[k].resolve_hours if k in have else DEFAULT_SLA[k][1], 'version': have[k].version if k in have else 0}
            for k in PRIORITIES]


def it_staff(entity_id):
    ids = RoleAssignment.objects.filter(RoleAssignment.active_q(), role_id='IT_SUPPORT', entity_id=entity_id, user__is_active=True).values_list('user_id', flat=True)
    return User.objects.filter(pk__in=ids).order_by('first_name', 'username')


def _log(t, user, action, note='', **extra):
    t.history = [*(t.history or []), {'at': timezone.now().isoformat(), 'action': action, 'actor': who(user) if user else 'BridgeLink', 'note': note,
                                      'version': t.version + 1, **extra}]


def stamp(t, user, action, note='', data=None):
    _log(t, user, action, note)
    t.save()
    bump(t, user)
    audit(f'it_ticket.{action}', t, actor=user, reason=note, data=data or {})
    emit(f'it_ticket.{action}', f'it_ticket:{t.pk}:{t.version}:{action}', {'id': str(t.pk), 'documentNo': t.document_no, 'status': t.status, **(data or {})})
    return t


def _set_clock(t, start):
    t.clock_started_at = start
    t.response_due_at = start + timedelta(hours=t.sla_response_hours) if not t.first_response_at else t.response_due_at
    t.resolve_due_at = start + timedelta(hours=t.sla_resolve_hours)


def _watchers(user, ids):
    ids = list(dict.fromkeys(str(i) for i in (ids or [])))
    found = set(str(u) for u in User.objects.filter(org=user.org, is_active=True, pk__in=ids, party_id__isnull=True).values_list('pk', flat=True))
    if len(found) != len(ids): raise bad('Watchers must be active internal users of your organisation', 'watchers')
    return ids


def _asset(user, authz, entity, asset_id, it):
    if not asset_id: return None
    from assets.models import Asset
    a = Asset.objects.filter(pk=asset_id, org=user.org, entity=entity, category__in=IT_ASSET_CATEGORIES).exclude(status='disposed').first()
    # requesters reference the IT equipment in their own custody; IT support may reference any IT asset of the company
    if not a or (not it and a.custodian_id != user.pk): raise bad('Pick an IT asset (laptop, printer, network device) in your custody', 'assetId')
    return a


# ---- IT-01 / 02 tickets ----------------------------------------------------------------------------------------------------
@transaction.atomic
def create_ticket(user, authz, d):
    existing = Ticket.objects.filter(org=user.org, created_by=user, client_draft_id=d['clientDraftId']).first()
    if existing: return existing, False  # exact retry of the same report
    entity = None
    if d.get('entityId'):
        entity = LegalEntity.objects.filter(pk=d['entityId'], org=user.org, is_active=True).first()
        if not entity: raise bad('Unknown company', 'entityId')
    entity = entity or default_entity(user, authz)
    if not entity: raise DomainError('Your organisation has no active company to file the ticket against', code='NO_ENTITY')
    probe = Ticket(org=user.org, entity=entity)
    it = is_it(authz, probe, 'work')
    event = None
    if d.get('healthEventId'):
        if not has_grant(authz, 'system_health', 'convert'): raise Forbidden('Only IT support can convert a health event into a ticket')
        event = HealthEvent.objects.filter(pk=d['healthEventId']).filter(Q(org_id=user.org_id) | Q(org_id__isnull=True)).first()
        if not event: raise bad('Unknown health event', 'healthEventId')
    elif d.get('traceId'):  # the requester's own failed request (same trace id) is linked automatically
        event = HealthEvent.objects.filter(trace_id=d['traceId'][:64], user=user).order_by('-at').first()
    priority = d.get('priority') or 'medium'
    resp, resolve = sla_for(user.org, priority)
    now = timezone.now()
    t = Ticket(org=user.org, entity=entity, project_id=d.get('projectId'), created_by=user, updated_by=user, client_draft_id=d['clientDraftId'],
               summary=d['summary'].strip()[:200], description=d.get('description', ''), category=d.get('category') or 'bug', priority=priority,
               page_url=(d.get('pageUrl') or '')[:500], module=(d.get('module') or '')[:40], device=(d.get('device') or '')[:300],
               trace_id=(d.get('traceId') or (event.trace_id if event else ''))[:64], health_event=event,
               asset=_asset(user, authz, entity, d.get('assetId'), it), watchers=_watchers(user, d.get('watchers')),
               sla_response_hours=resp, sla_resolve_hours=resolve, status='open')
    if t.project_id and not Project.objects.filter(pk=t.project_id, org=user.org, entity=entity).exists(): raise bad('Project does not belong to this company', 'projectId')
    if t.category not in CATEGORIES: raise bad('Unknown category', 'category')
    _set_clock(t, now)
    t.document_no = next_document_no(entity, Ticket.DOC_TYPE)
    _log(t, user, 'create', d.get('description', '')[:300])
    t.version = 0
    try:
        with transaction.atomic(): t.save()
    except IntegrityError:
        return Ticket.objects.get(org=user.org, created_by=user, client_draft_id=d['clientDraftId']), False
    bump(t, user)
    audit('it_ticket.create', t, actor=user, data={'priority': priority, 'category': t.category})
    emit('it_ticket.created', f'it_ticket:{t.pk}:created', {'id': str(t.pk), 'documentNo': t.document_no, 'priority': priority,
                                                            'notify': [str(u.pk) for u in it_staff(entity.pk)]})
    return t, True


def transitions(user, authz, t):
    out = []
    it = is_it(authz, t, 'work')
    mine = t.created_by_id == user.pk
    if t.status == 'open' and it: out.append('start')
    if t.status in ACTIVE and it: out.append('resolve')
    if t.status == 'resolved' and (mine or it): out += ['close', 'reopen']
    if t.status == 'closed' and (mine or it): out.append('reopen')
    if t.status == 'open' and mine and not t.first_response_at: out.append('cancel')
    return out


@transaction.atomic
def transition(user, authz, t, version, action, note=''):
    t = Ticket.objects.select_for_update().get(pk=t.pk)
    check_version(t, version)
    if action not in transitions(user, authz, t):
        if not can_see(user, authz, t): raise Forbidden('Not your ticket')
        raise DomainError(f'Cannot {action} a {t.status.replace("_", " ")} ticket', code='INVALID_TRANSITION', status=409)
    now = timezone.now()
    note = (note or '').strip()
    if action in ('resolve', 'reopen', 'cancel') and not note:
        raise bad({'resolve': 'Describe the resolution', 'reopen': 'Give the reason for reopening', 'cancel': 'Give the reason'}[action], 'note')
    if action == 'start':
        t.status = 'in_progress'
        t.assignee_id = t.assignee_id or user.pk
        t.first_response_at = t.first_response_at or now
    elif action == 'resolve':
        t.status, t.resolution, t.resolved_at = 'resolved', note, now
        t.first_response_at = t.first_response_at or now
    elif action == 'close':
        t.status, t.closed_at = 'closed', now
    elif action == 'reopen':
        t.status = 'in_progress' if t.assignee_id else 'open'
        t.reopen_count += 1
        t.resolved_at = t.closed_at = None
        _set_clock(t, now)
    elif action == 'cancel':
        t.status, t.closed_at = 'cancelled', now
    t.updated_by = user
    return stamp(t, user, action, note)


@transaction.atomic
def assign(user, authz, t, version, assignee_id, priority=None, watchers=None, note=''):
    t = Ticket.objects.select_for_update().get(pk=t.pk)
    if not is_it(authz, t, 'assign'): raise Forbidden('Only IT support can assign tickets')
    check_version(t, version)
    if t.status not in ACTIVE: raise DomainError('Reopen the ticket before reassigning it', code='INVALID_TRANSITION', status=409)
    if assignee_id and not it_staff(t.entity_id).filter(pk=assignee_id).exists(): raise bad('Assign to an active IT support member of this company', 'assigneeId')
    changed = {}
    if str(t.assignee_id or '') != str(assignee_id or ''): changed['assignee'] = str(assignee_id or '')
    t.assignee_id = assignee_id or None
    if priority and priority != t.priority:
        if priority not in PRIORITIES: raise bad('Unknown priority', 'priority')
        changed['priority'] = f'{t.priority} → {priority}'
        t.priority = priority
        t.sla_response_hours, t.sla_resolve_hours = sla_for(t.org, priority)
        _set_clock(t, t.clock_started_at or t.created_at)
        t.reminders = [k for k in (t.reminders or []) if not k.endswith(f':{t.reopen_count}')]  # new deadline → a new reminder may be due
    if watchers is not None:
        t.watchers = _watchers(user, watchers)
        changed['watchers'] = len(t.watchers)
    if not changed: raise DomainError('Nothing changed', code='NO_CHANGE', status=409)
    return stamp(t, user, 'assign', note, data=changed)


@transaction.atomic
def set_watchers(user, authz, t, version, watchers):
    t = Ticket.objects.select_for_update().get(pk=t.pk)
    if t.created_by_id != user.pk and not is_it(authz, t, 'work'): raise Forbidden('Only the requester or IT support can change watchers')
    check_version(t, version)
    t.watchers = _watchers(user, watchers)
    return stamp(t, user, 'watchers', data={'watchers': len(t.watchers)})


@transaction.atomic
def comment(user, authz, t, body, internal=False):
    t = Ticket.objects.select_for_update().get(pk=t.pk)
    if not can_see(user, authz, t): raise Forbidden('Not your ticket')
    it = is_it(authz, t, 'work')
    if internal and not it: raise Forbidden('Only IT support can add internal work notes')
    if t.status in ('closed', 'cancelled'): raise DomainError('Reopen the ticket to add a comment', code='TICKET_CLOSED', status=409)
    body = (body or '').strip()
    if not body: raise bad('Write a comment', 'body')
    c = TicketComment.objects.create(ticket=t, author=user, body=body[:8000], internal=internal)
    if it and not internal and not t.first_response_at and t.created_by_id != user.pk:
        t.first_response_at = timezone.now()
        t.save(update_fields=['first_response_at'])
    audit('it_ticket.comment', t, actor=user, data={'internal': internal})
    if not internal:
        emit('it_ticket.comment', f'it_ticket:{t.pk}:comment:{c.pk}', {'id': str(t.pk), 'documentNo': t.document_no,
                                                                     'notify': [x for x in [str(t.created_by_id), *t.watchers, str(t.assignee_id or '')] if x and x != str(user.pk)]})
    return c


def flags(t, now=None):
    now = now or timezone.now()
    active = t.status in ACTIVE
    return {'responseOverdue': bool(active and not t.first_response_at and t.response_due_at and t.response_due_at < now),
            'resolveOverdue': bool(active and t.resolve_due_at and t.resolve_due_at < now)}


def sweep(now=None):
    """Queue one overdue reminder per breach (response / resolution) per reopen cycle; auto-close long-resolved tickets."""
    now = now or timezone.now()
    queued = closed = 0
    for t in Ticket.objects.filter(status__in=ACTIVE).filter(Q(resolve_due_at__lt=now) | Q(first_response_at__isnull=True, response_due_at__lt=now)):
        with transaction.atomic():
            t = Ticket.objects.select_for_update().get(pk=t.pk)
            f = flags(t, now)
            for kind, late in [('response', f['responseOverdue']), ('resolve', f['resolveOverdue'])]:
                key = f'{kind}:{t.reopen_count}'
                if not late or key in (t.reminders or []): continue
                to = [str(t.assignee_id)] if t.assignee_id else [str(u.pk) for u in it_staff(t.entity_id)]
                emit('it_ticket.overdue', f'it_ticket:{t.pk}:overdue:{key}', {'id': str(t.pk), 'documentNo': t.document_no, 'breach': kind,
                                                                             'priority': t.priority, 'notify': to})
                t.reminders = [*(t.reminders or []), key]
                _log(t, None, 'overdue_reminder', f'{"First response" if kind == "response" else "Resolution"} SLA breached; reminder queued')
                t.save(update_fields=['reminders', 'history'])
                queued += 1
    cutoff = now - timedelta(days=AUTO_CLOSE_DAYS)
    for t in Ticket.objects.filter(status='resolved', resolved_at__lt=cutoff):
        with transaction.atomic():
            t = Ticket.objects.select_for_update().get(pk=t.pk)
            if t.status != 'resolved': continue
            t.status, t.closed_at = 'closed', now
            _log(t, None, 'auto_close', f'No response {AUTO_CLOSE_DAYS} days after resolution')
            t.version += 1
            t.save()
            emit('it_ticket.close', f'it_ticket:{t.pk}:{t.version}:auto_close', {'id': str(t.pk), 'documentNo': t.document_no})
            closed += 1
    return {'reminders': queued, 'autoClosed': closed}


@transaction.atomic
def save_sla(user, authz, rows):
    org = user.org
    probe = Ticket(org=org, entity=default_entity(user, authz))
    if not is_it(authz, probe, 'configure'): raise Forbidden('Only IT support can change ticket SLAs')
    for r in rows:
        if r['priority'] not in PRIORITIES: raise bad('Unknown priority', 'priority')
        if r['responseHours'] < 1 or r['resolveHours'] < r['responseHours']: raise bad('Resolution time must be at least the first-response time', 'resolveHours')
        p = SlaPolicy.objects.select_for_update().filter(org=org, priority=r['priority']).first()
        if p:
            if r.get('version') is not None and r['version'] != p.version: raise DomainError(f'SLA for {r["priority"]} changed; reload', code='STALE_VERSION', status=409)
            if (p.response_hours, p.resolve_hours) == (r['responseHours'], r['resolveHours']): continue
            p.response_hours, p.resolve_hours, p.version, p.updated_by = r['responseHours'], r['resolveHours'], p.version + 1, user
            p.save()
        else:
            p = SlaPolicy.objects.create(org=org, priority=r['priority'], response_hours=r['responseHours'], resolve_hours=r['resolveHours'], updated_by=user)
        audit('it_sla.update', object_type='helpdesk.slapolicy', object_id=str(p.pk), actor=user, org_id=org.pk,
              data={'priority': p.priority, 'responseHours': p.response_hours, 'resolveHours': p.resolve_hours})
    return sla_table(org)  # applies to new tickets and to priority changes; open tickets keep their snapshot


# ---- IT-03 access requests -------------------------------------------------------------------------------------------------
def validate_request(org, for_user, role, entity, all_projects, project_ids, site_ids, valid_from, valid_to, exclude=None):
    """Same rules as Settings → Role assignments (iam/settings_api.py)."""
    if role.code in ADMIN_ROLES: raise bad('Administrator roles are granted only by a corporate administrator in Settings', 'roleCode', code='ADMIN_ROLE_NOT_REQUESTABLE')
    if role.is_external: raise bad('External roles need a verified party binding and are set up in Settings', 'roleCode')
    if not for_user.is_active or for_user.party_id: raise bad('Access can be requested only for active internal users', 'forUserId')
    ps = list(Project.objects.filter(pk__in=project_ids, org=org, entity=entity))
    ss = list(Site.objects.filter(pk__in=site_ids, project__org=org, project__entity=entity))
    if len(ps) != len(set(project_ids)) or len(ss) != len(set(site_ids)): raise bad('Projects and sites must belong to the selected company', 'projectIds')
    if all_projects and (ps or ss): raise bad('For all-project access, clear the project / site selections', 'projectIds')
    if not all_projects and not ps: raise bad('Select at least one project or ask for all-project access', 'projectIds')
    if ss and any(s.project_id not in {p.pk for p in ps} for s in ss): raise bad('Every selected site must belong to a selected project', 'siteIds')
    if valid_to and valid_to < valid_from: raise bad('End date cannot precede start date', 'validTo')
    if RoleAssignment.objects.filter(user=for_user, role=role, entity=entity, is_revoked=False).filter(
            Q(valid_to__isnull=True) | Q(valid_to__gte=valid_from)).filter(valid_from__lte=valid_to or date.max).exists():
        raise DomainError('This user already holds this role for the company in that period', code='DUPLICATE_ASSIGNMENT', status=409)
    return ps, ss


@transaction.atomic
def create_request(user, authz, d):
    entity = LegalEntity.objects.filter(pk=d['entityId'], org=user.org, is_active=True).first()
    if not entity: raise bad('Unknown company', 'entityId')
    for_user = user
    if d.get('forUserId') and str(d['forUserId']) != str(user.pk):
        if not authz.check('it_ticket', 'work', entity_id=entity.pk).allowed: raise Forbidden('Only IT support can request access on behalf of another user')
        for_user = User.objects.filter(pk=d['forUserId'], org=user.org).first()
        if not for_user: raise bad('Unknown user', 'forUserId')
    role = Role.objects.filter(code=d['roleCode']).first()
    if not role: raise bad('Unknown role', 'roleCode')
    valid_from = d.get('validFrom') or timezone.localdate()
    if valid_from < timezone.localdate(): raise bad('Access cannot start in the past', 'validFrom')
    pids, sids = [str(x) for x in d.get('projectIds', [])], [str(x) for x in d.get('siteIds', [])]
    validate_request(user.org, for_user, role, entity, d.get('allProjects', False), pids, sids, valid_from, d.get('validTo'))
    if AccessRequest.objects.filter(org=user.org, for_user=for_user, role=role, entity=entity, status='in_review').exists():
        raise DomainError('An access request for this role is already waiting for approval', code='DUPLICATE_REQUEST', status=409)
    ticket = None
    if d.get('ticketId'):
        ticket = Ticket.objects.filter(pk=d['ticketId'], org=user.org).first()
        if not ticket or not can_see(user, authz, ticket): raise bad('Unknown ticket', 'ticketId')
    ar = AccessRequest.objects.create(org=user.org, entity=entity, created_by=user, updated_by=user, for_user=for_user, role=role,
                                      all_projects=d.get('allProjects', False), projects=pids, sites=sids, valid_from=valid_from,
                                      valid_to=d.get('validTo'), justification=d['justification'].strip(), ticket=ticket,
                                      document_no=next_document_no(entity, AccessRequest.DOC_TYPE))
    engine.submit(ar, user)
    ar.status = 'in_review'
    ar.save(update_fields=['status'])
    audit('access_request.submit', ar, actor=user, data={'role': role.code, 'forUser': str(for_user.pk)})
    emit('access_request.submit', f'access_request:{ar.pk}:submit', {'id': str(ar.pk), 'documentNo': ar.document_no, 'role': role.code})
    return ar


def request_transitions(user, authz, ar):
    out = []
    if ar.status == 'in_review':
        if user.pk not in (ar.for_user_id, ar.created_by_id) and engine.eligible_task(ar, user, authz)[0]: out += ['approve', 'reject']
        if ar.created_by_id == user.pk: out.append('cancel')
    return out


@transaction.atomic
def decide_request(user, authz, ar, version, action, note=''):
    ar = AccessRequest.objects.select_for_update().get(pk=ar.pk)
    check_version(ar, version)
    note = (note or '').strip()
    if ar.status != 'in_review': raise DomainError(f'This request is already {ar.status.replace("_", " ")}', code='INVALID_TRANSITION', status=409)
    if action == 'cancel':
        if ar.created_by_id != user.pk: raise Forbidden('Only the requester can withdraw this request')
        engine.cancel(ar)
        ar.status = 'cancelled'
    else:
        if user.pk in (ar.for_user_id, ar.created_by_id): raise Forbidden('You cannot approve your own access', code='SELF_APPROVAL')
        if action == 'reject' and not note: raise bad('Give the reason for rejecting', 'note')
        if action == 'approve':
            if not authz.check('user', 'administer', entity_id=ar.entity_id).allowed: raise Forbidden('Approval needs an administrator of this company')
            ps, ss = validate_request(ar.org, ar.for_user, ar.role, ar.entity, ar.all_projects, ar.projects, ar.sites,
                                      max(ar.valid_from, timezone.localdate()), ar.valid_to)
        outcome = engine.decide(ar, user, action, note, authz=authz)
        if outcome == 'approved':
            a = RoleAssignment.objects.create(user=ar.for_user, role=ar.role, org=ar.org, entity=ar.entity, all_projects=ar.all_projects,
                                              valid_from=max(ar.valid_from, timezone.localdate()), valid_to=ar.valid_to, granted_by=user)
            a.projects.set(ps)
            a.sites.set(ss)
            if ar.role.is_privileged:  # same as Settings: privileged authority forces re-authentication
                User.objects.filter(pk=a.user_id).update(security_version=F('security_version') + 1, version=F('version') + 1)
                TrustedDevice.objects.filter(user_id=a.user_id).delete()
            audit('settings.create', a, actor=user, role='ORG_ADMIN', reason=f'Access request {ar.document_no}', org_id=ar.org_id)
            emit('settings.changed', f'settings:iam.roleassignment:{a.pk}:{a.version}', {'type': 'iam.roleassignment', 'id': str(a.pk), 'version': a.version})
            ar.status, ar.assignment, ar.approved_at, ar.approved_by = 'approved', a, timezone.now(), user
            if ar.ticket_id and ar.ticket.status in ACTIVE:
                TicketComment.objects.create(ticket=ar.ticket, author=user, body=f'Access request {ar.document_no} approved: {ar.role.name} from {a.valid_from}.')
        elif outcome in ('rejected', 'returned'):
            ar.status = 'rejected'
    ar.updated_by = user
    ar.save()
    bump(ar, user)
    audit(f'access_request.{action}', ar, actor=user, reason=note)
    emit(f'access_request.{action}', f'access_request:{ar.pk}:{ar.version}:{action}', {'id': str(ar.pk), 'documentNo': ar.document_no,
                                                                                      'status': ar.status, 'notify': [str(ar.for_user_id), str(ar.created_by_id)]})
    return ar


def requestable_roles():
    return Role.objects.exclude(code__in=ADMIN_ROLES).exclude(is_external=True).order_by('name')


# ---- IT-04 system health ---------------------------------------------------------------------------------------------------
def health(org, hours=24):
    now = timezone.now()
    since = now - timedelta(hours=hours)
    ev = HealthEvent.objects.filter(Q(org_id=org.pk) | Q(org_id__isnull=True), at__gte=since)
    counts = {k: 0 for k in HEALTH_KINDS}
    counts.update({r['kind']: r['n'] for r in ev.values('kind').annotate(n=Count('id'))})
    slow = list(ev.filter(kind='slow_request').values('method', 'route').annotate(n=Count('id'), avgMs=Avg('duration_ms'), maxMs=Max('duration_ms')).order_by('-n', '-maxMs')[:10])
    errors = list(ev.filter(kind='server_error').values('method', 'route', 'error').annotate(n=Count('id'), last=Max('at')).order_by('-n')[:10])
    denied = list(ev.filter(kind__in=['permission_denied', 'auth_failure']).values('kind', 'route').annotate(n=Count('id')).order_by('-n')[:10])
    recent = []
    for e in ev.select_related('user').prefetch_related('tickets').order_by('-at')[:50]:
        t = next(iter(e.tickets.all()), None)
        recent.append({'id': e.pk, 'at': e.at, 'kind': e.kind, 'method': e.method, 'route': e.route, 'status': e.status, 'durationMs': e.duration_ms,
                       'traceId': e.trace_id, 'user': who(e.user), 'error': e.error, 'ticketId': str(t.pk) if t else None, 'ticketNo': t.document_no if t else None})
    pending = OutboxEvent.objects.filter(processed_at__isnull=True, dead=False)
    oldest = pending.order_by('created_at').values_list('created_at', flat=True).first()
    lag = int((now - oldest).total_seconds()) if oldest else 0
    outbox = {'pending': pending.count(), 'oldestPendingSeconds': lag, 'retrying': pending.filter(attempts__gt=0).count(),
              'dead': OutboxEvent.objects.filter(dead=True).count(), 'lagState': 'ok' if lag < 300 else 'warn' if lag < 3600 else 'critical'}
    last = BackupRun.objects.order_by('-at').first()
    last_ok = BackupRun.objects.filter(status='ok').order_by('-at').first()
    age = (now - last_ok.at).total_seconds() / 3600 if last_ok else None
    backup = {'lastAt': last.at if last else None, 'lastStatus': last.status if last else None, 'lastOkAt': last_ok.at if last_ok else None,
              'lastOkAgeHours': round(age, 1) if age is not None else None, 'location': last_ok.location if last_ok else '',
              'sizeBytes': last_ok.size_bytes if last_ok else None, 'restoreTestedAt': BackupRun.objects.filter(restore_tested=True).order_by('-at').values_list('at', flat=True).first(),
              'state': 'never' if not last_ok else 'failed' if last and last.status != 'ok' else 'stale' if age > 26 else 'ok'}
    tickets = Ticket.objects.filter(org=org)
    active = tickets.filter(status__in=ACTIVE)
    tk = {'open': active.count(), 'unassigned': active.filter(assignee__isnull=True).count(),
          'responseOverdue': active.filter(first_response_at__isnull=True, response_due_at__lt=now).count(),
          'resolveOverdue': active.filter(resolve_due_at__lt=now).count(), 'resolvedToday': tickets.filter(resolved_at__gte=now - timedelta(hours=24)).count(),
          'pendingAccess': AccessRequest.objects.filter(org=org, status='in_review').count()}
    return {'windowHours': hours, 'generatedAt': now, 'counts': counts, 'slowThresholdMs': getattr(settings, 'HEALTH_SLOW_MS', 2000), 'slowRoutes': slow,
            'errorGroups': errors, 'denials': denied, 'recent': recent, 'outbox': outbox, 'backup': backup, 'tickets': tk}
