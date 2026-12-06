"""PR-09 acceptance: dispatch 20, receive 18; two remain in transit until investigated."""
import io
import uuid
from decimal import Decimal
import pytest
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from masters.models import Bin
from iam.authz import Authz
from iam.models import User
from procurement.models import MaterialTransfer, TransferTransitEvent, TransferReceipt, TransferDiscrepancy, StockLot, QualityInspection
from procurement.receipts import balance
from procurement.stock import available
from procurement.tests.test_stock import opening, adjustment

pytestmark=pytest.mark.django_db
BASE='/api/v1/material-transfers'


def proof(client_for, obj, kind, actor):
    c=client_for(actor);image=io.BytesIO();Image.new('RGB',(10,10)).save(image,format='PNG')
    r=c.post('/api/v1/files/uploads',{'entityId':obj['entityId'],'ownerType':'procurement.'+kind,'ownerId':obj['id'],'operationId':str(uuid.uuid4()),'file':SimpleUploadedFile('evidence.png',image.getvalue(),content_type='image/png')},format='multipart')
    assert r.status_code==201,r.data
    f=r.data;r=c.post(f"/api/v1/files/{f['id']}/complete",{'expectedVersion':f['version'],'checksum':f['checksum']},format='json')
    assert r.status_code==200,r.data


def create(client_for,lot,qty='20',key=None):
    dest=Bin.objects.get(warehouse__project__code='MET',code='RECEIVING')
    return client_for('store.sky').post(BASE,{'destinationBinId':str(dest.pk),'reason':'Metro urgent pier steel requirement','lines':[{'lotId':str(lot.pk),'qty':qty}]},format='json',HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()))


def act(client_for,actor,obj,action,path=BASE,note='Physical quantities verified',version=None):
    c=client_for(actor);d=c.get(f"{path}/{obj['id']}").data
    return c.post(f"{path}/{obj['id']}/transitions",{'expectedVersion':version or d['version'],'action':action,'note':note},format='json')


def dispatched(client_for,lot):
    r=create(client_for,lot);assert r.status_code==201,r.data
    obj=r.data
    assert act(client_for,'store.sky',obj,'submit').status_code==200
    r=act(client_for,'checker.sky',obj,'approve');assert r.status_code==200,r.data
    proof(client_for,r.data,'materialtransfer','store.sky')
    return send(client_for,r.data)


def send(client_for,obj,key=None):
    r=client_for('store.sky').post(f"{BASE}/{obj['id']}/dispatch",{'expectedVersion':obj['version'],'vehicle':'MH04AB1234','shipmentRef':'MTR-DC-001','note':'Source load counted and secured'},format='json',HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()))
    assert r.status_code==200,r.data
    return r.json()


def receipt(client_for,obj,qty='18',condition='accepted',actor='store.met',ref=None):
    d=client_for(actor).get(f"{BASE}/{obj['id']}").data
    return client_for(actor).post(f"{BASE}/{obj['id']}/receipts",{'expectedVersion':d['version'],'receiptRef':ref or str(uuid.uuid4()),'note':'Actual unloading count; short delivery remains under investigation','lines':[{'transferLineId':d['lines'][0]['id'],'qty':qty,'condition':condition}]},format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))


def post_receipt(client_for,r):
    proof(client_for,r,'transferreceipt','store.met')
    assert act(client_for,'store.met',r,'submit','/api/v1/transfer-receipts').status_code==200
    result=act(client_for,'checker.met',r,'approve','/api/v1/transfer-receipts');assert result.status_code==200,result.data
    return result.data


