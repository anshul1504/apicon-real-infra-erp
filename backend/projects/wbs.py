"""PL-08 Work Breakdown Structure.

* Draft nodes (never published and never referenced) are edited freely by the WBS maker.
* "Publish structure" validates the whole tree and freezes an append-only structure version.
* A node is *posted* once published or referenced (requests, estimates, consumption, work copy, schedule, DPR …).
  Structural fields of posted nodes (parent, code, quantity, UOM, active) change only through an approved WbsChange;
  node ids never change, and each change keeps the before/after path so older reports still resolve.
* Cycles and cross-project parents are rejected everywhere.
"""
import re
import uuid
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from core.models import Project
from core.services import DomainError, audit, check_version, emit, next_document_no
from masters.models import Uom
from workflow import engine

from .models import WbsChange, WbsNode, WbsNodeEvent, WbsStructureVersion

STRUCTURAL = ('parent_id', 'code', 'quantity', 'uom_id', 'is_active')
DESCRIPTIVE = ('name', 'owner_id', 'cost_code', 'deliverable', 'sort_order')
KINDS = ('reparent', 'recode', 'quantity', 'deactivate', 'reactivate')
EDITABLE = ('draft', 'returned', 'rejected')


def deny(msg='Not permitted'):
    from rest_framework.exceptions import PermissionDenied
    raise PermissionDenied(msg)


def need(authz, project, action, resource='wbs'):
    if not authz.check(resource, action, entity_id=project.entity_id, project_id=project.pk).allowed:
        deny(f'Not permitted to {action.replace("_", " ")} the WBS')


def open_project(project):
    if project.status == 'closed':
        raise DomainError('This project is closed', code='PROJECT_CLOSED', status=409)


# ---- references -------------------------------------------------------------------------------------------------------
def reference_counts(project):
    """{node_id: {label: count}} for every transaction/master that points at a WBS node."""
    from django.apps import apps
    from django.db.models import Count
    out = {}
    for model in apps.get_models():
        if model in (WbsNode, WbsNodeEvent) or model._meta.app_label not in ('procurement', 'projects', 'planning', 'contracts'):
            continue
        for f in model._meta.get_fields():
            if getattr(f, 'many_to_one', False) or getattr(f, 'one_to_one', False):
                if getattr(f, 'related_model', None) is WbsNode and f.concrete and f.name != 'parent':
                    label = str(model._meta.verbose_name).title()
                    rows = model.objects.filter(**{f'{f.name}__project': project}).values(f.attname).annotate(n=Count('pk'))
                    for r in rows:
                        out.setdefault(r[f.attname], {})
                        out[r[f.attname]][label] = out[r[f.attname]].get(label, 0) + r['n']
    return out


def is_referenced(node):
    return bool(reference_counts(node.project).get(node.pk))


def is_posted(node):
    return bool(node.published_at) or is_referenced(node)


# ---- tree helpers -----------------------------------------------------------------------------------------------------
def nodes(project):
    return list(WbsNode.objects.filter(project=project).select_related('uom', 'owner'))


def paths(items):
    by = {n.pk: n for n in items}
    out = {}
    for n in items:
        parts, cur, seen = [], n, set()
        while cur:
            if cur.pk in seen:
                raise DomainError('Cycle in WBS hierarchy', code='WBS_CYCLE', status=409)
            seen.add(cur.pk)
            parts.append(cur.code)
            cur = by.get(cur.parent_id)
        out[n.pk] = ' / '.join(reversed(parts))
    return out


def validate_tree(project, items=None):
    items = items if items is not None else nodes(project)
    by = {n.pk: n for n in items}
    codes = set()
    for n in items:
        if n.parent_id and n.parent_id not in by:
            raise DomainError(f'{n.code}: parent must be in the same project', code='WBS_CROSS_PROJECT', status=409)
        key = n.code.upper()
        if key in codes:
            raise DomainError(f'Duplicate WBS code {n.code}', code='DUPLICATE_WBS_CODE', status=409)
        codes.add(key)
        if (n.quantity is None) != (n.uom_id is None):
            raise DomainError(f'{n.code}: quantity and UOM go together', code='WBS_QTY_UOM')
        if n.is_active and n.parent_id and not by[n.parent_id].is_active:
            raise DomainError(f'{n.code}: an active node cannot sit under an inactive parent', code='WBS_INACTIVE_PARENT', status=409)
    paths(items)  # raises on cycles
    return items


def snapshot(n, path):
    return {'id': str(n.pk), 'code': n.code, 'name': n.name, 'parent': str(n.parent_id) if n.parent_id else None, 'path': path,
            'quantity': None if n.quantity is None else f'{n.quantity.normalize():f}', 'uom': n.uom.code if n.uom_id else None,
            'costCode': n.cost_code, 'deliverable': n.deliverable, 'owner': n.owner.username if n.owner_id else None, 'active': n.is_active}


