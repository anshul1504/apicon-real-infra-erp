"""PL-05 drawing management: register → revision → technical review (PM) → issue (supersedes the previous issue,
exact file revision frozen) → distribution & acknowledgement. One current issued revision per drawing; GFC issues need
the client / IE approval reference. DPR lines keep the exact revision used at capture.
"""
import re

from django.db import transaction
from django.utils import timezone

from core.models import Project
from core.services import DomainError, audit, check_version, emit, next_document_no
from iam.models import User
from workflow import engine

from .models import DRAWING_DISCIPLINES, DRAWING_PURPOSES, DRAWING_TYPES, Drawing, DrawingDistribution, DrawingRevision, WbsNode

EDITABLE = ('draft', 'returned', 'rejected')


def deny(msg='Not permitted'):
    from rest_framework.exceptions import PermissionDenied
    raise PermissionDenied(msg)


def key(v):
    return re.sub(r'[^A-Z0-9]', '', (v or '').upper())


def need(authz, project, action):
    if not authz.check('drawing', action, entity_id=project.entity_id, project_id=project.pk).allowed:
        deny()


def current_file(rev):
    from files.models import FileObject
    return FileObject.objects.filter(owner_type='projects.drawingrevision', owner_id=rev.pk, status='complete', is_removed=False, is_current=True).order_by('-created_at').first()


@transaction.atomic
def create_drawing(user, authz, project, number, title, discipline, drawing_type, wbs_ids=()):
    project = Project.objects.select_for_update().get(pk=project.pk)
    need(authz, project, 'create_draft')
    if project.status == 'closed':
        raise DomainError('This project is closed', code='PROJECT_CLOSED', status=409)
    if discipline not in DRAWING_DISCIPLINES or drawing_type not in DRAWING_TYPES:
        raise DomainError('Choose a discipline and drawing type', field_errors={'discipline': ['Invalid']})
    k = key(number)
    if not k or not (title or '').strip():
        raise DomainError('Enter the drawing number and title', field_errors={'number': ['Required']})
    if Drawing.objects.filter(project=project, number_key=k).exists():
        raise DomainError('This drawing number already exists in the project', code='DUPLICATE_DRAWING', status=409)
    nodes = list(WbsNode.objects.filter(pk__in=wbs_ids, project=project))
    if len(nodes) != len(set(wbs_ids)):
        raise DomainError('Link WBS nodes of this project', code='WBS_SCOPE', field_errors={'wbsIds': ['Other project']})
    d = Drawing.objects.create(project=project, number=number.strip().upper(), number_key=k, title=title.strip(), discipline=discipline,
                               drawing_type=drawing_type, created_by=user)
    d.wbs.set(nodes)
    audit('drawing.create', None, actor=user, org_id=project.org_id, object_type='projects.drawing', object_id=str(d.pk), data={'number': d.number})
    return d


@transaction.atomic
def update_drawing(user, authz, drawing, version, data):
    d = Drawing.objects.select_for_update().get(pk=drawing.pk)
    check_version(d, version)
    need(authz, d.project, 'edit_draft')
    if 'title' in data:
        d.title = data['title'].strip() or d.title
    if 'wbs_ids' in data:
        nodes = list(WbsNode.objects.filter(pk__in=data['wbs_ids'], project=d.project))
        if len(nodes) != len(set(data['wbs_ids'])):
            raise DomainError('Link WBS nodes of this project', code='WBS_SCOPE')
        d.wbs.set(nodes)
    d.version += 1
    d.save()
    return d


@transaction.atomic
def add_revision(user, authz, drawing, code, purpose, change_note='', client_ref=''):
    d = Drawing.objects.select_for_update().get(pk=drawing.pk)
    project = d.project
    obj = DrawingRevision(org_id=project.org_id, entity_id=project.entity_id, project=project, drawing=d, created_by=user, updated_by=user,
                          revision_code=(code or '').strip().upper(), purpose=purpose, change_note=(change_note or '').strip(),
                          client_approval_ref=(client_ref or '').strip())
    if not authz.can(obj.RESOURCE, 'create_draft', obj).allowed:
        deny()
    if not re.fullmatch(r'[A-Z0-9.-]{1,10}', obj.revision_code):
        raise DomainError('Revision code like R0, R1 or A', field_errors={'revisionCode': ['Invalid']})
    if purpose not in DRAWING_PURPOSES:
        raise DomainError('Choose the issue purpose', field_errors={'purpose': ['Invalid']})
    if DrawingRevision.objects.filter(drawing=d, revision_code=obj.revision_code).exists():
        raise DomainError('This revision code already exists for the drawing', code='DUPLICATE_REVISION', status=409)
    if DrawingRevision.objects.filter(drawing=d, status__in=['draft', 'returned', 'in_review', 'approved']).exists():
        raise DomainError('Finish the open revision of this drawing first', code='REVISION_OPEN', status=409)
    if DrawingRevision.objects.filter(drawing=d).exists() and not obj.change_note:
        raise DomainError('Describe what changed from the previous revision', field_errors={'changeNote': ['Required']})
    obj.document_no = next_document_no(project.entity, obj.DOC_TYPE)
    obj.save()
    audit('drawing.revision', obj, actor=user, data={'number': d.number, 'revision': obj.revision_code})
    return obj


