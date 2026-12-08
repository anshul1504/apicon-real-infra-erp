"""PL-02: versioned work/subwork library, controlled publishing and immutable project copies.

Library documents are entity-level masters. Copying into a project still needs that project's WBS maker grant.
"""
from django.db import transaction
from django.db.models import Max
from django.core.exceptions import ValidationError
from django.utils import timezone
from core.models import LegalEntity,Project
from core.services import DomainError,Forbidden,check_version,next_document_no,audit,emit
from procurement.receipts import require
from workflow import engine
from .models import WorkCategory,WorkItem,WbsNode,WbsWorkBinding
from masters.models import Uom
from .tenders import normal,changed

EDITABLE=('draft','returned','rejected')


def work_snapshot(obj):
    return {'id':str(obj.pk),'family':str(obj.family),'documentNo':obj.document_no,'revision':obj.revision,'code':obj.code,
        'description':obj.description,'uomId':str(obj.uom_id),'uom':obj.uom_snapshot.get('code',obj.uom.code),'category':obj.category_snapshot or {'code':obj.category.code,'name':obj.category.name},
        'parentId':str(obj.parent_id) if obj.parent_id else None,'parentCode':obj.parent.code if obj.parent_id else None,
        'approvedAt':obj.approved_at.isoformat() if obj.approved_at else None}


@transaction.atomic
def category_create(user,entity,*,code,name,authz):
    entity=LegalEntity.objects.select_for_update().get(pk=entity.pk)
    obj=WorkCategory(org_id=entity.org_id,entity=entity,code=code,code_key=normal(code),name=name,status='active',created_by=user,updated_by=user)
    require(authz,obj,'create_draft')
    if not obj.code_key:raise DomainError('Enter a valid work category code')
    if WorkCategory.objects.filter(entity=entity,code_key=obj.code_key).exists():raise DomainError('Work category code already exists',code='DUPLICATE_WORK_CATEGORY',status=409)
    obj.document_no=next_document_no(entity,'WCAT');changed(obj,user,'create');return obj


@transaction.atomic
def category_update(user,category,version,*,name=None,action=None,reason,authz):
    LegalEntity.objects.select_for_update().get(pk=category.entity_id)
    obj=WorkCategory.objects.select_for_update().get(pk=category.pk);check_version(obj,version);require(authz,obj,'edit_draft')
    if not reason.strip():raise DomainError('Explain the category change')
    if name is not None:obj.name=name
    if action:
        if action not in ('archive','restore'):raise DomainError('Select archive or restore')
        obj.status='archived' if action=='archive' else 'active'
    changed(obj,user,action or 'update',reason);return obj


def validate(obj,publishing=False):
    # Related serializer objects may predate the entity lock; validate current master state.
    obj.category=WorkCategory.objects.get(pk=obj.category_id)
    obj.uom=Uom.objects.select_for_update().get(pk=obj.uom_id)
    if obj.parent_id:obj.parent=WorkItem.objects.select_related('parent').get(pk=obj.parent_id)
    obj.code_key=normal(obj.code)
    if not obj.code_key or not obj.description.strip():raise DomainError('Enter a work code and description')
    if obj.uom.org_id!=obj.org_id or not obj.uom.is_active:raise DomainError('Choose an active UOM in this organisation',code='INVALID_UOM')
    if obj.category.entity_id!=obj.entity_id or obj.category.status!='active':raise DomainError('Choose an active work category in this entity',code='WORK_CATEGORY_INACTIVE')
    if WorkItem.objects.filter(entity_id=obj.entity_id,code_key=obj.code_key).exclude(family=obj.family).exists():raise DomainError('Work code belongs to another catalogue family',code='DUPLICATE_WORK_CODE',status=409)
    if obj.revision and (not obj.revision_reason.strip() or obj.code_key!=obj.supersedes.code_key):raise DomainError('Revisions keep the original code and require a change reason',code='INVALID_WORK_REVISION')
    seen={obj.family};node=obj.parent
    while node:
        if node.entity_id!=obj.entity_id:raise DomainError('Parent belongs to another entity',code='WORK_PARENT_SCOPE')
        if node.family in seen:raise DomainError('Circular work/subwork hierarchy is not allowed',code='WORK_CYCLE')
        if publishing and node.status!='approved':raise DomainError('Publish the parent work before its subwork',code='WORK_PARENT_NOT_APPROVED')
        seen.add(node.family);node=node.parent


@transaction.atomic
def create(user,entity,authz,**data):
    entity=LegalEntity.objects.select_for_update().get(pk=entity.pk)
    obj=WorkItem(org_id=entity.org_id,entity=entity,created_by=user,updated_by=user,**data);require(authz,obj,'create_draft')
    validate(obj);obj.document_no=next_document_no(entity,'WORK');changed(obj,user,'create');return obj


@transaction.atomic
def update(user,work,version,authz,**data):
    LegalEntity.objects.select_for_update().get(pk=work.entity_id)
    obj=WorkItem.objects.select_for_update().get(pk=work.pk);check_version(obj,version);require(authz,obj,'edit_draft')
    if obj.status not in EDITABLE:raise DomainError('Published work changes require a new revision',code='NOT_EDITABLE',status=409)
    if WorkItem.objects.filter(family=obj.family,status__in=['draft','returned','in_review']).exclude(pk=obj.pk).exists():raise DomainError('Another work revision is open',code='OPEN_WORK_REVISION',status=409)
    for k,v in data.items():setattr(obj,k,v)
    validate(obj);changed(obj,user,'update',obj.revision_reason);return obj


