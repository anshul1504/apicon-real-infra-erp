"""PR-13: checker-issued gate authority and exactly-once physical entry / exit."""
from core.services import business_date
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from core.services import DomainError, Forbidden, audit, check_version, next_document_no
from files.models import FileObject
from iam.authz import Authz
from workflow import engine
from workflow.models import WorkflowTask
from .models import MaterialGatePass, GateMovementEvent, PurchaseOrder, MaterialTransfer, PurchaseReturnPass, GateEntry
from .receipts import changed, evidence, require
from .purchase_returns import normalise
from . import receipts, transfers, purchase_returns

LIVE = ('draft','returned','in_review','active','consumed')
TYPES = {'po_in':PurchaseOrder,'transfer_out':MaterialTransfer,'transfer_in':MaterialTransfer,'supplier_return':PurchaseReturnPass}
DIRECTIONS = {'po_in':'inward','transfer_out':'outward','transfer_in':'inward','supplier_return':'outward'}


def source(kind, pk, lock=False):
    model=TYPES.get(kind)
    if not model:raise DomainError('Choose an available authorised movement',code='INVALID_SOURCE')
    obj=model.objects.get(pk=pk)
    if not lock:return obj
    if kind.startswith('transfer_'):return transfers._locked_transfer(obj)
    if kind=='supplier_return':
        purchase_returns._lock_lots(list(obj.purchase_return.lines.values_list('lot_id',flat=True)))
        type(obj.purchase_return).objects.select_for_update().get(pk=obj.purchase_return_id)
    return model.objects.select_for_update().get(pk=pk)


def location(obj,kind):
    if kind=='transfer_in':return obj.destination_project_id,obj.destination_site_id
    return obj.project_id,obj.site_id


def validate_source(obj,kind):
    allowed={'po_in':('released',),'transfer_out':('approved',),'transfer_in':('dispatched','part_received'),'supplier_return':('active',)}
    if obj.status not in allowed[kind]:raise DomainError('The source transaction is not authorised / open for this gate movement',code='SOURCE_NOT_AUTHORISED',status=409)
    if kind=='transfer_in' and not any(transfers.transit_qty(l)>0 for l in obj.lines.all()):
        raise DomainError('No unreceived transit remains',code='NO_TRANSIT',status=409)
    if kind=='supplier_return' and obj.purchase_return.status!='approved':
        raise DomainError('Supplier return is no longer approved',code='SOURCE_NOT_AUTHORISED',status=409)


def snapshot(obj,kind):
    if kind=='po_in':
        lines=[{'item':l.item.name,'qty':f'{l.outstanding.normalize():f}','uom':l.uom.code,'batch':'Awaiting physical receiving','heat':''} for l in obj.lines.select_related('item','uom') if l.outstanding>0]
        party=obj.vendor.legal_name;value=obj.total
    else:
        rows=obj.purchase_return.lines.all() if kind=='supplier_return' else obj.lines.all()
        lines=[{'item':l.lot.item.name,'qty':f'{(transfers.transit_qty(l) if kind=="transfer_in" else l.qty).normalize():f}','uom':l.lot.uom.code,'batch':l.lot.batch,'heat':l.lot.heat} for l in rows]
        party=obj.purchase_return.vendor.legal_name if kind=='supplier_return' else f'{obj.project.code} → {obj.destination_project.code}'
        value=purchase_returns.expected_credit(obj.purchase_return) if kind=='supplier_return' else transfers._estimated(obj) if kind=='transfer_out' else sum((transfers.transit_qty(l)*l.dispatch_unit_cost for l in obj.lines.all()),Decimal('0'))
    if not lines:raise DomainError('Source has no open material lines',code='NO_OPEN_LINES',status=409)
    return {'sourceNo':obj.document_no,'party':party,'lines':lines,'approvalValue':f'{value.normalize():f}'}


def authority_key(obj,kind,movement_ref):
    if kind=='po_in':return f'po:{obj.entity_id}:{obj.vendor_id}:{normalise(movement_ref)}'
    return f'{kind}:{obj.pk}'


