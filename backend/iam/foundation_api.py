"""Administrator configuration for foundation masters; all writes are scoped and audited."""
import re
from decimal import Decimal
from django.db import transaction
from django.db.models import Max, Q
from django.http import Http404
from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.response import Response
from core.api.idempotency import idempotent
from core.models import LegalEntity, Project, Site, NumberingRule, NumberSequence, AuditEvent
from core.services import DomainError, Forbidden, check_version, audit, emit, fiscal_year
from masters.models import Uom, ItemCategory, Item, UomConversion, Warehouse, Bin, Account
from projects.models import WbsNode
from qr.models import QrAlias
from workflow.models import ApprovalTemplate, ApprovalStage, WorkflowInstance
from iam.models import Role, RoleGrant
from .settings_api import SettingsViewSet

MODELS = {'items':Item,'uoms':Uom,'categories':ItemCategory,'conversions':UomConversion,'warehouses':Warehouse,'bins':Bin,'wbs':WbsNode,'accounts':Account,'numbering':NumberingRule,'approvals':ApprovalTemplate,'qr':QrAlias}
FIELDS = {
 'items':['code','name','category','base_uom','hsn_code','lot_tracked','is_active'],
 'uoms':['code','name','decimals','is_active'], 'categories':['code','name','is_active'],
 'conversions':['item','from_uom','to_uom','factor','is_active'],
 'warehouses':['entity','project','site','code','name','status'], 'bins':['warehouse','code','is_active'],
 'wbs':['project','parent','code','name','uom','quantity','is_active'],
 'accounts':['entity','code','name','account_type','parent','is_active'],
 'numbering':['entity','doc_type','prefix','padding','is_active'],
 'approvals':['doc_type','name','is_active'], 'qr':['site','profile','label','active']}

class StageIn(serializers.Serializer):
    sequence = serializers.IntegerField(min_value=1, max_value=100)
    name = serializers.CharField(max_length=80)
    roles = serializers.ListField(child=serializers.CharField(), allow_empty=False)
    action = serializers.ChoiceField(choices=['review','approve'])
    min_amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0"), allow_null=True, required=False)
    max_amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0"), allow_null=True, required=False)
    sla_hours = serializers.IntegerField(min_value=1, max_value=8760)
    separation_of_duties = serializers.BooleanField(default=True)

