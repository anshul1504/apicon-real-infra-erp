"""Shared helpers for the contracts app."""
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Sum

from core.models import Project
from core.services import DomainError, audit, emit, bump
from workflow import engine

EDITABLE = ('draft', 'returned', 'rejected')
Z = Decimal('0')
Q2, Q3 = Decimal('0.01'), Decimal('0.001')


def r2(v):
    return Decimal(v or 0).quantize(Q2, rounding=ROUND_HALF_UP)


def r3(v):
    return Decimal(v or 0).quantize(Q3, rounding=ROUND_HALF_UP)


def deny(msg='Not permitted'):
    from rest_framework.exceptions import PermissionDenied
    raise PermissionDenied(msg)


def need(authz, obj, action):
    if not authz.can(obj.RESOURCE, action, obj).allowed:
        deny()


def can_on(authz, resource, action, project):
    return authz.check(resource, action, entity_id=project.entity_id, project_id=project.pk).allowed


def open_project(project):
    project = Project.objects.select_for_update().get(pk=project.pk)
    if project.status == 'closed':
        raise DomainError('This project is closed', code='PROJECT_CLOSED', status=409)
    return project


def stamp(obj, user, action, note='', data=None):
    obj.save()
    bump(obj, user)
    audit(f'{obj.RESOURCE}.{action}', obj, actor=user, reason=note, data=data or {})
    emit(f'{obj.RESOURCE}.{action}', f'{obj.RESOURCE}:{obj.pk}:{obj.version}', {'id': str(obj.pk)})


def decide(user, authz, obj, action, note, on_submit=None, on_approve=None, amount=None, final_status='approved'):
    """Maker → checker flow through the workflow engine. Returns the action performed or None."""
    if action == 'submit' and obj.status in EDITABLE:
        need(authz, obj, 'submit')
        if on_submit:
            on_submit(obj)
        engine.submit(obj, user, amount=amount)
        obj.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and obj.status == 'in_review':
        if action != 'approve' and not (note or '').strip():
            raise DomainError('Record the reason', field_errors={'note': ['Required']})
        outcome = engine.decide(obj, user, action, note, authz=authz)
        if outcome == 'approved':
            obj.status = final_status
            if on_approve:
                on_approve(obj)
        elif outcome in ('returned', 'rejected'):
            obj.status = outcome
    elif action == 'cancel' and obj.status in EDITABLE:
        need(authz, obj, 'edit_draft')
        if not (note or '').strip():
            raise DomainError('Record the cancellation reason', field_errors={'note': ['Required']})
        obj.status = 'cancelled'
    else:
        raise DomainError(f'Cannot {action} a {obj.status.replace("_", " ")} record', code='INVALID_TRANSITION', status=409)
    stamp(obj, user, action, note)
    return action


def transitions(obj, authz, user, extra=()):
    acts = []
    if obj.status in EDITABLE and authz.can(obj.RESOURCE, 'submit', obj).allowed:
        acts += ['submit', 'cancel']
    if obj.status == 'in_review' and engine.eligible_task(obj, user, authz)[0]:
        acts += ['approve', 'return', 'reject']
    return acts + list(extra)


def verified_qty(line, exclude=None):
    q = line.measurements.filter(status='approved')
    if exclude:
        q = q.exclude(pk=exclude)
    return q.aggregate(s=Sum('qty'))['s'] or Z


def verified_value(line):
    return line.measurements.filter(status='approved').aggregate(s=Sum('amount'))['s'] or Z


def budget_code(wbs):
    return (wbs.cost_code or wbs.code)[:60]