def _validate_details(obj,kind,data):
    if data['valid_until']<=data['valid_from'] or data['valid_until']<=timezone.now():
        raise DomainError('Choose a future validity window with end after start',code='INVALID_WINDOW')
    for field in ('vehicle','driver_name','driver_identity','movement_ref','purpose'):
        if not data[field].strip():raise DomainError('Vehicle, driver, identity, reference and purpose are required')
    if not normalise(data['vehicle']) or not normalise(data['movement_ref']):raise DomainError('Enter a valid vehicle and movement reference')
    if kind=='po_in':
        if not data.get('challan_date') or data['challan_date']>business_date():raise DomainError('Enter a delivery challan date no later than today')
        if len(data['movement_ref'])>80:raise DomainError('Delivery challan number must be at most 80 characters')
        if GateEntry.objects.filter(entity_id=obj.entity_id,po__vendor_id=obj.vendor_id,challan_key=normalise(data['movement_ref'])).exists():
            raise DomainError('This vendor challan already has a gate arrival',code='DUPLICATE_CHALLAN',status=409)
    if kind in ('transfer_in','supplier_return') and normalise(data['vehicle'])!=normalise(obj.vehicle):
        raise DomainError('Vehicle must match the authorised shipment',code='PASS_IDENTITY_MISMATCH')
    if kind=='supplier_return':
        if normalise(data['movement_ref'])!=normalise(obj.dispatch_ref) or data['driver_name'].strip().casefold()!=obj.driver_name.strip().casefold():
            raise DomainError('Driver and dispatch reference must match the return authority',code='PASS_IDENTITY_MISMATCH')
        if data['valid_from']<obj.valid_from or data['valid_until']>obj.valid_until:
            raise DomainError('Gate window must fit the supplier-return authority',code='INVALID_WINDOW')


@transaction.atomic
def create(user,*,source_type,source_id,expected_source_version,authz,**data):
    obj=source(source_type,source_id,True);check_version(obj,expected_source_version);validate_source(obj,source_type)
    project_id,site_id=location(obj,source_type)
    if not authz.can(obj.RESOURCE,'view',obj).allowed or not authz.check('gate_pass','create_draft',entity_id=obj.entity_id,project_id=project_id,site_id=site_id).allowed:
        raise Forbidden('Not authorised to issue a pass at this gate location')
    _validate_details(obj,source_type,data)
    key=authority_key(obj,source_type,data['movement_ref'])
    if MaterialGatePass.objects.filter(authority_key=key,status__in=LIVE).exists() or GateMovementEvent.objects.filter(authority_key=key).exists():
        raise DomainError('An unused or already consumed authority exists for this movement',code='DUPLICATE_GATE_AUTHORITY',status=409)
    p=MaterialGatePass.objects.create(org_id=obj.org_id,entity_id=obj.entity_id,project_id=project_id,site_id=site_id,
        source_type=source_type,source_id=obj.pk,source_version=obj.version,authority_key=key,direction=DIRECTIONS[source_type],
        snapshot=snapshot(obj,source_type),created_by=user,updated_by=user,document_no=next_document_no(obj.entity,'GTP'),
        **{**data,'vehicle':normalise(data['vehicle'])})
    changed(p,user,'create',data['purpose']);return p


def _locked(p):
    obj=source(p.source_type,p.source_id,True)
    return obj,MaterialGatePass.objects.select_for_update().get(pk=p.pk)


def _current(obj,p):
    validate_source(obj,p.source_type)
    if obj.version!=p.source_version:
        raise DomainError('Source transaction changed; amend and resubmit this pass',code='STALE_SOURCE',status=409)
    _validate_details(obj,p.source_type,{f:getattr(p,f) for f in ('vehicle','driver_name','driver_identity','movement_ref','purpose','valid_from','valid_until','challan_date')})


@transaction.atomic
def amend(user,p,expected_version,*,reason,authz,**data):
    obj,p=_locked(p);check_version(p,expected_version);require(authz,p,'amend')
    if p.status not in ('draft','returned','active') or not reason.strip():
        raise DomainError('Only unused draft, returned or active passes may be amended with a reason',code='NOT_EDITABLE',status=409)
    validate_source(obj,p.source_type);_validate_details(obj,p.source_type,data)
    key=authority_key(obj,p.source_type,data['movement_ref'])
    if MaterialGatePass.objects.filter(authority_key=key,status__in=LIVE).exclude(pk=p.pk).exists() or GateMovementEvent.objects.filter(authority_key=key).exists():
        raise DomainError('Movement authority is already issued / consumed',code='DUPLICATE_GATE_AUTHORITY',status=409)
    audit('gate_pass.before_amendment',p,actor=user,reason=reason,data={'version':p.version,'status':p.status,'vehicle':p.vehicle,'driverName':p.driver_name,'driverIdentity':p.driver_identity,'movementRef':p.movement_ref,'validFrom':p.valid_from.isoformat(),'validUntil':p.valid_until.isoformat(),'snapshot':p.snapshot})
    engine.cancel(p)
    for name,value in data.items():setattr(p,name,value)
    p.vehicle=normalise(p.vehicle);p.authority_key=key;p.snapshot=snapshot(obj,p.source_type);p.source_version=obj.version
    p.status='draft';changed(p,user,'amend',reason);return p


