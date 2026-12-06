"""PR-14 immutable, repeatable-read inventory snapshots, with holds and transit kept separate."""
import hashlib
import json
from datetime import datetime,time,timedelta
from decimal import Decimal,localcontext
from functools import wraps
from zoneinfo import ZoneInfo
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import connection,transaction,OperationalError
from django.db.models import Q,Sum,F,DecimalField,ExpressionWrapper
from django.utils import timezone
from core.services import DomainError,Forbidden,audit,bump,emit,next_document_no
from .models import (StockLot,StockEvent,StockReservationEvent,ReservationHistoryEpoch,StockStatement,
    StockStatementRow,StockStatementMovement,MaterialTransfer,TransferTransitEvent)
from .receipt_api import q

IST=ZoneInfo('Asia/Kolkata')
ZERO=Decimal('0')
CONDITIONS=('accepted','quarantine','rejected','hold')
VALUE=ExpressionWrapper(F('qty')*F('unit_cost'),output_field=DecimalField(max_digits=30,decimal_places=9))


def snapshot_transaction(fn):
    """Place outside @idempotent so its writes share the same consistent database snapshot."""
    @wraps(fn)
    def wrapper(*args,**kwargs):
        for attempt in range(3):
            try:
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
                    with localcontext() as ctx:
                        ctx.prec=60
                        return fn(*args,**kwargs)
            except OperationalError as exc:
                code=getattr(exc.__cause__,'sqlstate',None)
                if code not in ('40001','40P01'):raise
                if args and hasattr(args[0],'__dict__'):args[0].__dict__.pop('authz',None)
                if attempt==2:raise DomainError('Inventory changed while saving the snapshot; retry generation',code='SNAPSHOT_BUSY',status=409)
    return wrapper


def _scope(authz,project,site=None,action='view'):
    return authz.check('stock_statement',action,entity_id=project.entity_id,project_id=project.pk,site_id=getattr(site,'pk',None)).allowed


def can_read(authz,report,action='view'):
    if not authz.can('stock_statement',action,report).allowed:return False
    for g in authz.grantables:
        grant=authz.grants.get((g.role,'stock_statement',action))
        if grant and (grant.scope=='entity' or grant.scope=='project' and not g.site_ids) and authz._covers(g,grant,report.entity_id,report.project_id,None,report.created_by_id):return True
    # Header project/site alone is insufficient for a report containing several independently scoped sites.
    for site_id in report.rows.values_list('site_id',flat=True).distinct():
        if not authz.check('stock_statement',action,entity_id=report.entity_id,project_id=report.project_id,site_id=site_id).allowed:return False
    return True


def _stock_events(lots,cutoff):
    return StockEvent.objects.filter(lot_id__in=lots,at__lt=cutoff)


def _trace(source_key,cache):
    parts=source_key.split(':');key=':'.join(parts[:2])
    if key in cache:return cache[key]
    from . import models as m
    paths={
        'procurement.materialissue':(m.MaterialIssue,None,'/procurement/issues/'),
        'procurement.purchasereturn':(m.PurchaseReturn,None,'/procurement/returns/'),
        'procurement.materialtransfer':(m.MaterialTransfer,None,'/procurement/transfers/'),
        'grn':(m.GoodsReceiptLine,'receipt','/procurement/grn/'),
        'adjustment':(m.StockAdjustment,None,'/procurement/warehousing/adjustments/'),
        'qc':(m.QualityInspection,None,'/procurement/quality-check/'),
        'issue':(m.MaterialIssue,None,'/procurement/issues/'),
        'return':(m.MaterialReturn,None,'/procurement/issues/returns/'),
        'purchase_return':(m.PurchaseReturnLine,'purchase_return','/procurement/returns/'),
        'transfer_out':(m.MaterialTransferLine,'transfer','/procurement/transfers/'),
        'transfer_in':(m.TransferReceiptLine,'receipt','/procurement/transfers/receipts/'),
        'transfer_back':(m.TransferDiscrepancy,None,'/procurement/transfers/discrepancies/'),
        'transfer_dispatch':(m.MaterialTransferLine,'transfer','/procurement/transfers/'),
        'transfer_receipt':(m.TransferReceiptLine,'receipt','/procurement/transfers/receipts/'),
        'transfer_discrepancy':(m.TransferDiscrepancy,None,'/procurement/transfers/discrepancies/'),
    }
    obj=None;path=''
    if len(parts)>1 and parts[0] in paths:
        model,relation,path=paths[parts[0]]
        try:
            qs=model.objects.filter(pk=parts[1])
            if relation:qs=qs.select_related(relation)
            obj=qs.first()
            if obj and relation:obj=getattr(obj,relation)
        except (ValueError,TypeError,DjangoValidationError):pass
    result={'sourceType':obj._meta.label_lower,'sourceId':str(obj.pk),'sourceNo':obj.document_no or 'Draft','sourcePath':path+str(obj.pk),'sourceResource':obj.RESOURCE} if obj else {'sourceType':'','sourceId':None,'sourceNo':'Inventory movement','sourcePath':None,'sourceResource':None}
    cache[key]=result;return result