@transaction.atomic
def revise(user,work,version,*,reason,authz):
    LegalEntity.objects.select_for_update().get(pk=work.entity_id)
    source=WorkItem.objects.select_for_update().get(pk=work.pk);check_version(source,version);require(authz,source,'create_draft')
    if source.status not in ('approved','archived') or not reason.strip():raise DomainError('Revise the current published/archived entry with a reason',code='INVALID_WORK_REVISION')
    if WorkItem.objects.filter(family=source.family,revision__gt=source.revision,status__in=['approved','archived','superseded']).exists():raise DomainError('Start from the current published work revision',code='INVALID_WORK_REVISION')
    if WorkItem.objects.filter(family=source.family,status__in=['draft','returned','in_review']).exists():raise DomainError('Finish the existing work revision first',code='OPEN_WORK_REVISION',status=409)
    revision=(WorkItem.objects.filter(family=source.family).aggregate(n=Max('revision'))['n'] or 0)+1
    obj=WorkItem(org_id=source.org_id,entity_id=source.entity_id,family=source.family,revision=revision,supersedes=source,
        code=source.code,code_key=source.code_key,description=source.description,uom=source.uom,category=source.category,parent=source.parent,
        revision_reason=reason,created_by=user,updated_by=user,document_no=next_document_no(source.entity,'WORK'))
    changed(obj,user,'revise',reason);return obj


@transaction.atomic
def transition(user,work,action,version,note,authz):
    LegalEntity.objects.select_for_update().get(pk=work.entity_id)
    obj=WorkItem.objects.select_for_update().get(pk=work.pk);check_version(obj,version)
    if action=='submit' and obj.status in EDITABLE:
        require(authz,obj,'submit');validate(obj,True)
        if WorkItem.objects.filter(family=obj.family,status__in=['draft','returned','in_review']).exclude(pk=obj.pk).exists():raise DomainError('Another work revision is open',code='OPEN_WORK_REVISION',status=409)
        engine.submit(obj,user);obj.status='in_review'
    elif action in ('approve','return','reject') and obj.status=='in_review':
        if action=='approve':validate(obj,True)
        outcome=engine.decide(obj,user,action,note,authz=authz)
        if outcome=='approved':
            for old in WorkItem.objects.select_for_update().filter(family=obj.family,status='approved').exclude(pk=obj.pk):old.status='superseded';changed(old,user,'superseded',obj.revision_reason)
            obj.status='approved';obj.approved_at=timezone.now();obj.category_snapshot={'code':obj.category.code,'name':obj.category.name};obj.uom_snapshot={'code':obj.uom.code,'name':obj.uom.name,'decimals':obj.uom.decimals}
        elif outcome in ('returned','rejected'):obj.status=outcome
    elif action=='archive' and obj.status=='approved':
        require(authz,obj,'archive')
        if not note.strip():raise DomainError('Archive reason required')
        obj.status='archived'
    elif action=='cancel' and obj.status in EDITABLE:
        require(authz,obj,'edit_draft')
        if not note.strip():raise DomainError('Cancellation reason required')
        obj.status='cancelled'
    else:raise DomainError('Invalid work transition',code='INVALID_TRANSITION',status=409)
    changed(obj,user,action,note);return obj


@transaction.atomic
def copy_to_wbs(user,work,version,*,project,code,quantity=None,parent=None,authz):
    project=Project.objects.select_for_update().get(pk=project.pk)
    LegalEntity.objects.select_for_update().get(pk=work.entity_id)
    obj=WorkItem.objects.select_for_update().get(pk=work.pk);check_version(obj,version);require(authz,obj,'view')
    if not authz.check('wbs','create_draft',entity_id=project.entity_id,project_id=project.pk).allowed or not authz.check('project_work_binding','view',entity_id=project.entity_id,project_id=project.pk,owner_id=user.pk).allowed:raise Forbidden('Your role cannot create and review work copies in this project')
    if obj.entity_id!=project.entity_id or project.status=='closed':raise DomainError('Choose an open project of the catalogue entity',code='WORK_PROJECT_SCOPE')
    if obj.status!='approved' or obj.category.status!='active':raise DomainError('Archived/superseded work cannot be selected for new work',code='WORK_NOT_SELECTABLE')
    if not code.strip() or WbsNode.objects.filter(project=project,code__iexact=code.strip()).exists():raise DomainError('Project WBS code already exists or is blank',code='DUPLICATE_WBS_CODE',status=409)
    if parent and (parent.project_id!=project.pk or not parent.is_active):raise DomainError('Choose an active parent in this project',code='WORK_PROJECT_SCOPE')
    node=WbsNode(project=project,parent=parent,code=code.strip(),name=obj.description[:200],uom=obj.uom,quantity=quantity)
    try:node.full_clean()
    except ValidationError as exc:raise DomainError('Invalid WBS node',field_errors=exc.message_dict)
    node.save();binding=WbsWorkBinding.objects.create(wbs=node,work=obj,snapshot=work_snapshot(obj),created_by=user)
    audit('work_catalogue.copied_to_wbs',obj,actor=user,data={'projectId':str(project.pk),'wbsId':str(node.pk),'bindingId':str(binding.pk),'workSnapshot':binding.snapshot})
    emit('wbs.work_copied',f'wbs-work-copy:{binding.pk}',{'id':str(node.pk),'projectId':str(project.pk),'workId':str(obj.pk)})
    return binding