def discrepancy(client_for,obj,qty='2',resolution='loss'):
    c=client_for('store.met');d=c.get(f"{BASE}/{obj['id']}").data
    r=c.post(f"{BASE}/{obj['id']}/discrepancies",{'expectedVersion':d['version'],'transferLineId':d['lines'][0]['id'],'qty':qty,'resolution':resolution,'reason':'Joint unloading shortage report'},format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert r.status_code==201,r.data
    return r.data


def test_twenty_shipped_eighteen_received_two_transit_and_investigated_close(seeded,client_for):
    lot=opening(client_for);obj=dispatched(client_for,lot)
    assert balance(lot,'accepted')==80 and available(lot)==80
    assert not StockLot.objects.filter(project__code='MET').exists()
    r=receipt(client_for,obj);assert r.status_code==201,r.data
    assert not StockLot.objects.filter(project__code='MET').exists()  # counted draft isn't inventory
    r=post_receipt(client_for,r.data)
    dest=StockLot.objects.get(pk=r['lines'][0]['destinationLotId'])
    assert balance(dest,'accepted')==18 and dest.parent_lot_id==lot.pk
    d=client_for('store.met').get(f"{BASE}/{obj['id']}").data
    assert d['status']=='part_received' and d['lines'][0]['inTransit']=='2'
    assert d['lines'][0]['receivedQty']=='18'
    assert act(client_for,'store.sky',d,'close').data['code']=='UNRECONCILED_TRANSIT'
    case=discrepancy(client_for,obj)
    assert receipt(client_for,obj,'1').data['code']=='OVER_RECEIPT'
    path='/api/v1/transfer-discrepancies'
    assert act(client_for,'store.met',case,'submit',path).data['code']=='DISCREPANCY_PROOF_REQUIRED'
    proof(client_for,case,'transferdiscrepancy','store.met')
    assert act(client_for,'store.met',case,'submit',path).status_code==200
    assert act(client_for,'checker.met',case,'approve',path).status_code==403  # origin first
    first=act(client_for,'checker.sky',case,'approve',path);assert first.status_code==200,first.data
    assert first.data['status']=='in_review'
    assert act(client_for,'checker.sky',case,'approve',path).status_code==403
    final=act(client_for,'checker.met',case,'approve',path);assert final.status_code==200,final.data
    assert final.data['status']=='posted'
    assert act(client_for,'store.sky',obj,'close',note='').status_code==422
    closed=act(client_for,'store.sky',obj,'close',note='Joint shortage signed; two units written off')
    assert closed.status_code==200 and closed.data['status']=='closed',closed.data
    assert balance(dest,'accepted')==18 and balance(lot,'accepted')==80
    assert sum(TransferTransitEvent.objects.values_list('qty',flat=True))==0
    with pytest.raises(DatabaseError),transaction.atomic(): TransferTransitEvent.objects.all().update(qty=999)


def test_transfer_reservation_competes_cancel_and_inbound_location_guard(seeded,client_for):
    lot=opening(client_for);key=str(uuid.uuid4());r=create(client_for,lot,'90',key);assert r.status_code==201,r.data
    assert create(client_for,lot,'90',key).json()==r.json()
    assert available(lot)==10 and balance(lot,'accepted')==100
    assert create(client_for,lot,'11').data['code']=='INSUFFICIENT_STOCK'
    count=adjustment(client_for,'count',lot,'95').data
    assert count['code']=='RESERVATIONS_EXIST'
    dest=Bin.objects.get(warehouse__project__code='MET',code='RECEIVING')
    admin=client_for('superadmin')
    close=admin.patch(f'/api/v1/settings/foundation/bins/{dest.pk}',{'expectedVersion':dest.version,'is_active':False},format='json')
    assert close.data['code']=='LIVE_STOCK',close.data
    assert act(client_for,'store.sky',r.data,'cancel').status_code==200
    assert available(lot)==100
    full=create(client_for,lot,'100').data
    assert act(client_for,'store.sky',full,'submit').status_code==200
    full=act(client_for,'checker.sky',full,'approve').data
    proof(client_for,full,'materialtransfer','store.sky');send(client_for,full)
    assert balance(lot,'accepted')==0
    # Even an emptied origin must remain available for discrepancy reconciliation / physical return.
    source=lot.bin
    close=admin.patch(f'/api/v1/settings/foundation/bins/{source.pk}',{'expectedVersion':source.version,'is_active':False},format='json')
    assert close.data['code']=='LIVE_STOCK',close.data


def test_endpoint_scope_undispatched_overreceipt_and_private_evidence(seeded,client_for):
    lot=opening(client_for);r=create(client_for,lot);obj=r.data
    assert receipt(client_for,obj).data['code']=='NOT_DISPATCHED'
    assert client_for('vendor.western').get(f"{BASE}/{obj['id']}").status_code==404
    assert client_for('eng.met').get(f"{BASE}/{obj['id']}").status_code==404
    for actor in ['store.sky','store.met','checker.sky','checker.met']:
        u=User.objects.get(username=actor);a=Authz(u);m=MaterialTransfer.objects.get(pk=obj['id'])
        assert a.can('material_transfer','view',m).allowed
        assert MaterialTransfer.objects.filter(a.scope_q('material_transfer')).filter(pk=m.pk).exists()
    a=Authz(User.objects.get(username='store.met'));m=MaterialTransfer.objects.get(pk=obj['id'])
    assert not a.can('material_transfer','dispatch',m).allowed and a.can('material_transfer','receive',m).allowed
    assert client_for('store.met').get(BASE+'?project='+str(m.destination_project_id)).data['items'][0]['id']==obj['id']
    source=client_for('store.met').get(BASE+'/sources').data
    assert not source['items']  # shared shipment doesn't grant source inventory
    obj=dispatched(client_for,lot)
    assert receipt(client_for,obj,'21').data['code']=='OVER_RECEIPT'
    assert receipt(client_for,obj,'1',actor='store.sky').status_code==403
    assert receipt(client_for,obj,'19',ref='MET-COUNT-001').status_code==201
    assert receipt(client_for,obj,'2').data['code']=='OVER_RECEIPT'  # draft holds transit
    assert receipt(client_for,obj,'1',ref='met count 001').data['code']=='DUPLICATE_RECEIPT'


def test_quarantine_receiving_and_return_to_origin_reconciles_at_dispatch_cost(seeded,client_for):
    lot=opening(client_for);obj=dispatched(client_for,lot)
    r=receipt(client_for,obj,'18','quarantine');assert r.status_code==201,r.data
    r=post_receipt(client_for,r.data);dest=StockLot.objects.get(pk=r['lines'][0]['destinationLotId'])
    assert available(dest)==0 and balance(dest,'quarantine')==18
    assert QualityInspection.objects.filter(lot=dest,status='draft',sampled_qty=18).exists()
    case=discrepancy(client_for,obj,resolution='returned_to_origin');proof(client_for,case,'transferdiscrepancy','store.met')
    path='/api/v1/transfer-discrepancies'
    for actor,action in [('store.met','submit'),('checker.sky','approve'),('checker.met','approve')]:
        r=act(client_for,actor,case,action,path);assert r.status_code==200,r.data
    assert balance(lot,'accepted')==82
    assert lot.events.get(source_key='transfer_back:'+case['id']).unit_cost==100
    r=act(client_for,'store.sky',obj,'close');assert r.status_code==200,r.data


def test_version_proof_independent_approval_corrections_and_dispatch_retry(seeded,client_for):
    from iam.models import RoleAssignment
    lot=opening(client_for);obj=create(client_for,lot).data
    assert act(client_for,'store.sky',obj,'submit',version=999).data['code']=='STALE_VERSION'
    c=client_for('store.sky')
    payload={'expectedVersion':obj['version'],'reason':'Revised allocation','notes':'Hold for metro','quantities':[{'lineId':obj['lines'][0]['id'],'qty':'22'}]}
    corrected=c.patch(f"{BASE}/{obj['id']}",payload,format='json');assert corrected.status_code==200,corrected.data
    assert available(lot)==78
    assert act(client_for,'store.sky',obj,'submit').status_code==200
    assignment=RoleAssignment.objects.get(user__username='checker.sky',role_id='STORE_CHECKER')
    assignment.pk=None;assignment.user=User.objects.get(username='store.sky');assignment.all_projects=True;assignment.save()
    assert act(client_for,'store.sky',obj,'approve').data['code']=='SELF_APPROVAL'
    r=act(client_for,'checker.sky',obj,'approve');assert r.status_code==200,r.data
    raw=c.post(f"{BASE}/{obj['id']}/dispatch",{'expectedVersion':r.data['version'],'vehicle':'MH01TEST','shipmentRef':'DC-TEST','note':'Verified'},format='json')
    assert raw.data['code']=='SHIPMENT_PROOF_REQUIRED'
    proof(client_for,r.data,'materialtransfer','store.sky')
    key=str(uuid.uuid4());sent=send(client_for,r.data,key);replay=send(client_for,r.data,key)
    assert sent==replay and TransferTransitEvent.objects.filter(kind='dispatched').count()==1
    r=receipt(client_for,sent,'18');assert r.status_code==201,r.data
    r=r.data;path='/api/v1/transfer-receipts'
    assert act(client_for,'store.met',r,'submit',path).data['code']=='RECEIPT_PROOF_REQUIRED'
    proof(client_for,r,'transferreceipt','store.met')
    assert act(client_for,'store.met',r,'submit',path).status_code==200
    r=act(client_for,'checker.met',r,'return',path,'Weighbridge count requires correction').data
    patch=client_for('store.met').patch(f"{path}/{r['id']}",{'expectedVersion':r['version'],'note':'Verified actual weight after tare correction','lines':[{'transferLineId':sent['lines'][0]['id'],'qty':'17','condition':'accepted'}]},format='json')
    assert patch.status_code==200,patch.data
    r=post_receipt(client_for,patch.data)
    assert balance(StockLot.objects.get(pk=r['lines'][0]['destinationLotId']),'accepted')==17
    parent=c.get(f"{BASE}/{obj['id']}").data
    assert parent['lines'][0]['inTransit']=='5'
    case=discrepancy(client_for,sent,'5');proof(client_for,case,'transferdiscrepancy','store.met')
    path='/api/v1/transfer-discrepancies'
    assert act(client_for,'store.met',case,'submit',path).status_code==200
    assert act(client_for,'store.met',case,'cancel',path,'Joint investigation found goods on a second truck').status_code==200
    assert receipt(client_for,sent,'5').status_code==201


def test_transferred_grn_lot_retains_supplier_credit_provenance_without_source_access(seeded,client_for):
    from procurement.tests.test_purchase_returns import inspected
    from procurement.purchase_returns import _credit_unit
    lot=inspected(client_for,'transfer-provenance');obj=dispatched(client_for,lot)
    r=receipt(client_for,obj,'18');r=post_receipt(client_for,r.data)
    dest=StockLot.objects.get(pk=r['lines'][0]['destinationLotId'])
    assert dest.origin_receipt_line.pk==lot.receipt_line_id
    assert _credit_unit(dest)==_credit_unit(lot)
    c=client_for('store.met');sources=c.get('/api/v1/purchase-returns/sources').data['items']
    assert any(l['lotId']==str(dest.pk) for l in sources)
    r=c.post('/api/v1/purchase-returns',{'vendorId':str(lot.receipt_line.receipt.gate.po.vendor_id),'reason':'Surplus transferred steel returned to supplier','lines':[{'lotId':str(dest.pk),'condition':'accepted','qty':'1'}]},format='json')
    assert r.status_code==201,r.data
    assert r.data['lines'][0]['grnId'] is None  # provenance isn't source-project access
    assert c.get(f'/api/v1/goods-receipts/{lot.receipt_line.receipt_id}').status_code==404
    assert available(dest)==17


@pytest.mark.django_db(transaction=True)
def test_parallel_transfer_reservations_and_receipts_cannot_overbook(seeded,client_for):
    from concurrent.futures import ThreadPoolExecutor
    from django.db import close_old_connections
    from rest_framework.test import APIClient
    lot=opening(client_for)
    dest=Bin.objects.get(warehouse__project__code='MET',code='RECEIVING')
    def command(actor,path,data):
        close_old_connections()
        try:
            c=APIClient();c.force_authenticate(User.objects.get(username=actor));r=c.post(path,data,format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()));return r.status_code,r.data
        finally:close_old_connections()
    payload={'destinationBinId':str(dest.pk),'reason':'Parallel load','lines':[{'lotId':str(lot.pk),'qty':'70'}]}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _:command('store.sky',BASE,payload),range(2)))
    assert sorted(r[0] for r in results)==[201,409],results
    obj=next(r[1] for r in results if r[0]==201)
    act(client_for,'store.sky',obj,'submit');obj=act(client_for,'checker.sky',obj,'approve').data
    proof(client_for,obj,'materialtransfer','store.sky');obj=send(client_for,obj)
    payload={'expectedVersion':obj['version'],'receiptRef':'PARALLEL-COUNT','note':'Counted physical unloading','lines':[{'transferLineId':obj['lines'][0]['id'],'qty':'50','condition':'accepted'}]}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _:command('store.met',f"{BASE}/{obj['id']}/receipts",payload),range(2)))
    assert sorted(r[0] for r in results)==[201,409],results
    assert TransferReceipt.objects.count()==1
    assert balance(lot,'accepted')==30