class FoundationViewSet(viewsets.ViewSet):
    def initial(self, request, *args, **kwargs):
        super().initial(request,*args,**kwargs)
        self.kind=kwargs['kind']
        if self.kind not in MODELS: raise Http404
        access=SettingsViewSet(); access.request=request; access.setup_access('organisation')
        self.entities=access.entities; self.super_admin=access.super_admin

    @property
    def corporate(self): return self.kind in {'items','uoms','categories','conversions','approvals','qr'}

    def writable(self):
        if self.corporate and not self.super_admin: raise Forbidden('Corporate administrator permission is required.')

    def qs(self):
        k=self.kind; model=MODELS[k]
        if k=='bins': return model.objects.filter(warehouse__org=self.request.user.org,warehouse__entity_id__in=self.entities)
        if k=='conversions': return model.objects.filter(from_uom__org=self.request.user.org,to_uom__org=self.request.user.org).filter(Q(item__isnull=True)|Q(item__org=self.request.user.org))
        if k=='wbs': return model.objects.filter(project__org=self.request.user.org,project__entity_id__in=self.entities)
        q=model.objects.filter(org=self.request.user.org)
        if k in {'warehouses','accounts','numbering'}: q=q.filter(entity_id__in=self.entities)
        if k=='qr':q=q.filter(Q(site__isnull=True)|Q(site__project__entity_id__in=self.entities))
        return q.order_by('pk')

    def obj(self,pk,lock=False):
        q=self.qs()
        if lock and self.kind=='bins':
            scoped=q.filter(pk=pk).first()
            if scoped:Warehouse.objects.select_for_update().get(pk=scoped.warehouse_id)
        if lock:q=q.select_for_update(of=("self",))  # lock only this table; QR scope uses an outer join
        try: obj=q.filter(pk=pk).first()
        except (ValueError,ValidationError): raise Http404
        if not obj: raise Http404
        return obj

    def out(self,obj):
        result={'id':str(obj.pk),'version':getattr(obj,'revision',obj.version),'permissions':{'edit':self.super_admin or not self.corporate,'delete':self.super_admin or not self.corporate}}
        for f in FIELDS[self.kind]:
            value=getattr(obj, f+'_id') if obj._meta.get_field(f).is_relation else getattr(obj,f)
            result[f]=str(value) if value is not None and not isinstance(value,(str,int,bool)) else value
        if self.kind=='approvals':
            latest=not ApprovalTemplate.objects.filter(org=obj.org,doc_type=obj.doc_type,version__gt=obj.version).exists()
            result['permissions']['edit'] &= latest
            result['permissions']['delete'] &= latest and obj.is_active
            result['templateVersion']=obj.version
            result['stages']=list(obj.stages.values('sequence','name','roles','action','min_amount','max_amount','sla_hours','separation_of_duties'))
            for stage in result['stages']:
                for f in ['min_amount','max_amount']:
                    if stage[f] is not None:stage[f]=str(stage[f])
        if self.kind=='qr':
            result.update(code=obj.code,url=obj.url(),revoked=bool(obj.revoked_at))
            result['permissions']['edit'] &= not bool(obj.revoked_at)
            result['permissions']['delete'] &= not bool(obj.revoked_at)
        if self.kind=='numbering':
            fy=fiscal_year(timezone.localdate(),obj.org.financial_year_start_month)
            seq=NumberSequence.objects.filter(entity=obj.entity,doc_type=obj.doc_type,fiscal_year=fy).first()
            result.update(financialYear=fy,lastIssued=seq.last_value if seq else 0,preview=f'{obj.prefix}/{obj.entity.code}/{fy}/{(seq.last_value+1 if seq else 1):0{obj.padding}d}')
        return result

    def serializer(self,data,obj=None):
        k=self.kind; fields=FIELDS[k]
        class Input(serializers.ModelSerializer):
            class Meta:
                model=MODELS[k]; fields=FIELDS[k]; validators=[]
        s=Input(data={f:v for f,v in data.items() if f in fields},partial=obj is not None)
        # Relationship validation below is explicit and organisation-scoped.
        for f in s.fields.values():
            if hasattr(f,'queryset') and f.queryset is not None:
                model=f.queryset.model
                if model in {Site}:f.queryset=model.objects.filter(project__org=self.request.user.org,project__entity_id__in=self.entities)
                elif model in {WbsNode}:f.queryset=model.objects.filter(project__org=self.request.user.org,project__entity_id__in=self.entities)
                elif model in {Warehouse,Account}:f.queryset=model.objects.filter(org=self.request.user.org,entity_id__in=self.entities)
                elif model in {Project,LegalEntity}:f.queryset=model.objects.filter(org=self.request.user.org,**({'entity_id__in':self.entities} if model==Project else {'pk__in':self.entities}))
                elif hasattr(model,'org'):f.queryset=model.objects.filter(org=self.request.user.org)
        s.is_valid(raise_exception=True);d=s.validated_data
        for field,value in d.items():
            if hasattr(value,'_meta') and (getattr(value,'is_active',True) is False or getattr(value,'status','active')=='closed'):
                if obj is None or getattr(obj,field+'_id',None)!=value.pk:raise DomainError('Choose an active record.',field_errors={field:['Inactive record']})
        def val(f):return d.get(f,getattr(obj,f,None))
        for f in ['code','doc_type','prefix']:
            if f in d:
                d[f]=d[f].strip().upper()
                if not re.fullmatch(r'[A-Z0-9][A-Z0-9_.-]*',d[f]):raise DomainError('Use letters, numbers, dots, underscores or hyphens.',field_errors={f:['Invalid code']})
        if k in {'items','categories','uoms'} and 'code' in d:
            if MODELS[k].objects.filter(org=self.request.user.org,code=d['code']).exclude(pk=obj.pk if obj else None).exists():raise DomainError('Code already exists.',code='DUPLICATE_CODE',status=409)
        if k=='uoms' and val('decimals') not in range(7):raise DomainError('Decimal precision must be between 0 and 6.',field_errors={'decimals':['Use 0–6']})
        if k=='conversions':
            if val('from_uom')==val('to_uom') or val('factor')<=0:raise DomainError('Choose different units and a positive conversion factor.')
            if UomConversion.objects.filter(item=val('item'),from_uom=val('from_uom'),to_uom=val('to_uom'),is_active=True).exclude(pk=obj.pk if obj else None).exists() and val('is_active') is not False:raise DomainError('An active conversion already exists.',status=409)
        if obj and (k=='warehouses' and val('status')=='closed' or k=='bins' and val('is_active') is False):
            from procurement.stock import has_live_stock
            if has_live_stock(warehouse_id=obj.pk if k=='warehouses' else None, bin_id=obj.pk if k=='bins' else None):
                raise DomainError('Live stock / reservations prevent closing this location.',code='LIVE_STOCK',status=409)
        if k=='warehouses':
            if val('project') and val('project').entity_id!=val('entity').pk:raise DomainError('Project must belong to the selected entity.',field_errors={'project':['Entity mismatch']})
            if val('site') and (not val('project') or val('site').project_id!=val('project').pk):raise DomainError('Site must belong to the selected project.',field_errors={'site':['Project mismatch']})
        if k in {'accounts','wbs'}:
            parent=val('parent');seen={obj.pk} if obj else set()
            while parent:
                if parent.pk in seen:raise DomainError('A parent cycle is not allowed.',field_errors={'parent':['Hierarchy cycle']})
                seen.add(parent.pk)
                if k=='accounts' and (parent.entity_id!=val('entity').pk or parent.account_type!=val('account_type')):raise DomainError('Parent account must share the entity and account type.')
                if k=='wbs' and parent.project_id!=val('project').pk:raise DomainError('Parent WBS must share the project.')
                parent=parent.parent
            if k=='wbs' and val('quantity') is not None and val('quantity')<0:raise DomainError('Quantity cannot be negative.')
        if k=='numbering':
            if not 3<=val('padding')<=10:raise DomainError('Number width must be 3–10 digits.',field_errors={'padding':['Use 3–10']})
            if obj and (val('entity').pk!=obj.entity_id or val('doc_type')!=obj.doc_type):raise DomainError('Entity and document type cannot be changed.')
        if obj and k in {'warehouses','accounts','wbs','bins'}:
            owner={'warehouses':'entity','accounts':'entity','wbs':'project','bins':'warehouse'}[k]
            if owner in d and d[owner].pk!=getattr(obj,owner+'_id'):raise DomainError('The owning scope cannot be changed.')
        if k=='qr':
            if val('profile')!='default':raise DomainError('Choose the supported default routing profile.')
            if obj and obj.revoked_at and val('active'):raise DomainError('Revoked QR codes cannot be reactivated. Create a replacement.',status=409)
        return d

    def stages(self,raw):
        s=StageIn(data=raw,many=True);s.is_valid(raise_exception=True)
        if not s.validated_data:raise DomainError('Add at least one approval stage.',field_errors={'stages':['Required']})
        for stage in s.validated_data:
            if stage.get('min_amount') is not None and stage.get('max_amount') is not None and stage['min_amount']>stage['max_amount']:raise DomainError('Minimum amount exceeds maximum amount.')
            for role in stage['roles']:
                if not Role.objects.filter(pk=role,is_external=False).exists() or not RoleGrant.objects.filter(role_id=role,resource='material_request',action=stage['action']).exists():raise DomainError('Each selected role needs the stage action grant for material requests.',field_errors={'stages':['Invalid role or action']})
        return s.validated_data

    def log(self,obj,action,reason=''):
        audit('settings.'+self.kind+'.'+action,obj,actor=self.request.user,reason=reason,org_id=self.request.user.org_id)
        emit('settings.changed',f'foundation:{self.kind}:{obj.pk}:{getattr(obj,"revision",obj.version)}',{'kind':self.kind,'id':str(obj.pk)})

    def list(self,request,kind):
        return Response({'items':[self.out(x) for x in self.qs()],'nextCursor':None,'permissions':{'create':self.super_admin or not self.corporate}})

    def retrieve(self,request,kind,pk):return Response(self.out(self.obj(pk)))

    @idempotent
    def create(self,request,kind):
        self.writable()
        if not request.headers.get('Idempotency-Key'):raise DomainError('Idempotency-Key is required.')
        return self.save(request)

    def partial_update(self,request,kind,pk):
        self.writable()
        return self.save(request,pk)

    @transaction.atomic
    def save(self,request,pk=None):
        obj=self.obj(pk,True) if pk else None;k=self.kind
        raw=dict(request.data);expected=raw.pop('expectedVersion',None);stages=raw.pop('stages',None)
        unknown=set(raw)-set(FIELDS[k])
        if unknown:raise DomainError('Unsupported fields.',field_errors={f:['Not editable'] for f in unknown})
        if obj:
            if k=='approvals':
                if expected is None or str(expected)!=str(obj.revision):raise DomainError('Approval template changed. Reload and review.',code='STALE_VERSION',status=409)
            else:check_version(obj,expected)
        d=self.serializer(raw,obj)
        if k=='approvals':
            if d.get('doc_type',obj.doc_type if obj else None)!='MR':raise DomainError('Material Request is the supported workflow document type.')
            if obj and d.get('doc_type',obj.doc_type)!=obj.doc_type:raise DomainError('Document type cannot be changed.')
            if stages is None and not obj:raise DomainError('Approval stages are required.')
            stage_data=self.stages(stages) if stages is not None else list(obj.stages.values('sequence','name','roles','action','min_amount','max_amount','sla_hours','separation_of_duties'))
            # Serialise version allocation on the organisation; existing materialised routes remain immutable.
            from core.models import Organisation
            Organisation.objects.select_for_update().get(pk=request.user.org_id)
            doc_type=d.get('doc_type',obj.doc_type if obj else 'MR')
            version=(ApprovalTemplate.objects.filter(org=request.user.org,doc_type=doc_type).aggregate(n=Max('version'))['n'] or 0)+1
            if obj:
                if ApprovalTemplate.objects.filter(org=request.user.org,doc_type=doc_type,version__gt=obj.version).exists():raise DomainError('Edit the latest workflow revision.',status=409)
                merged={f:getattr(obj,f) for f in FIELDS[k]};merged.update(d);d=merged
                obj.revision+=1;obj.save(update_fields=['revision'])
            if d.get('is_active',True):ApprovalTemplate.objects.filter(org=request.user.org,doc_type=doc_type,is_active=True).update(is_active=False)
            result=ApprovalTemplate.objects.create(org=request.user.org,version=version,**d)
            for stage in stage_data:ApprovalStage.objects.create(template=result,**stage)
        else:
            if obj:
                for f,v in d.items():setattr(obj,f,v)
                obj.version+=1;obj.full_clean();obj.save();result=obj
            else:
                if k not in {'bins','wbs','conversions'}:d['org']=request.user.org
                result=MODELS[k](**d);result.full_clean();result.save()
        self.log(result,'update' if pk else 'create')
        return Response(self.out(result),status=200 if pk else 201)

    @transaction.atomic
    def destroy(self,request,kind,pk):
        self.writable();obj=self.obj(pk,True);raw=request.data
        if kind=='approvals':
            if str(raw.get('expectedVersion'))!=str(obj.revision):raise DomainError('Reload the workflow before changing it.',code='STALE_VERSION',status=409)
        else:check_version(obj,raw.get('expectedVersion'))
        reason=str(raw.get('reason','')).strip()
        if not reason:raise DomainError('Enter a reason.',field_errors={'reason':['Required']})
        if kind in {'warehouses','bins'}:
            from procurement.stock import has_live_stock
            if has_live_stock(warehouse_id=obj.pk if kind=='warehouses' else None,bin_id=obj.pk if kind=='bins' else None):
                raise DomainError('Live stock prevents archiving this location.',code='LIVE_STOCK',status=409)
        if kind=='warehouses' and obj.bins.filter(is_active=True).exists():raise DomainError('Deactivate active bins before closing the warehouse.',status=409)
        if kind in {'accounts','wbs'} and MODELS[kind].objects.filter(parent=obj,is_active=True).exists():raise DomainError('Deactivate or move active child records first.',status=409)
        if kind=='qr':obj.active=False;obj.revoked_at=timezone.now()
        elif kind=='warehouses':obj.status='closed'
        elif kind=='approvals':obj.is_active=False
        else:obj.is_active=False
        field='revision' if kind=='approvals' else 'version';setattr(obj,field,getattr(obj,field)+1);obj.save()
        self.log(obj,'deactivate',reason)
        return Response(self.out(obj))

    def history(self,request,kind,pk):
        obj=self.obj(pk)
        events=AuditEvent.objects.filter(object_type=obj._meta.label_lower,object_id=str(obj.pk)).order_by('-at')[:50]
        return Response({'items':[{'action':e.action,'at':e.at,'reason':e.reason,'actor':str(e.actor_id or ''),'version':e.object_version} for e in events]})
