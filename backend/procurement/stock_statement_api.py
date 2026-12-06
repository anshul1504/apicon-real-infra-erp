"""Saved PR-14 statements, cursor rows, immutable transaction drill-down and matching CSV exports."""
import csv
import io
import uuid
from django.apps import apps
from django.core import signing
from django.db.models import Exists,OuterRef
from django.http import Http404,StreamingHttpResponse
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.idempotency import idempotent
from core.api.scoped import ScopedViewSetMixin
from core.models import IdempotencyRecord
from core.services import DomainError,audit
from core.models import Project,Site
from masters.models import Warehouse,Item
from .models import StockStatement,StockStatementRow,StockLot
from .purchase_return_api import page
from . import stock_statements as svc


class GenerateIn(serializers.Serializer):
    projectId=serializers.PrimaryKeyRelatedField(source='project',queryset=Project.objects.select_related('entity__org'))
    siteId=serializers.PrimaryKeyRelatedField(source='site',queryset=Site.objects.all(),required=False,allow_null=True)
    fromDate=serializers.DateField(source='from_date')
    asOfDate=serializers.DateField(source='as_of_date')
    warehouseId=serializers.PrimaryKeyRelatedField(source='warehouse',queryset=Warehouse.objects.all(),required=False,allow_null=True)
    itemId=serializers.PrimaryKeyRelatedField(source='item',queryset=Item.objects.all(),required=False,allow_null=True)
    lotId=serializers.PrimaryKeyRelatedField(source='lot',queryset=StockLot.objects.all(),required=False,allow_null=True)
    batch=serializers.CharField(required=False,allow_blank=True,max_length=100)
    heat=serializers.CharField(required=False,allow_blank=True,max_length=100)
    condition=serializers.ChoiceField(choices=['','accepted','quarantine','rejected','hold','in_transit'],required=False)
    includeZero=serializers.BooleanField(source='include_zero',required=False)


def header(obj,authz):
    f=obj.summary['filters']
    return {'id':str(obj.pk),'documentNo':obj.document_no,'status':obj.status,'version':obj.version,
        'entityId':str(obj.entity_id),'projectId':str(obj.project_id),'siteId':str(obj.site_id) if obj.site_id else None,
        'entityName':f['entityName'],'projectCode':f['projectCode'],'siteCode':f['siteCode'],
        'fromDate':obj.from_date.isoformat(),'asOfDate':obj.as_of_date.isoformat(),'cutoffAt':obj.cutoff_at.isoformat(),
        'warehouse':f['warehouse'],'item':f['item'],'lotNo':f.get('lotNo'),'batch':f.get('batch',''),'heat':f.get('heat',''),'condition':obj.condition,'includeZero':obj.include_zero,
        'generatedAt':obj.generated_at.isoformat(),'createdBy':f['createdBy'],'rowCount':obj.row_count,'movementCount':obj.movement_count,
        'summary':obj.summary,'fingerprint':obj.fingerprint,
        'reservationHistoryFrom':obj.reservation_history_from.isoformat() if obj.reservation_history_from else None,
        'permissions':{'export':svc.can_read(authz,obj,'export')},'permittedTransitions':[]}


def row_page(qs,request,salt,output):
    try:limit=int(request.query_params.get('limit',100))
    except ValueError:raise DomainError('Page size must be an integer')
    if not 1<=limit<=100:raise DomainError('Page size must be between 1 and 100')
    cursor=request.query_params.get('cursor')
    if cursor:
        try:
            pos=signing.loads(cursor,salt=salt)
            if type(pos) is not int or pos<0:raise ValueError()
        except (signing.BadSignature,ValueError,TypeError):raise DomainError('Invalid snapshot cursor',code='INVALID_CURSOR')
        qs=qs.filter(position__gt=pos)
    rows=list(qs.order_by('position')[:limit+1]);more=len(rows)>limit;rows=rows[:limit]
    return Response({'items':[output(r) for r in rows],'nextCursor':signing.dumps(rows[-1].position,salt=salt) if more else None})


def movement_row(row,authz):
    d={**row.data,'id':str(row.pk),'rowId':str(row.row_id),'sourceLink':None}
    source_path=d.pop('sourcePath',None)
    if d['sourceType'] and d['sourceId']:
        model=apps.get_model(d['sourceType']);obj=model.objects.filter(pk=d['sourceId']).first()
        if obj and authz.can(d['sourceResource'],'view',obj).allowed:d['sourceLink']=source_path
    return d


def csv_text(value):
    value='' if value is None else str(value)
    return "'"+value if value.lstrip().startswith(('=','+','-','@')) else value


class StockStatementViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    resource='stock_statement'
    def _get(self,pk,permission='view'):
        obj=self.get_object_or_404(StockStatement.objects.filter(status='posted'),pk)
        if not svc.can_read(self.authz,obj,permission):raise Http404
        return obj
    def list(self,request):
        qs=self.scope_filter(StockStatement.objects.filter(status='posted'))
        # A saved cross-site statement is shared only when every frozen row is still authorised.
        blocked=StockStatementRow.objects.filter(statement_id=OuterRef('pk')).exclude(self.authz.scope_q(self.resource,entity_field='statement__entity_id',project_field='statement__project_id',site_field='site_id',owner_field='statement__created_by_id'))
        qs=qs.annotate(blocked_rows=Exists(blocked)).filter(blocked_rows=False)
        return page(qs,request,lambda obj:header(obj,self.authz))
    def retrieve(self,request,pk=None):return Response(header(self._get(pk),self.authz))
    @svc.snapshot_transaction
    def create(self,request):
        key=request.headers.get('Idempotency-Key')
        if key:
            old=IdempotencyRecord.objects.filter(user=request.user,key=key).first()
            if old and old.response_body and old.response_body.get('id'):self._get(old.response_body['id'])
        response=self._create(request)
        if response.status_code<300:
            return Response(header(self._get(response.data['id']),self.authz),status=response.status_code)
        return response
    @idempotent
    def _create(self,request):
        s=GenerateIn(data=request.data);s.is_valid(raise_exception=True)
        obj=svc.generate(request.user,authz=self.authz,**s.validated_data)
        return Response(header(obj,self.authz),status=201)
    @action(detail=True,methods=['get'])
    def rows(self,request,pk=None):
        obj=self._get(pk)
        def output(r):
            d={**r.data,'id':str(r.pk),'lotLink':None}
            lot=StockLot.objects.filter(pk=d['lotId']).first()
            if lot and self.authz.can('stock_lot','view',lot).allowed:d['lotLink']='/procurement/warehousing/lots/'+d['lotId']
            return d
        return row_page(obj.rows.all(),request,'stock-statement-rows:'+str(obj.pk),output)
    @action(detail=True,methods=['get'])
    def movements(self,request,pk=None):
        obj=self._get(pk);qs=obj.movements.select_related('row')
        if request.query_params.get('row'):
            try:row_id=uuid.UUID(request.query_params['row'])
            except (ValueError,TypeError):raise DomainError('Invalid statement row')
            if not obj.rows.filter(pk=row_id).exists():raise Http404
            qs=qs.filter(row_id=row_id)
        ledger=request.query_params.get('ledger')
        if ledger:
            if ledger not in ('stock','transit','reservation'):raise DomainError('Invalid movement ledger')
            qs=qs.filter(data__ledger=ledger)
        return row_page(qs,request,'stock-statement-movements:'+str(obj.pk)+':'+request.query_params.get('row','')+':'+(ledger or ''),lambda r:movement_row(r,self.authz))
    @action(detail=True,methods=['get'])
    def export(self,request,pk=None):
        obj=self._get(pk,'export');kind=request.query_params.get('kind','balances')
        if kind not in ('balances','movements'):raise DomainError('Choose balance rows or movements')
        meta={'statementNo':obj.document_no,'fromDate':obj.from_date.isoformat(),'asOfDate':obj.as_of_date.isoformat(),'cutoffAt':obj.cutoff_at.isoformat(),'fingerprint':obj.fingerprint}
        numeric={'openingQty','inwardQty','outwardQty','closingQty','openingValue','inwardValue','outwardValue','closingValue','reservedQty','availableQty','inTransitOutQty','inTransitInQty','inTransitValue','qty','unitCost','value'}
        fields=['rowId','kind','warehouse','bin','itemCode','item','batch','heat','uom','condition','openingQty','inwardQty','outwardQty','closingQty','openingValue','inwardValue','outwardValue','closingValue','reservedQty','availableQty','reservationKnown','inTransitOutQty','inTransitInQty','inTransitValue','valuationResidual'] if kind=='balances' else ['rowId','eventId','ledger','phase','at','qty','unitCost','value','sourceNo','sourceKey','actor']
        def content():
            buf=io.StringIO();writer=csv.writer(buf);writer.writerow([*meta,*fields]);yield '\ufeff'+buf.getvalue();buf.seek(0);buf.truncate(0)
            qs=obj.rows.all() if kind=='balances' else obj.movements.all()
            for r in qs.order_by('position').iterator(chunk_size=1000):
                data={**r.data,'rowId':str(r.pk) if kind=='balances' else str(r.row_id)}
                writer.writerow([csv_text(v) for v in meta.values()]+[(data.get(f) if data.get(f) is not None else '') if f in numeric else csv_text(data.get(f)) for f in fields]);yield buf.getvalue();buf.seek(0);buf.truncate(0)
        audit('stock_statement.exported',obj,actor=request.user,data={'kind':kind,'fingerprint':obj.fingerprint})
        response=StreamingHttpResponse(content(),content_type='text/csv; charset=utf-8')
        response['Content-Disposition']=f'attachment; filename="{obj.document_no.replace("/","-")}-{kind}.csv"'
        response['Cache-Control']='private, no-store';response['X-Snapshot-Fingerprint']=obj.fingerprint
        return response
    @action(detail=False,methods=['get'])
    def sources(self,request):
        class In(serializers.Serializer):project=serializers.PrimaryKeyRelatedField(queryset=Project.objects.all())
        s=In(data=request.query_params);s.is_valid(raise_exception=True);project=s.validated_data['project']
        if not svc._scope(self.authz,project,action='generate'):raise Http404
        warehouses=Warehouse.objects.filter(project=project).filter(self.authz.scope_q(self.resource))
        lots=StockLot.objects.filter(project=project).filter(self.authz.scope_q(self.resource))
        items=Item.objects.filter(pk__in=lots.values('item_id')).order_by('code')
        return Response({'warehouses':[{'id':str(w.pk),'code':w.code,'name':w.name,'status':w.status} for w in warehouses],
            'items':[{'id':str(i.pk),'code':i.code,'name':i.name} for i in items],
            'lots':[{'id':str(l.pk),'documentNo':l.document_no,'batch':l.batch,'heat':l.heat,'item':l.item.name} for l in lots.select_related('item').order_by('-created_at')]})
