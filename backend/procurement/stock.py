"""PR-11 stock ledger, approved openings and snapshot-safe counts."""
from decimal import Decimal
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from core.services import DomainError, check_version, next_document_no
from masters.models import Bin, UomConversion, Warehouse
from workflow import engine
from .models import StockLot, StockEvent, StockAdjustment, MaterialIssue
from .receipts import balance, changed, require


def base_factor(item,uom):
    if item.base_uom_id==uom.pk:return Decimal('1')
    conversions=UomConversion.objects.filter(from_uom=uom,to_uom=item.base_uom,is_active=True)
    c=conversions.filter(item=item).first() or conversions.filter(item=None).first()
    if not c:raise DomainError('Configure an active conversion to the base UOM',code='UOM_CONVERSION_REQUIRED')
    return c.factor


def reserved(lot):
    from .models import PurchaseReturnLine
    issue_qty = MaterialIssue.objects.filter(lot=lot,status='reserved').aggregate(q=Sum('qty'))['q'] or Decimal('0')
    supplier_qty = PurchaseReturnLine.objects.filter(lot=lot, condition='accepted', purchase_return__status__in=['draft','returned','in_review','approved']).aggregate(q=Sum('qty'))['q'] or Decimal('0')
    from .transfers import transfer_reserved
    from plant.models import FuelIssue  # MC-07 fuel issues awaiting store-checker approval hold their quantity
    fuel_qty = FuelIssue.objects.filter(lot=lot, status='in_review').aggregate(q=Sum('qty'))['q'] or Decimal('0')
    return issue_qty + supplier_qty + transfer_reserved(lot) + fuel_qty


def has_reservations(lot):
    from .models import PurchaseReturnLine
    return bool(reserved(lot)) or PurchaseReturnLine.objects.filter(lot=lot, purchase_return__status__in=['draft','returned','in_review','approved']).exists()


def available(lot):return max(balance(lot,'accepted')-reserved(lot),Decimal('0'))


def live_location(bin):
    # Writers lock warehouse -> bin -> lot. Closing uses the same location locks.
    wh=Warehouse.objects.select_for_update().get(pk=bin.warehouse_id)
    b=Bin.objects.select_for_update().select_related('warehouse').get(pk=bin.pk)
    if wh.status!='active' or not b.is_active:raise DomainError('Warehouse / bin is closed',code='LOCATION_CLOSED',status=409)
    return b


def has_live_stock(bin_id=None,warehouse_id=None):
    lots=StockLot.objects.all()
    if bin_id:lots=lots.filter(bin_id=bin_id)
    if warehouse_id:lots=lots.filter(bin__warehouse_id=warehouse_id)
    from .models import MaterialTransfer
    inbound = MaterialTransfer.objects.exclude(status__in=['closed','cancelled','rejected'])
    if bin_id: inbound = inbound.filter(Q(destination_bin_id=bin_id) | Q(lines__lot__bin_id=bin_id))
    if warehouse_id: inbound = inbound.filter(Q(destination_bin__warehouse_id=warehouse_id) | Q(lines__lot__bin__warehouse_id=warehouse_id))
    if inbound.exists(): return True
    return lots.annotate(total=Sum('events__qty')).filter(total__gt=0).exists() or MaterialIssue.objects.filter(lot__in=lots,status='reserved').exists()


@transaction.atomic
def create_adjustment(user, *, bin, item, kind, counted_qty, unit_cost, reason, lot=None, batch='',heat=''):
    b=live_location(bin);p=b.warehouse.project
    if not p or item.org_id!=user.org_id or not item.is_active or not reason.strip():raise DomainError('Choose a project bin, active material and reason')
    if kind=='opening' and lot is not None:raise DomainError('Opening creates a new lot; do not supply an existing lot')
    if kind=='count':
        if not lot or lot.bin_id!=b.pk or lot.item_id!=item.pk:raise DomainError('Count must reference a lot in this bin')
        lot=StockLot.objects.select_for_update().get(pk=lot.pk)
        if has_reservations(lot):raise DomainError('Resolve lot reservations before count',code='RESERVATIONS_EXIST',status=409)
        snapshot=balance(lot,'accepted')
    else:
        if counted_qty<=0 or not batch.strip():raise DomainError('Opening requires positive quantity and batch')
        snapshot=Decimal('0')
    obj=StockAdjustment.objects.create(org=user.org,entity_id=p.entity_id,project=p,site_id=b.warehouse.site_id,bin=b,item=item,
        lot=lot,kind=kind,snapshot_at=timezone.now(),snapshot_qty=snapshot,counted_qty=counted_qty,unit_cost=unit_cost,
        reason=reason.strip(),batch=batch,heat=heat,created_by=user,updated_by=user)
    obj.document_no=next_document_no(p.entity,'SADJ');changed(obj,user,'create',reason)
    return obj


@transaction.atomic
def transition(user,adjustment,action,expected_version,note='',authz=None):
    live_location(adjustment.bin)
    if adjustment.lot_id:StockLot.objects.select_for_update().get(pk=adjustment.lot_id)
    obj=StockAdjustment.objects.select_for_update().get(pk=adjustment.pk)
    check_version(obj,expected_version)
    if action=='submit' and obj.status in ('draft','returned'):
        require(authz,obj,'submit');engine.submit(obj,user);obj.status='in_review'
    elif action in ('approve','return','reject') and obj.status=='in_review':
        outcome=engine.decide(obj,user,action,note,authz=authz)
        if outcome=='approved':
            if obj.lot_id:
                lot=obj.lot
                if lot.events.filter(at__gt=obj.snapshot_at).exists() or has_reservations(lot):
                    raise DomainError('Stock changed after dated count snapshot; recount required',code='STALE_COUNT',status=409)
            else:
                lot=StockLot.objects.create(org_id=obj.org_id,entity_id=obj.entity_id,project_id=obj.project_id,site_id=obj.site_id,
                    item=obj.item,uom=obj.item.base_uom,bin=obj.bin,batch=obj.batch,heat=obj.heat,status='opening',
                    document_no=next_document_no(obj.entity,'LOT'),created_by=user,updated_by=user)
                obj.lot=lot
            qty=obj.counted_qty-obj.snapshot_qty
            if qty:
                cost=obj.unit_cost if obj.kind=='opening' else lot.events.first().unit_cost
                StockEvent.objects.create(lot=lot,condition='accepted',qty=qty,unit_cost=cost,source_key=f'adjustment:{obj.pk}',actor=user)
            obj.status='posted';changed(lot,user,'adjustment',obj.reason)
        elif outcome in ('returned','rejected'):obj.status=outcome
    else:raise DomainError('Invalid stock adjustment transition',code='INVALID_TRANSITION',status=409)
    changed(obj,user,action,note);return obj