def freeze_version(project, user, reason, change=None):
    items = nodes(project)
    p = paths(items)
    last = WbsStructureVersion.objects.filter(project=project).order_by('-version_no').first()
    return WbsStructureVersion.objects.create(project=project, version_no=(last.version_no + 1) if last else 1, reason=reason[:2000], change=change,
                                              tree=[snapshot(n, p[n.pk]) for n in sorted(items, key=lambda n: p[n.pk])], created_by=user)


def _event(node, user, kind, before, after, change=None):
    WbsNodeEvent.objects.create(node=node, change=change, kind=kind, before=before, after=after, actor=user)


def _set(node, data, project):
    if 'parent' in data:
        parent = data['parent']
        if parent and parent.project_id != project.pk:
            raise DomainError('Parent must be in the same project', code='WBS_CROSS_PROJECT', status=409)
        node.parent = parent
    if 'code' in data:
        code = (data['code'] or '').strip()
        if not re.fullmatch(r'[A-Za-z0-9._/-]{1,40}', code):
            raise DomainError('WBS code may use letters, digits, dot, slash, hyphen and underscore', field_errors={'code': ['Invalid']})
        node.code = code
    for k in ('name', 'cost_code', 'deliverable'):
        if k in data:
            setattr(node, k, (data[k] or '').strip())
    if 'quantity' in data:
        node.quantity = data['quantity']
    if 'uom' in data:
        node.uom = data['uom']
    if 'owner' in data:
        node.owner = data['owner']
    if 'sort_order' in data:
        node.sort_order = data['sort_order']
    if not node.name:
        raise DomainError('Enter the WBS name', field_errors={'name': ['Required']})
    if node.quantity is not None and node.quantity < 0:
        raise DomainError('Quantity cannot be negative', field_errors={'quantity': ['Negative']})


# ---- draft node maintenance ------------------------------------------------------------------------------------------
@transaction.atomic
def create_node(user, authz, project, data):
    project = Project.objects.select_for_update().get(pk=project.pk)
    need(authz, project, 'create_draft')
    open_project(project)
    node = WbsNode(project=project, code='', name='')
    _set(node, data, project)
    items = nodes(project) + [node]
    validate_tree(project, items)
    node._wbs_apply = True
    node.save()
    _event(node, user, 'created', {}, snapshot(node, paths(nodes(project))[node.pk]))
    audit('wbs.create', None, actor=user, org_id=project.org_id, object_type='projects.wbsnode', object_id=str(node.pk), data={'code': node.code})
    return node


@transaction.atomic
def update_node(user, authz, node, version, data):
    project = Project.objects.select_for_update().get(pk=node.project_id)
    node = WbsNode.objects.select_for_update().get(pk=node.pk)
    check_version(node, version)
    need(authz, project, 'edit_draft')
    open_project(project)
    posted = is_posted(node)
    structural = {'parent', 'code', 'quantity', 'uom'} & set(data)
    if posted:
        changed = [k for k in structural if (getattr(node, k + '_id', None) if k in ('parent', 'uom') else getattr(node, k)) !=
                   (data[k].pk if k in ('parent', 'uom') and data[k] else data[k])]
        if changed:
            raise DomainError('This node is published or referenced; change its structure through a WBS revision',
                              code='WBS_REVISION_REQUIRED', status=409, field_errors={k: ['Needs revision'] for k in changed})
    before = snapshot(node, paths(nodes(project))[node.pk])
    _set(node, data, project)
    validate_tree(project, [n if n.pk != node.pk else node for n in nodes(project)])
    node.version += 1
    node._wbs_apply = True
    node.save()
    _event(node, user, 'updated', before, snapshot(node, paths(nodes(project))[node.pk]))
    return node


@transaction.atomic
def delete_node(user, authz, node):
    project = Project.objects.select_for_update().get(pk=node.project_id)
    need(authz, project, 'edit_draft')
    open_project(project)
    node = WbsNode.objects.select_for_update().get(pk=node.pk)
    if is_posted(node):
        raise DomainError('Published or referenced nodes are deactivated through a WBS revision, never deleted', code='WBS_REVISION_REQUIRED', status=409)
    if node.children.exists():
        raise DomainError('Delete or move the child nodes first', code='WBS_HAS_CHILDREN', status=409)
    if WbsNodeEvent.objects.filter(node=node).exclude(kind__in=['created', 'updated']).exists():
        raise DomainError('This node has revision history and cannot be deleted', code='WBS_REVISION_REQUIRED', status=409)
    audit('wbs.delete', None, actor=user, org_id=project.org_id, object_type='projects.wbsnode', object_id=str(node.pk), data={'code': node.code})
    WbsNodeEvent.objects.filter(node=node).delete()
    node.delete()