def test_site_scope_query_parity_and_origin_approval_ceiling(seeded,client_for):
    from core.models import Site
    from iam.models import RoleAssignment
    lot=opening(client_for)
    lot.site=Site.objects.get(project__code='SKY',code='S1');lot.save(update_fields=['site'])
    obj=create(client_for,lot).data;m=MaterialTransfer.objects.get(pk=obj['id'])
    m.destination_site=Site.objects.get(project__code='MET',code='DEPOT');m.save(update_fields=['destination_site'])
    assignment=RoleAssignment.objects.get(user__username='store.sky',role_id='STORE_KEEPER')
    assignment.all_projects=True;assignment.save(update_fields=['all_projects'])
    assignment.sites.set([Site.objects.get(project__code='SKY',code='S2')])
    authz=Authz(User.objects.get(username='store.sky'))
    assert not authz.can('material_transfer','view',m).allowed
    assert not MaterialTransfer.objects.filter(authz.scope_q('material_transfer')).filter(pk=m.pk).exists()
    assignment.sites.clear()
    assert act(client_for,'store.sky',obj,'submit').status_code==200
    checker=RoleAssignment.objects.get(user__username='checker.sky',role_id='STORE_CHECKER')
    checker.amount_ceiling=Decimal('1');checker.save(update_fields=['amount_ceiling'])
    r=act(client_for,'checker.sky',obj,'approve')
    assert r.status_code==403 and r.data['code']=='OVER_THRESHOLD',r.data
    checker.amount_ceiling=None;checker.save(update_fields=['amount_ceiling'])
    assert act(client_for,'checker.sky',obj,'approve').status_code==200