def _base(lot,warehouse=None,bin=None):
    warehouse=warehouse or lot.bin.warehouse;bin=bin or lot.bin
    return {'lotId':str(lot.pk),'lotNo':lot.document_no,'itemId':str(lot.item_id),'itemCode':lot.item.code,'item':lot.item.name,
        'uom':lot.uom.code,'warehouseId':str(warehouse.pk),'warehouse':warehouse.code,'warehouseName':warehouse.name,
        'binId':str(bin.pk),'bin':bin.code,'batch':lot.batch,'heat':lot.heat,
        'openingQty':'0','inwardQty':'0','outwardQty':'0','closingQty':'0','openingValue':'0','inwardValue':'0','outwardValue':'0','closingValue':'0',
        'reservedQty':'0','availableQty':None,'inTransitOutQty':'0','inTransitInQty':'0','inTransitValue':'0',
        'reservationKnown':True,'valuationResidual':False}


def generate(user,*,project,from_date,as_of_date,warehouse=None,item=None,condition='',include_zero=False,site=None,lot=None,batch='',heat='',authz):
    if not connection.in_atomic_block:raise RuntimeError('Stock statement generation requires snapshot_transaction')
    if not _scope(authz,project,site,'generate'):raise Forbidden('Not authorised to generate this project stock statement')
    if project.org_id!=user.org_id or from_date>as_of_date or as_of_date>timezone.localdate(timezone=IST):
        raise DomainError('Select a valid period ending no later than today',code='INVALID_PERIOD')
    if site and site.project_id!=project.pk:raise DomainError('Site must belong to the selected project')
    if warehouse and (warehouse.entity_id!=project.entity_id or warehouse.project_id!=project.pk or site and warehouse.site_id and warehouse.site_id!=site.pk):
        raise DomainError('Choose a warehouse in this project / site',code='INVALID_WAREHOUSE')
    if item and item.org_id!=user.org_id:raise Forbidden('Material is outside your organisation')
    if condition and condition not in (*CONDITIONS,'in_transit'):raise DomainError('Invalid stock condition')
    if lot and (lot.project_id!=project.pk or not authz.can('stock_statement','view',lot).allowed):raise Forbidden('Batch is outside the authorised project / site')
    selected_lot=lot
    start=datetime.combine(from_date,time.min,tzinfo=IST)
    cutoff=min(datetime.combine(as_of_date+timedelta(days=1),time.min,tzinfo=IST),timezone.now())
    epoch=ReservationHistoryEpoch.objects.get(pk=1).started_at
    lots=StockLot.objects.filter(authz.scope_q('stock_statement')).filter(project=project,created_at__lt=cutoff)
    if site:lots=lots.filter(site=site)
    if warehouse:lots=lots.filter(bin__warehouse=warehouse)
    if item:lots=lots.filter(item=item)
    if selected_lot:lots=lots.filter(pk=selected_lot.pk)
    if batch:lots=lots.filter(batch=batch)
    if heat:lots=lots.filter(heat=heat)
    lot_map={l.pk:l for l in lots.select_related('item','uom','bin__warehouse').order_by('pk')}
    holds={(r['lot_id'],r['condition']):r['qty'] for r in StockReservationEvent.objects.filter(lot_id__in=lot_map,at__lt=cutoff).values('lot_id','condition').annotate(qty=Sum('qty'))}
    events=_stock_events(lot_map,cutoff)
    before=Q(at__lt=start);period=Q(at__gte=start);positive=Q(qty__gt=0);negative=Q(qty__lt=0)
    aggregates=events.values('lot_id','condition').annotate(
        opening=Sum('qty',filter=before),inward=Sum('qty',filter=period&positive),outward=Sum('qty',filter=period&negative),
        opening_value=Sum(VALUE,filter=before),inward_value=Sum(VALUE,filter=period&positive),outward_value=Sum(VALUE,filter=period&negative))
    quantities={(a['lot_id'],a['condition']):a for a in aggregates}
    candidates=[];stock_rows={};transit_rows={}
    if condition!='in_transit':
        for lot in lot_map.values():
            for state in CONDITIONS:
                if condition and state!=condition:continue
                a=quantities.get((lot.pk,state),{})
                op,inside,outside=(a.get('opening') or ZERO,a.get('inward') or ZERO,-(a.get('outward') or ZERO))
                ov,iv,xv=(a.get('opening_value') or ZERO,a.get('inward_value') or ZERO,-(a.get('outward_value') or ZERO))
                closing=op+inside-outside;value=ov+iv-xv
                held=holds.get((lot.pk,state),ZERO);known=cutoff>=epoch or state not in ('accepted','rejected')
                if not include_zero and not any((op,inside,outside,closing,value,held)):continue
                d={**_base(lot),'kind':'stock','condition':state,'openingQty':q(op),'inwardQty':q(inside),'outwardQty':q(outside),'closingQty':q(closing),
                    'openingValue':q(ov),'inwardValue':q(iv),'outwardValue':q(xv),'closingValue':q(value),
                    'reservedQty':q(held) if known else None,'reservationKnown':known,'availableQty':q(max(closing-held,ZERO)) if known and state=='accepted' else None,
                    'valuationResidual':closing==0 and value!=0}
                row=StockStatementRow(site_id=lot.site_id,data=d);candidates.append(row);stock_rows[(lot.pk,state)]=row
    # Transit is a separate pair of perspectives, never an on-hand receipt or reservation.
    transfers=MaterialTransfer.objects.filter(authz.scope_q('material_transfer')).filter(Q(project=project)|Q(destination_project=project))
    lines=[]
    for transfer in transfers.select_related('destination_bin__warehouse'):
        for line in transfer.lines.select_related('lot__item','lot__uom','lot__bin__warehouse'):
            if item and line.lot.item_id!=item.pk:continue
            if selected_lot and line.lot_id!=selected_lot.pk:continue
            if batch and line.lot.batch!=batch or heat and line.lot.heat!=heat:continue
            ev=TransferTransitEvent.objects.filter(line=line,at__lt=cutoff)
            totals=ev.aggregate(total=Sum('qty'),value=Sum(VALUE))
            if totals['total'] is None:continue
            if condition and condition!='in_transit':continue
            if not include_zero and totals['total']==0 and not ev.filter(at__gte=start).exists():continue
            for perspective,pid,sid,bin in [('out',transfer.project_id,transfer.site_id,line.lot.bin),('in',transfer.destination_project_id,transfer.destination_site_id,transfer.destination_bin)]:
                if pid!=project.pk or site and sid!=site.pk or warehouse and bin.warehouse_id!=warehouse.pk:continue
                if not authz.check('stock_statement','view',entity_id=project.entity_id,project_id=pid,site_id=sid).allowed:continue
                d={**_base(line.lot,bin.warehouse,bin),'kind':'transit_'+perspective,'condition':'in_transit','transferId':str(transfer.pk),'transferNo':transfer.document_no,
                    'inTransitOutQty':q(totals['total']) if perspective=='out' else '0','inTransitInQty':q(totals['total']) if perspective=='in' else '0','inTransitValue':q(totals['value'] or ZERO)}
                row=StockStatementRow(site_id=sid,data=d);candidates.append(row);transit_rows[(line.pk,perspective)]=row
            lines.append(line.pk)
    candidates.sort(key=lambda r:(r.data['warehouse'],r.data['bin'],r.data['itemCode'],r.data['batch'],r.data['heat'],r.data['lotId'],r.data['kind'],r.data['condition']))
    report=StockStatement.objects.create(org_id=project.org_id,entity_id=project.entity_id,project=project,site=site,status='building',
        document_no=next_document_no(project.entity,'SST'),created_by=user,updated_by=user,
        from_date=from_date,as_of_date=as_of_date,period_start=start,cutoff_at=cutoff,warehouse=warehouse,item=item,condition=condition,
        include_zero=include_zero,reservation_history_from=epoch,lot=selected_lot,batch=batch,heat=heat)
    filters={'entityName':project.entity.name,'projectCode':project.code,'siteCode':site.code if site else None,'warehouse':warehouse.code if warehouse else None,'item':item.name if item else None,'fromDate':from_date.isoformat(),'asOfDate':as_of_date.isoformat(),'cutoffAt':cutoff.isoformat(),'condition':condition,'includeZero':include_zero,'lotNo':selected_lot.document_no if selected_lot else None,'batch':batch,'heat':heat,'createdBy':user.get_full_name() or user.username}
    digest=hashlib.sha256(json.dumps(filters,sort_keys=True).encode());units={};values={k:ZERO for k in ['openingValue','inwardValue','outwardValue','closingValue','inTransitOutValue','inTransitInValue']}
    residuals=unknown=0
    for position,row in enumerate(candidates,1):
        row.statement=report;row.position=position;digest.update(json.dumps(row.data,sort_keys=True).encode())
        d=row.data;unit=units.setdefault(d['uom'],{k:ZERO for k in ['openingQty','inwardQty','outwardQty','closingQty','reservedQty','availableQty','inTransitOutQty','inTransitInQty']})
        for field in unit:
            if d.get(field) is not None:unit[field]+=Decimal(d[field])
        if d['kind']=='stock':
            for field in ('openingValue','inwardValue','outwardValue','closingValue'):values[field]+=Decimal(d[field])
        else:values['inTransitOutValue' if d['kind']=='transit_out' else 'inTransitInValue']+=Decimal(d['inTransitValue'])
        residuals+=d['valuationResidual'];unknown+=not d['reservationKnown']
    StockStatementRow.objects.bulk_create(candidates,batch_size=1000)
    cache={};pending_movements=[];movement_count=0
    def copy_event(event,row,ledger):
        nonlocal movement_count,pending_movements
        movement_count+=1
        cost=getattr(event,'unit_cost',ZERO)
        trace_key=f'{event.source_type}:{event.source_id}' if ledger=='reservation' else event.source_key
        d={'eventId':str(event.pk),'ledger':ledger,'at':event.at.isoformat(),'phase':'opening' if event.at<start else 'period',
            'qty':q(event.qty),'unitCost':q(cost),'value':q(event.qty*cost),'sourceKey':event.source_key,
            'actor':event.actor.get_full_name() or event.actor.username,**_trace(trace_key,cache)}
        if ledger=='transit':d['movementKind']=event.kind
        digest.update(json.dumps(d,sort_keys=True).encode());pending_movements.append(StockStatementMovement(statement=report,row=row,position=movement_count,data=d))
        if len(pending_movements)>=1000:StockStatementMovement.objects.bulk_create(pending_movements,batch_size=1000);pending_movements=[]
    for e in events.select_related('actor').order_by('at','pk').iterator(chunk_size=1000):
        row=stock_rows.get((e.lot_id,e.condition))
        if row:copy_event(e,row,'stock')
    for e in StockReservationEvent.objects.filter(lot_id__in=lot_map,at__lt=cutoff).select_related('actor').order_by('at','pk').iterator(chunk_size=1000):
        row=stock_rows.get((e.lot_id,e.condition))
        if row:copy_event(e,row,'reservation')
    for e in TransferTransitEvent.objects.filter(line_id__in=lines,at__lt=cutoff).select_related('actor').order_by('at','pk').iterator(chunk_size=1000):
        for perspective in ('out','in'):
            row=transit_rows.get((e.line_id,perspective))
            if row:copy_event(e,row,'transit')
    if pending_movements:StockStatementMovement.objects.bulk_create(pending_movements,batch_size=1000)
    report.summary={'filters':filters,'units':[{'uom':u,**{k:q(v) for k,v in totals.items()}} for u,totals in sorted(units.items())],
        **{k:q(v) for k,v in values.items()},'valuationResidualRows':residuals,'unknownReservationRows':unknown,
        'valuationBasis':'Posted stock event costs; issues / accepted supplier exits use moving weighted average per bin and material; linked returns retain original cost.',
        'reservationBasis':'As-of signed hold/release events; pre-tracking historical holds are unavailable.',
        'transitBasis':'Separate dispatch / actual receipt / approved discrepancy events; never included in on-hand closing value.'}
    # Unknown historical holds must not be silently converted to zero in summary availability.
    if unknown:
        for unit in report.summary['units']:unit['reservedQty']=unit['availableQty']=None
    report.row_count=len(candidates);report.movement_count=movement_count;report.fingerprint=digest.hexdigest()
    report.save();bump(report,user);report.status='posted';report.save(update_fields=['status'])
    audit('stock_statement.generated',report,actor=user,data={'fingerprint':report.fingerprint,'rows':report.row_count,'cutoffAt':cutoff.isoformat()})
    emit('stock_statement.generated',f'stock_statement:{report.pk}:{report.version}',{'id':str(report.pk),'fingerprint':report.fingerprint})
    return report