@transaction.atomic
def publish(user, authz, project, note=''):
    project = Project.objects.select_for_update().get(pk=project.pk)
    need(authz, project, 'submit')
    open_project(project)
    items = validate_tree(project)
    drafts = [n for n in items if not n.published_at]
    if not drafts:
        raise DomainError('Nothing new to publish', code='NOTHING_TO_PUBLISH', status=409)
    now = timezone.now()
    for n in drafts:
        n.published_at = now
        n._wbs_apply = True
        n.save(update_fields=['published_at'])
    v = freeze_version(project, user, note or f'Published {len(drafts)} node(s)')
    audit('wbs.publish', None, actor=user, org_id=project.org_id, object_type='core.project', object_id=str(project.pk), data={'version': v.version_no, 'nodes': len(drafts)})
    emit('wbs.published', f'wbs:{project.pk}:v{v.version_no}', {'project': str(project.pk), 'version': v.version_no})
    return v


# ---- controlled revision ----------------------------------------------------------------------------------------------
def _resolve_lines(project, lines):
    """Validate requested changes against a working copy of the tree; return normalised lines and the candidate tree."""
    items = {n.pk: n for n in nodes(project)}
    p0 = paths(list(items.values()))
    out, seen = [], set()
    if not lines:
        raise DomainError('Add at least one structural change', field_errors={'lines': ['Required']})
    for ln in lines:
        node = items.get(ln['node'])
        if not node:
            raise DomainError('Choose nodes of this project', code='WBS_CROSS_PROJECT', status=409)
        kind = ln['kind']
        if kind not in KINDS:
            raise DomainError('Unknown change kind', field_errors={'lines': ['Invalid kind']})
        if (node.pk, kind) in seen:
            raise DomainError(f'{node.code}: {kind} requested twice', field_errors={'lines': ['Duplicate']})
        seen.add((node.pk, kind))
        before = snapshot(node, p0[node.pk])
        if kind == 'reparent':
            parent = items.get(ln.get('parent')) if ln.get('parent') else None
            if ln.get('parent') and not parent:
                raise DomainError('Parent must be in the same project', code='WBS_CROSS_PROJECT', status=409)
            if parent and parent.pk == node.pk:
                raise DomainError('A node cannot be its own parent', code='WBS_CYCLE', status=409)
            node.parent = parent
            node.parent_id = parent.pk if parent else None
        elif kind == 'recode':
            code = (ln.get('code') or '').strip()
            if not re.fullmatch(r'[A-Za-z0-9._/-]{1,40}', code) or code == node.code:
                raise DomainError('Enter a new valid code', field_errors={'lines': ['Invalid code']})
            node.code = code
        elif kind == 'quantity':
            q = ln.get('quantity')
            uom = Uom.objects.filter(pk=ln.get('uom'), org_id=project.org_id).first() if ln.get('uom') else node.uom
            if q is None or Decimal(str(q)) < 0 or not uom:
                raise DomainError('Enter a non-negative quantity and UOM', field_errors={'lines': ['Invalid quantity']})
            node.quantity, node.uom, node.uom_id = Decimal(str(q)), uom, uom.pk
        elif kind == 'deactivate':
            if not node.is_active:
                raise DomainError(f'{node.code} is already inactive', field_errors={'lines': ['Already inactive']})
            node.is_active = False
        elif kind == 'reactivate':
            if node.is_active:
                raise DomainError(f'{node.code} is already active', field_errors={'lines': ['Already active']})
            node.is_active = True
        out.append({'node': str(node.pk), 'kind': kind, 'before': before})
    paths(list(items.values()))  # reject cycles before walking ancestors
    for n in items.values():  # deactivating a parent deactivates its subtree
        cur = n
        while cur.parent_id and n.is_active:
            cur = items[cur.parent_id]
            if not cur.is_active:
                raise DomainError(f'{n.code} would stay active under inactive {cur.code}; deactivate the subtree too', code='WBS_INACTIVE_PARENT', status=409)
    validate_tree(project, list(items.values()))
    p1 = paths(list(items.values()))
    for ln in out:
        ln['after'] = snapshot(items[uuid.UUID(ln['node'])], p1[uuid.UUID(ln['node'])])
    return out