@transaction.atomic
def update_revision(user, authz, rev, version, data):
    obj = DrawingRevision.objects.select_for_update().get(pk=rev.pk)
    check_version(obj, version)
    if obj.status not in EDITABLE or not authz.can(obj.RESOURCE, 'edit_draft', obj).allowed:
        raise DomainError('Only a draft revision can be edited', code='NOT_EDITABLE', status=409)
    for k in ('purpose', 'change_note', 'client_approval_ref'):
        if k in data:
            setattr(obj, k, (data[k] or '').strip())
    if obj.purpose not in DRAWING_PURPOSES:
        raise DomainError('Choose the issue purpose', field_errors={'purpose': ['Invalid']})
    obj.version += 1
    obj.updated_by = user
    obj.save()
    return obj


@transaction.atomic
def transition(user, authz, rev, action, version, note='', recipients=()):
    obj = DrawingRevision.objects.select_for_update().select_related('drawing').get(pk=rev.pk)
    check_version(obj, version)
    if action == 'submit' and obj.status in EDITABLE:
        if not authz.can(obj.RESOURCE, 'submit', obj).allowed:
            deny()
        if not current_file(obj):
            raise DomainError('Attach the drawing file before technical review', code='PROOF_REQUIRED', status=409)
        engine.submit(obj, user)
        obj.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and obj.status == 'in_review':
        if action != 'approve' and not note.strip():
            raise DomainError('Record the review comments', field_errors={'note': ['Required']})
        outcome = engine.decide(obj, user, action, note, authz=authz)
        if outcome in ('approved', 'returned', 'rejected'):
            obj.status = outcome
    elif action == 'issue' and obj.status == 'approved':
        if not authz.can(obj.RESOURCE, 'issue', obj).allowed:
            deny('Only the document controller issues drawings')
        if obj.purpose == 'construction' and not obj.client_approval_ref:
            raise DomainError('A GFC issue needs the client / IE approval reference', code='GFC_APPROVAL_REQUIRED', status=409)
        f = current_file(obj)
        if not f:
            raise DomainError('The drawing file was withdrawn; attach it again', code='PROOF_REQUIRED', status=409)
        people = list(User.objects.filter(pk__in=recipients, org_id=obj.org_id, is_active=True))
        if len(people) != len(set(recipients)):
            raise DomainError('Choose active users as recipients', field_errors={'recipients': ['Invalid']})
        now = timezone.now()
        for old in DrawingRevision.objects.select_for_update().filter(drawing=obj.drawing, status='issued'):
            old.status, old.superseded_at = 'superseded', now
            old.version += 1
            old.save(update_fields=['status', 'superseded_at', 'version'])
            audit('drawing.superseded', old, actor=user, data={'by': obj.revision_code})
        obj.status, obj.issued_at, obj.issued_by = 'issued', now, user
        obj.file_snapshot = {'fileId': str(f.pk), 'filename': f.filename, 'revision': f.revision, 'checksum': f.checksum_sha256}
        for p in people:
            DrawingDistribution.objects.get_or_create(revision=obj, user=p)
            emit('drawing.issued', f'drawing:{obj.pk}:issued:{p.pk}', {'revision': str(obj.pk), 'user': str(p.pk)})
    elif action == 'cancel' and obj.status in EDITABLE:
        if not authz.can(obj.RESOURCE, 'edit_draft', obj).allowed:
            deny()
        obj.status = 'cancelled'
    else:
        raise DomainError('Invalid drawing transition', code='INVALID_TRANSITION', status=409)
    obj.version += 1
    obj.updated_by = user
    obj.save()
    audit(f'drawing.{action}', obj, actor=user, reason=note)
    emit(f'drawing.{action}', f'drawing:{obj.pk}:{obj.version}', {'id': str(obj.pk)})
    return obj


@transaction.atomic
def acknowledge(user, rev, note=''):
    row = DrawingDistribution.objects.select_for_update().filter(revision=rev, user=user).first()
    if not row:
        raise DomainError('You are not on the distribution list of this revision', code='NOT_RECIPIENT', status=403)
    if rev.status != 'issued':
        raise DomainError('Only the current issued revision can be acknowledged', code='NOT_CURRENT', status=409)
    if row.acknowledged_at:
        return row
    row.acknowledged_at, row.note = timezone.now(), (note or '')[:500]
    row.save(update_fields=['acknowledged_at', 'note'])
    audit('drawing.acknowledged', rev, actor=user)
    return row


def issued_for(project, wbs_id=None):
    qs = DrawingRevision.objects.filter(project=project, status='issued').select_related('drawing')
    if wbs_id:
        qs = qs.filter(drawing__wbs=wbs_id)
    return qs
