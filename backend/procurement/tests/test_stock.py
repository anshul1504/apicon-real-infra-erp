"""PR-11: checker openings, snapshot counts and live-bin archive protection."""
from decimal import Decimal
import pytest
from django.utils import timezone
from masters.models import Bin,Item
from procurement.models import StockLot,StockEvent
from procurement.receipts import balance
pytestmark=pytest.mark.django_db


def adjustment(client_for,kind='opening',lot=None,count='100',key=None):
    import uuid
    b=Bin.objects.get(warehouse__project__code='SKY',code='RECEIVING');i=Item.objects.get(code='STL-TMT25')
    data={'binId':str(b.pk),'itemId':str(i.pk),'kind':kind,'countedQty':count,'unitCost':'100','reason':'Signed opening stock sheet',
        'batch':'OPEN-01','heat':'HEAT-OPEN'}
    if lot:data['lotId']=str(lot.pk)
    return client_for('store.sky').post('/api/v1/stock-adjustments',data,format='json',HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()))


def at(c,obj,action,note=''):
    d=c.get(f"/api/v1/stock-adjustments/{obj['id']}").data
    return c.post(f"/api/v1/stock-adjustments/{obj['id']}/transitions",{'expectedVersion':d['version'],'action':action,'note':note},format='json')


def opening(client_for,count='100'):
    r=adjustment(client_for,count=count);assert r.status_code==201,r.data
    at(client_for('store.sky'),r.data,'submit');p=at(client_for('checker.sky'),r.data,'approve');assert p.status_code==200,p.data
    return StockLot.objects.get()


def test_opening_count_and_live_bin_archive(seeded,client_for):
    lot=opening(client_for);assert balance(lot,'accepted')==100
    b=lot.bin;admin=client_for('superadmin')
    r=admin.delete(f'/api/v1/settings/foundation/bins/{b.pk}',{'expectedVersion':b.version,'reason':'Close bin'},format='json')
    assert r.status_code==409 and r.data['code']=='LIVE_STOCK'
    assert admin.patch(f'/api/v1/settings/foundation/bins/{b.pk}',{'expectedVersion':b.version,'is_active':False},format='json').data['code']=='LIVE_STOCK'
    wh=b.warehouse
    assert admin.patch(f'/api/v1/settings/foundation/warehouses/{wh.pk}',{'expectedVersion':wh.version,'status':'closed'},format='json').data['code']=='LIVE_STOCK'
    c=adjustment(client_for,'count',lot,'90').data
    assert c['snapshotQty']=='100' and c['snapshotAt']
    at(client_for('store.sky'),c,'submit');assert at(client_for('checker.sky'),c,'approve').status_code==200
    assert balance(lot,'accepted')==90
    assert at(client_for('checker.sky'),c,'approve').status_code==409


def test_count_snapshot_stale_scope_invalid_and_closed_bin(seeded,client_for):
    lot=opening(client_for)
    c=adjustment(client_for,'count',lot,'95').data
    StockEvent.objects.create(lot=lot,condition='accepted',qty=1,unit_cost=100,source_key='test:intervening',actor=lot.created_by)
    at(client_for('store.sky'),c,'submit')
    assert at(client_for('checker.sky'),c,'approve').data['code']=='STALE_COUNT'
    assert balance(lot,'accepted')==101
    assert client_for('eng.met').get(f'/api/v1/stock-lots/{lot.pk}').status_code==404
    assert adjustment(client_for,count='-1').status_code==422
    lot.bin.is_active=False;lot.bin.save()
    assert adjustment(client_for,count='2').data['code']=='LOCATION_CLOSED'


def test_reorder_rule_version_and_fifo_policy(seeded,client_for):
    lot=opening(client_for);s=client_for('store.sky')
    import uuid
    key=str(uuid.uuid4());data={'binId':str(lot.bin_id),'itemId':str(lot.item_id),'reorderQty':'120','lotPolicy':'fifo'}
    r=s.post('/api/v1/stock-rules',data,format='json',HTTP_IDEMPOTENCY_KEY=key)
    assert r.status_code==201,r.data
    assert r.data['reorderRequired'] and r.data['available']=='100'
    assert s.post('/api/v1/stock-rules',data,format='json',HTTP_IDEMPOTENCY_KEY=key).data==r.data
    assert s.patch(f"/api/v1/stock-rules/{r.data['id']}",{'expectedVersion':999,'reorderQty':'80','lotPolicy':'manual'},format='json').data['code']=='STALE_VERSION'
    changed=s.patch(f"/api/v1/stock-rules/{r.data['id']}",{'expectedVersion':r.data['version'],'reorderQty':'80','lotPolicy':'manual'},format='json')
    assert changed.status_code==200 and not changed.data['reorderRequired']


def test_posted_stock_events_are_append_only(seeded,client_for):
    from django.db import DatabaseError,transaction
    lot=opening(client_for)
    with pytest.raises(DatabaseError),transaction.atomic():
        StockEvent.objects.filter(lot=lot).update(qty=Decimal('999'))
    with pytest.raises(DatabaseError),transaction.atomic():
        StockEvent.objects.filter(lot=lot).delete()
    assert balance(lot,'accepted')==100