@transaction.atomic
def transition(user,p,action,expected_version,note='',authz=None):
    obj,p=_locked(p);check_version(p,expected_version)
    if action=='submit' and p.status in ('draft','returned'):
        require(authz,p,'submit');_current(obj,p)
        engine.submit(p,user,amount=Decimal(p.snapshot['approvalValue']));p.status='in_review'
    elif action in ('approve','return','reject') and p.status=='in_review':
        if action=='approve':_current(obj,p)
        outcome=engine.decide(p,user,action,note,authz=authz)
        if outcome=='approved':p.status='active'
        elif outcome in ('returned','rejected'):p.status=outcome
    elif action=='cancel' and p.status in ('draft','returned','in_review','active'):
        require(authz,p,'amend')
        if not note.strip():raise DomainError('Cancellation reason is required')
        engine.cancel(p);p.status='cancelled'
    else:raise DomainError('Invalid gate-pass transition',code='INVALID_TRANSITION',status=409)
    changed(p,user,action,note);return p


def require_movement(p,user,obj,kind):
    """Called only by the stock service on server-supplied gate authority, never a client role override."""
    if not p or p.source_type!=kind or p.source_id!=obj.pk or p.status!='active' or p.direction!=DIRECTIONS[kind]:
        raise Forbidden('No active gate authority for this transaction')
    require(Authz(user),p,'verify')
    if not p.valid_from<=timezone.now()<=p.valid_until:raise DomainError('Gate pass is outside its validity window',code='PASS_EXPIRED',status=409)
    if user.pk==p.created_by_id:raise Forbidden('Pass maker cannot verify their own movement',code='SELF_GATE_VERIFICATION')
    if WorkflowTask.objects.filter(instance__object_type=p._meta.label_lower,instance__object_id=p.pk,decided_by=user,status='approved').exists():
        raise Forbidden('The pass approver cannot also verify the physical gate movement',code='SELF_GATE_VERIFICATION')
    if not evidence(p).exists():raise DomainError('Attach gate evidence before verification',code='GATE_PROOF_REQUIRED')
    _current(obj,p)


def _share_proof(p,gate,user):
    # Keep the actual uploaded bytes/checksum; source and arrival have their own scoped owners.
    for f in evidence(p):
        FileObject.objects.create(org_id=f.org_id,entity_id=f.entity_id,owner_type=gate._meta.label_lower,owner_id=gate.pk,
            filename=f.filename,content_type=f.content_type,size=f.size,checksum_sha256=f.checksum_sha256,
            storage_key=f.storage_key,status='complete',uploaded_by=user)


@transaction.atomic
def consume(user,p,expected_version,*,vehicle,driver_name,driver_identity,direction,note,authz):
    obj,p=_locked(p);check_version(p,expected_version);require(authz,p,'verify')
    if normalise(vehicle)!=p.vehicle or driver_name.strip().casefold()!=p.driver_name.strip().casefold() or driver_identity.strip().casefold()!=p.driver_identity.strip().casefold() or direction!=p.direction:
        raise DomainError('Observed vehicle, driver, identity and direction must match the authorised pass',code='PASS_IDENTITY_MISMATCH')
    if p.status=='consumed':return p
    require_movement(p,user,obj,p.source_type)
    if not note.strip():raise DomainError('Record gate identity / entry-exit findings')
    proof=list(evidence(p).values_list('pk',flat=True))
    if p.source_type=='po_in':
        if not evidence(p).filter(content_type__startswith='image/').exists():raise DomainError('PO inward arrival requires a vehicle / challan photo',code='PHOTO_REQUIRED')
        result=receipts.gate_create(user,obj,p.vehicle,p.movement_ref,p.challan_date);_share_proof(p,result,user)
    elif p.source_type=='transfer_out':
        result=transfers.dispatch(user,obj,obj.version,vehicle=p.vehicle,shipment_ref=p.movement_ref,note=note,authz=authz,gate_authority=p)
    elif p.source_type=='supplier_return':
        result=purchase_returns.dispatch(user,obj,obj.version,vehicle=p.vehicle,driver_name=p.driver_name,direction='outward',note=note,authz=authz,gate_authority=p)
    else:
        result=obj  # physical entry only; actual receipt / QC remain destination store/checker duties
    GateMovementEvent.objects.create(gate_pass=p,authority_key=p.authority_key,source_type=p.source_type,source_id=p.source_id,
        direction=p.direction,vehicle=p.vehicle,driver_name=p.driver_name,proof_ids=[str(i) for i in proof],
        result_type=result._meta.label_lower,result_id=result.pk,actor=user)
    p.status='consumed';p.consumed_at=timezone.now();p.consumed_by=user;p.gate_note=note
    changed(p,user,'consumed',note);return p