@transaction.atomic
def change_create(user, authz, project, reason, lines):
    project = Project.objects.select_for_update().get(pk=project.pk)
    obj = WbsChange(org_id=project.org_id, entity_id=project.entity_id, project=project, created_by=user, updated_by=user, reason=(reason or '').strip())
    if not authz.can(obj.RESOURCE, 'create_draft', obj).allowed:
        deny('Not permitted to raise WBS revisions')
    open_project(project)
    if not obj.reason:
        raise DomainError('Explain the revision', field_errors={'reason': ['Required']})
    for ln in lines:
        ln['node'] = uuid.UUID(str(ln['node']))
        if ln.get('parent'):
            ln['parent'] = uuid.UUID(str(ln['parent']))
    obj.lines = _resolve_lines(project, lines)
    obj.document_no = next_document_no(project.entity, obj.DOC_TYPE)
    obj.save()
    audit('wbs_change.create', obj, actor=user, reason=obj.reason)
    return obj


def _apply(obj, user):
    project = Project.objects.select_for_update().get(pk=obj.project_id)
    open_project(project)
    raw = [{**ln['after'], 'kind': ln['kind'], 'node': uuid.UUID(ln['node'])} for ln in obj.lines]
    req = []
    for r in raw:
        x = {'node': r['node'], 'kind': r['kind']}
        if r['kind'] == 'reparent':
            x['parent'] = uuid.UUID(r['parent']) if r['parent'] else None
        if r['kind'] == 'recode':
            x['code'] = r['code']
        if r['kind'] == 'quantity':
            x['quantity'] = r['quantity']
            x['uom'] = Uom.objects.get(org_id=project.org_id, code=r['uom']).pk
        req.append(x)
    # Re-validate against the *current* tree: a stale revision fails instead of silently overwriting.
    fresh = _resolve_lines(project, req)
    for ln, old in zip(fresh, obj.lines):
        if ln['before'] != old['before']:
            raise DomainError('The WBS changed after this revision was raised; raise a new revision', code='STALE_REVISION', status=409)
    by = {str(n.pk): n for n in WbsNode.objects.select_for_update().filter(project=project)}
    for ln in fresh:
        n, a = by[ln['node']], ln['after']
        n.parent_id = uuid.UUID(a['parent']) if a['parent'] else None
        n.code = a['code']
        n.quantity = None if a['quantity'] is None else Decimal(a['quantity'])
        n.uom = Uom.objects.get(org_id=project.org_id, code=a['uom']) if a['uom'] else None
        n.is_active = a['active']
        n.version += 1
        n._wbs_apply = True
        n.save()
        _event(n, user, ln['kind'], ln['before'], a, obj)
    obj.lines = fresh
    obj.applied_at = timezone.now()
    freeze_version(project, user, f'{obj.document_no}: {obj.reason}', obj)


@transaction.atomic
def change_transition(user, authz, change, action, version, note=''):
    obj = WbsChange.objects.select_for_update().get(pk=change.pk)
    check_version(obj, version)
    if action == 'submit' and obj.status in EDITABLE:
        if not authz.can(obj.RESOURCE, 'submit', obj).allowed:
            deny()
        engine.submit(obj, user)
        obj.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and obj.status == 'in_review':
        if action != 'approve' and not note.strip():
            raise DomainError('Record the reason', field_errors={'note': ['Required']})
        outcome = engine.decide(obj, user, action, note, authz=authz)
        if outcome == 'approved':
            _apply(obj, user)
        if outcome in ('approved', 'returned', 'rejected'):
            obj.status = outcome
    elif action == 'cancel' and obj.status in EDITABLE:
        if not authz.can(obj.RESOURCE, 'edit_draft', obj).allowed:
            deny()
        obj.status = 'cancelled'
    else:
        raise DomainError('Invalid WBS revision transition', code='INVALID_TRANSITION', status=409)
    obj.version += 1
    obj.updated_by = user
    obj.save()
    audit(f'wbs_change.{action}', obj, actor=user, reason=note)
    emit(f'wbs_change.{action}', f'wbs_change:{obj.pk}:{obj.version}', {'id': str(obj.pk)})
    return obj


# ---- guard ------------------------------------------------------------------------------------------------------------
def guard_structure(sender, instance, **kwargs):
    """pre_save: structural edits of a published / referenced node must come through an approved WbsChange."""
    if getattr(instance, '_wbs_apply', False) or instance._state.adding:
        return
    old = WbsNode.objects.filter(pk=instance.pk).first()
    if not old:
        return
    if instance.parent_id and instance.parent_id == instance.pk:
        raise DomainError('Cycle in WBS hierarchy', code='WBS_CYCLE', status=409)
    changed = [f for f in STRUCTURAL if getattr(old, f) != getattr(instance, f)]
    if changed and is_posted(old):
        raise DomainError('This node is published or referenced; change its structure through a WBS revision', code='WBS_REVISION_REQUIRED', status=409)
