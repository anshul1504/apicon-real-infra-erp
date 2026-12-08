"""Entity work/subwork masters with separately authorised project-WBS snapshot copies."""
from decimal import Decimal
from django.db import transaction
from django.http import Http404
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from core.models import LegalEntity,Project
from core.services import DomainError
from masters.models import Uom
from procurement.purchase_return_api import page
from workflow import engine
from .models import WorkCategory,WorkItem,WbsNode,WbsWorkBinding
from . import work_catalogue as svc


class CategoryIn(serializers.Serializer):
    entityId=serializers.PrimaryKeyRelatedField(source='entity',queryset=LegalEntity.objects.all())
    code=serializers.CharField(max_length=40)
    name=serializers.CharField(max_length=200)


class WorkIn(serializers.Serializer):
    entityId=serializers.PrimaryKeyRelatedField(source='entity',queryset=LegalEntity.objects.all())
    code=serializers.CharField(max_length=40)
    description=serializers.CharField(max_length=10000)
    uomId=serializers.PrimaryKeyRelatedField(source='uom',queryset=Uom.objects.all())
    categoryId=serializers.PrimaryKeyRelatedField(source='category',queryset=WorkCategory.objects.all())
    parentId=serializers.PrimaryKeyRelatedField(source='parent',queryset=WorkItem.objects.all(),required=False,allow_null=True)
    revisionReason=serializers.CharField(source='revision_reason',max_length=1000,required=False,allow_blank=True)


class Decision(serializers.Serializer):
    expectedVersion=serializers.IntegerField(min_value=1)
    action=serializers.ChoiceField(choices=['submit','approve','return','reject','cancel','archive'])
    note=serializers.CharField(max_length=1000,required=False,allow_blank=True,default='')


class RevisionIn(serializers.Serializer):
    expectedVersion=serializers.IntegerField(min_value=1)
    reason=serializers.CharField(max_length=1000)


def bindings(authz):
    return WbsWorkBinding.objects.filter(authz.scope_q('project_work_binding','view',entity_field='wbs__project__entity_id',project_field='wbs__project_id',site_field='',owner_field='created_by_id')).select_related('wbs__project','work')


def binding_out(b):
    return {'id':str(b.pk),'wbsId':str(b.wbs_id),'projectId':str(b.wbs.project_id),'project':b.wbs.project.code,'code':b.wbs.code,
        'name':b.wbs.name,'quantity':f'{b.wbs.quantity.normalize():f}' if b.wbs.quantity is not None else None,'snapshot':b.snapshot,'at':b.at}


def row(obj,authz,detail=True):
    edit=obj.status in svc.EDITABLE and authz.can(obj.RESOURCE,'edit_draft',obj).allowed
    acts=['submit','cancel'] if edit else []
    if obj.status=='in_review' and engine.eligible_task(obj,authz.user,authz)[0]:acts+=['approve','return','reject']
    if obj.status=='approved' and authz.can(obj.RESOURCE,'archive',obj).allowed:acts+=['archive']
    out={'id':str(obj.pk),'documentNo':obj.document_no,'entityId':str(obj.entity_id),'status':obj.status,'version':obj.version,'family':str(obj.family),'revision':obj.revision,
        'code':obj.code,'description':obj.description,'uomId':str(obj.uom_id),'uom':obj.uom_snapshot.get('code',obj.uom.code),'categoryId':str(obj.category_id),
        'category':obj.category_snapshot or {'code':obj.category.code,'name':obj.category.name},'categoryActive':obj.category.status=='active',
        'parentId':str(obj.parent_id) if obj.parent_id else None,'parentCode':obj.parent.code if obj.parent_id else None,
        'revisionReason':obj.revision_reason,'approvedAt':obj.approved_at,'createdAt':obj.created_at,'permittedTransitions':acts,
        'permissions':{'edit':edit,'revise':obj.status in ('approved','archived') and authz.can(obj.RESOURCE,'create_draft',obj).allowed}}
    if detail:
        out['permissions']['revise']=out['permissions']['revise'] and not WorkItem.objects.filter(family=obj.family,status__in=['draft','returned','in_review']).exists() and not WorkItem.objects.filter(family=obj.family,revision__gt=obj.revision,status__in=['approved','archived','superseded']).exists()
        out['approvals']=engine.history(obj);out['projectCopies']=[binding_out(b) for b in bindings(authz).filter(work=obj)]
        out['history']=[{'id':str(w.pk),'revision':w.revision,'documentNo':w.document_no,'status':w.status,'approvedAt':w.approved_at} for w in WorkItem.objects.filter(authz.scope_q('work_catalogue','view'),family=obj.family).order_by('revision')]
    return out


def category_out(o,authz):
    return {'id':str(o.pk),'documentNo':o.document_no,'entityId':str(o.entity_id),'code':o.code,'name':o.name,'status':o.status,'version':o.version,
        'permissions':{'edit':authz.can(o.RESOURCE,'edit_draft',o).allowed},'permittedTransitions':[]}


class CategoryViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    resource='work_category';project_field=''
    def _get(self,pk):return self.get_object_or_404(WorkCategory.objects.all(),pk)
    def list(self,request):return page(self.scope_filter(WorkCategory.objects.all()),request,lambda o:category_out(o,self.authz))
    def retrieve(self,request,pk=None):return Response(category_out(self._get(pk),self.authz))
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=CategoryIn(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        obj=svc.category_create(request.user,d.pop('entity'),authz=self.authz,**d);return Response(category_out(obj,self.authz),status=201)
    def partial_update(self,request,pk=None):
        class In(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            name=serializers.CharField(max_length=200,required=False)
            action=serializers.ChoiceField(choices=['archive','restore'],required=False)
            reason=serializers.CharField(max_length=1000)
        s=In(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        obj=svc.category_update(request.user,self._get(pk),d.pop('expectedVersion'),authz=self.authz,**d);return Response(category_out(obj,self.authz))


class WorkViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    resource='work_catalogue';project_field=''
    def qs(self):return WorkItem.objects.select_related('uom','category','parent')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):return page(self.scope_filter(self.qs()),request,lambda o:row(o,self.authz,False))
    def retrieve(self,request,pk=None):return Response(row(self._get(pk),self.authz))
    @transaction.atomic
    def create(self,request):
        r=self._create(request);self._get(r.data['id']);return r
    @idempotent
    def _create(self,request):
        s=WorkIn(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        obj=svc.create(request.user,d.pop('entity'),self.authz,**d);return Response(row(obj,self.authz),status=201)
    def partial_update(self,request,pk=None):
        class Patch(WorkIn):expectedVersion=serializers.IntegerField(min_value=1)
        s=Patch(data=request.data,partial=True);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        if 'expectedVersion' not in d:raise DomainError('expectedVersion is required')
        obj=self._get(pk)
        if 'entity' in d and d.pop('entity').pk!=obj.entity_id:raise DomainError('Catalogue entity is fixed')
        return Response(row(svc.update(request.user,obj,d.pop('expectedVersion'),self.authz,**d),self.authz))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        s=Decision(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        return Response(row(svc.transition(request.user,self._get(pk),d['action'],d['expectedVersion'],d['note'],self.authz),self.authz))
    @action(detail=True,methods=['post'])
    @transaction.atomic
    def revise(self,request,pk=None):
        self._get(pk);r=self._revise(request,pk);self._get(r.data['id']);return r
    @idempotent
    def _revise(self,request,pk=None):
        s=RevisionIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        return Response(row(svc.revise(request.user,self._get(pk),d['expectedVersion'],reason=d['reason'],authz=self.authz),self.authz),status=201)
    @action(detail=True,methods=['post'],url_path='copy-to-wbs')
    @transaction.atomic
    def copy_to_wbs(self,request,pk=None):
        self._get(pk);r=self._copy(request,pk)
        if not bindings(self.authz).filter(pk=r.data['id']).exists():raise Http404
        return r
    @idempotent
    def _copy(self,request,pk=None):
        class In(serializers.Serializer):
            expectedVersion=serializers.IntegerField(min_value=1)
            projectId=serializers.PrimaryKeyRelatedField(source='project',queryset=Project.objects.all())
            parentId=serializers.PrimaryKeyRelatedField(source='parent',queryset=WbsNode.objects.all(),required=False,allow_null=True)
            code=serializers.CharField(max_length=40)
            quantity=serializers.DecimalField(max_digits=18,decimal_places=3,min_value=Decimal('0'),required=False,allow_null=True)
        s=In(data=request.data);s.is_valid(raise_exception=True);d=dict(s.validated_data)
        b=svc.copy_to_wbs(request.user,self._get(pk),d.pop('expectedVersion'),authz=self.authz,**d);return Response(binding_out(b),status=201)
    @action(detail=False,methods=['get'])
    def sources(self,request):
        entities=[e for e in LegalEntity.objects.filter(org=request.user.org,is_active=True) if self.authz.check(self.resource,'view',entity_id=e.pk).allowed]
        ids=[e.pk for e in entities]
        if request.query_params.get('entity'):ids=[i for i in ids if str(i)==request.query_params['entity']]
        projects=[p for p in Project.objects.filter(entity_id__in=ids).exclude(status='closed') if self.authz.check('wbs','create_draft',entity_id=p.entity_id,project_id=p.pk).allowed and self.authz.check('project_work_binding','view',entity_id=p.entity_id,project_id=p.pk,owner_id=request.user.pk).allowed]
        return Response({'entities':[{'id':str(e.pk),'name':e.name,'code':e.code,'canCreate':self.authz.check(self.resource,'create_draft',entity_id=e.pk).allowed} for e in entities],
            'categories':[category_out(c,self.authz) for c in WorkCategory.objects.filter(entity_id__in=ids,status='active')],
            'uoms':[{'id':str(u.pk),'code':u.code,'name':u.name} for u in Uom.objects.filter(org=request.user.org,is_active=True)] if ids else [],
            'parents':[{'id':str(w.pk),'entityId':str(w.entity_id),'code':w.code,'description':w.description,'revision':w.revision} for w in WorkItem.objects.filter(entity_id__in=ids,status='approved',category__status='active')],
            'projects':[{'id':str(p.pk),'entityId':str(p.entity_id),'code':p.code,'name':p.name} for p in projects],
            'wbsParents':[{'id':str(w.pk),'projectId':str(w.project_id),'code':w.code,'name':w.name} for w in WbsNode.objects.filter(project__in=projects,is_active=True)]})
