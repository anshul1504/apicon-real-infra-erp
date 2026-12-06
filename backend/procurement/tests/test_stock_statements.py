"""PR-14 acceptance: exported opening + inward - outward exactly equals closing."""
import csv
import io
import uuid
from datetime import datetime,time,timedelta
from decimal import Decimal
from unittest.mock import patch
import pytest
from django.db import DatabaseError,transaction
from django.utils import timezone
from core.models import Project,Site
from core.services import business_date
from iam.models import RoleAssignment,User
from masters.models import Bin
from procurement.models import StockEvent,StockStatement,StockStatementRow,StockStatementMovement,StockReservationEvent
from procurement.receipts import balance
from procurement.tests.test_stock import opening
from procurement.tests.test_transfers import create as transfer_create,act as transfer_act,dispatched,receipt,post_receipt

pytestmark=pytest.mark.django_db(transaction=True)
BASE='/api/v1/stock-statements'


def generate(client_for,actor='store.sky',project='SKY',key=None,**extra):
    today=business_date();p=Project.objects.get(code=project)
    data={'projectId':str(p.pk),'fromDate':str(today.replace(day=1)),'asOfDate':str(today)};data.update(extra)
    return client_for(actor).post(BASE,data,format='json',HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()))


def rows(client_for,obj,actor='store.sky'):
    r=client_for(actor).get(f"{BASE}/{obj['id']}/rows");assert r.status_code==200,r.data
    return r.data['items']


def exported(client_for,obj,kind='balances',actor='store.sky'):
    r=client_for(actor).get(f"{BASE}/{obj['id']}/export?kind={kind}");assert r.status_code==200,getattr(r,'data',None)
    return list(csv.DictReader(io.StringIO(b''.join(r.streaming_content).decode('utf-8-sig'))))


def test_export_reconciles_each_frozen_row_and_ignores_later_inventory_changes(seeded,client_for):
    lot=opening(client_for);t=dispatched(client_for,lot)
    r=generate(client_for);assert r.status_code==201,r.data
    d=r.data;frozen=rows(client_for,d);assert any(x['kind']=='transit_out' and x['inTransitOutQty']=='20' for x in frozen)
    before=exported(client_for,d)
    for line in before:
        assert Decimal(line['openingQty'])+Decimal(line['inwardQty'])-Decimal(line['outwardQty'])==Decimal(line['closingQty'])
        assert Decimal(line['openingValue'])+Decimal(line['inwardValue'])-Decimal(line['outwardValue'])==Decimal(line['closingValue'])
    assert d['summary']['closingValue']=='8000' and d['summary']['inTransitOutValue']=='2000'
    StockEvent.objects.create(lot=lot,condition='accepted',qty=5,unit_cost=100,source_key='test:after-snapshot',actor=lot.created_by)
    assert balance(lot,'accepted')==85
    assert exported(client_for,d)==before and rows(client_for,d)==frozen
    movements=exported(client_for,d,'movements');assert not any(x['sourceKey']=='test:after-snapshot' for x in movements)
    line=next(x for x in frozen if x['kind']=='stock')
    drill=client_for('store.sky').get(f"{BASE}/{d['id']}/movements?row={line['id']}&ledger=stock").data['items']
    assert sum(Decimal(x['qty']) for x in drill)==80 and len(drill)==2
    with pytest.raises(DatabaseError),transaction.atomic():StockStatementRow.objects.filter(statement_id=d['id']).update(data={})
    with pytest.raises(DatabaseError),transaction.atomic():StockStatementMovement.objects.filter(statement_id=d['id']).delete()
    with pytest.raises(DatabaseError),transaction.atomic():StockStatement.objects.filter(pk=d['id']).update(summary={})


def test_historical_period_uses_local_day_boundaries_and_unknown_pretracking_holds(seeded,client_for):
    today=business_date();yesterday=today-timedelta(days=1)
    old=timezone.now()-timedelta(days=2)
    RoleAssignment.objects.all().update(valid_from=today-timedelta(days=30))
    with patch('django.utils.timezone.now',return_value=old):lot=opening(client_for)
    with patch('django.utils.timezone.now',return_value=old+timedelta(days=1)):
        StockEvent.objects.create(lot=lot,condition='accepted',qty=-20,unit_cost=100,source_key='test:historical-out',actor=lot.created_by)
    from procurement.stock_statements import IST
    for at,qty,key in [(datetime.combine(yesterday,time.min,tzinfo=IST),3,'boundary-in'),(datetime.combine(today,time.min,tzinfo=IST),999,'after-cutoff')]:
        with patch('django.utils.timezone.now',return_value=at):
            StockEvent.objects.create(lot=lot,condition='accepted',qty=qty,unit_cost=100,source_key='test:'+key,actor=lot.created_by)
    r=generate(client_for,fromDate=str(yesterday),asOfDate=str(yesterday));assert r.status_code==201,r.data
    line=next(x for x in rows(client_for,r.data) if x['kind']=='stock')
    assert line['openingQty']=='100' and line['inwardQty']=='3' and line['outwardQty']=='20' and line['closingQty']=='83'
    assert line['reservedQty'] is None and line['availableQty'] is None and not line['reservationKnown']
    assert r.data['summary']['unknownReservationRows']==1
    assert generate(client_for,asOfDate=str(today+timedelta(days=1))).data['code']=='INVALID_PERIOD'
    assert generate(client_for,fromDate=str(today),asOfDate=str(yesterday)).data['code']=='INVALID_PERIOD'


def test_reservation_amendment_release_history_and_frozen_available_balance(seeded,client_for):
    from procurement.stock import reserved
    t=timezone.now()+timedelta(seconds=10)
    with patch('django.utils.timezone.now',return_value=t):lot=opening(client_for)
    with patch('django.utils.timezone.now',return_value=t+timedelta(seconds=1)):
        held=transfer_create(client_for,lot,'30').data
    with patch('django.utils.timezone.now',return_value=t+timedelta(seconds=2)):
        d=generate(client_for).data
    line=next(x for x in rows(client_for,d) if x['kind']=='stock')
    assert line['closingQty']=='100' and line['reservedQty']=='30' and line['availableQty']=='70'
    with patch('django.utils.timezone.now',return_value=t+timedelta(seconds=3)):
        r=client_for('store.sky').patch(f"/api/v1/material-transfers/{held['id']}",{'expectedVersion':held['version'],'reason':'Reduced allocation','quantities':[{'lineId':held['lines'][0]['id'],'qty':'20'}]},format='json');assert r.status_code==200,r.data
    with patch('django.utils.timezone.now',return_value=t+timedelta(seconds=4)):
        smaller=generate(client_for).data
    assert next(x for x in rows(client_for,smaller) if x['kind']=='stock')['reservedQty']=='20'
    with patch('django.utils.timezone.now',return_value=t+timedelta(seconds=5)):
        assert transfer_act(client_for,'store.sky',r.data,'cancel').status_code==200
    with patch('django.utils.timezone.now',return_value=t+timedelta(seconds=6)):
        cleared=generate(client_for).data
    assert next(x for x in rows(client_for,cleared) if x['kind']=='stock')['reservedQty']=='0' and reserved(lot)==0
    assert next(x for x in rows(client_for,d) if x['kind']=='stock')['reservedQty']=='30'
    assert list(StockReservationEvent.objects.filter(lot=lot).order_by('at').values_list('qty',flat=True))==[30,-10,-20]
    with pytest.raises(DatabaseError),transaction.atomic():StockReservationEvent.objects.filter(lot=lot).update(qty=999)


def test_destination_transit_is_visible_without_source_inventory_and_partial_receipt_is_separate(seeded,client_for):
    lot=opening(client_for);t=dispatched(client_for,lot)
    before=generate(client_for,actor='store.met',project='MET');assert before.status_code==201,before.data
    rr=rows(client_for,before.data,'store.met');assert len(rr)==1 and rr[0]['kind']=='transit_in'
    assert rr[0]['inTransitInQty']=='20' and rr[0]['closingQty']=='0' and rr[0]['lotLink'] is None
    counted=receipt(client_for,t,'18');assert counted.status_code==201,counted.data
    post_receipt(client_for,counted.data)
    after=generate(client_for,actor='store.met',project='MET').data;rr=rows(client_for,after,'store.met')
    assert sum(Decimal(x['closingQty']) for x in rr if x['kind']=='stock')==18
    assert sum(Decimal(x['inTransitInQty']) for x in rr)==2
    assert after['summary']['closingValue']=='1800' and after['summary']['inTransitInValue']=='200'
    assert client_for('store.sky').get(f"{BASE}/{before.data['id']}").status_code==404
    assert client_for('vendor.western').get(f"{BASE}/{after['id']}/export").status_code==404


def test_cursor_csv_safety_scope_revocation_and_idempotent_replay(seeded,client_for):
    lot=opening(client_for);lot.item.name='=HYPERLINK("https://example.invalid")';lot.item.save(update_fields=['name'])
    key=str(uuid.uuid4());r=generate(client_for,key=key,includeZero=True);assert r.status_code==201,r.data
    d=r.data;assert generate(client_for,key=key,includeZero=True).json()==r.json()
    assert generate(client_for,key=key,includeZero=False).data['code']=='IDEMPOTENCY_CONFLICT'
    c=client_for('store.sky');first=c.get(f"{BASE}/{d['id']}/rows?limit=1").data;cursor=first['nextCursor'];assert cursor
    second=c.get(f"{BASE}/{d['id']}/rows?limit=1&cursor={cursor}").data
    assert first['items'][0]['id']!=second['items'][0]['id']
    assert c.get(f"{BASE}/{d['id']}/rows?cursor=tampered").data['code']=='INVALID_CURSOR'
    assert exported(client_for,d)[0]['item'].startswith("'=")
    assert generate(client_for,project='MET').status_code==403
    assignment=RoleAssignment.objects.get(user__username='store.sky',role_id='STORE_KEEPER');assignment.is_revoked=True;assignment.save(update_fields=['is_revoked'])
    assert generate(client_for,key=key,includeZero=True).status_code==404
    assert c.get(f"{BASE}/{d['id']}/export").status_code==404


def test_cross_site_saved_snapshot_is_rechecked_before_read_or_export(seeded,client_for):
    lot=opening(client_for);s1=Site.objects.get(project__code='SKY',code='S1');s2=Site.objects.get(project__code='SKY',code='S2')
    lot.site=s1;lot.save(update_fields=['site'])
    d=generate(client_for).data
    assignment=RoleAssignment.objects.get(user__username='store.sky',role_id='STORE_KEEPER');assignment.sites.set([s2])
    c=client_for('store.sky')
    assert c.get(f"{BASE}/{d['id']}").status_code==404
    assert c.get(f"{BASE}/{d['id']}/export").status_code==404
    assert not c.get(BASE).data['items']
    assignment.sites.set([s1]);assert c.get(f"{BASE}/{d['id']}").status_code==200


def test_repeatable_read_snapshot_does_not_mix_a_concurrent_writer(seeded,client_for,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from django.db import close_old_connections
    from procurement import stock_statements as svc
    lot=opening(client_for);created=Event();commit=Event();done=Event()
    def writer():
        close_old_connections()
        try:
            with transaction.atomic():
                StockEvent.objects.create(lot_id=lot.pk,condition='accepted',qty=50,unit_cost=100,source_key='test:concurrent-statement',actor_id=lot.created_by_id)
                created.set();assert commit.wait(15)
            done.set()
        finally:close_old_connections()
    original=svc._stock_events
    def read(lots,cutoff):
        commit.set();assert done.wait(15)
        return original(lots,cutoff)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(writer);assert created.wait(15);monkeypatch.setattr(svc,'_stock_events',read)
        r=generate(client_for);future.result();assert r.status_code==201,r.data
    assert next(x for x in rows(client_for,r.data) if x['kind']=='stock')['closingQty']=='100'
    assert balance(lot,'accepted')==150
    monkeypatch.setattr(svc,'_stock_events',original)
    assert next(x for x in rows(client_for,generate(client_for).data) if x['kind']=='stock')['closingQty']=='150'


def test_batch_heat_lot_filters_units_and_valuation_residuals_remain_explicit(seeded,client_for):
    from masters.models import Item
    from procurement.models import StockLot
    lot=opening(client_for)
    item=Item.objects.get(code='BRG-ELASTO')
    other=StockLot.objects.create(org=lot.org,entity=lot.entity,project=lot.project,bin=lot.bin,item=item,uom=item.base_uom,
        document_no='LOT-UNIT-NOS',batch='BEARING-01',heat='H-NOS',status='accepted',created_by=lot.created_by,updated_by=lot.created_by)
    StockEvent.objects.create(lot=other,condition='accepted',qty=3,unit_cost=Decimal('0.333333'),source_key='test:nos-opening',actor=lot.created_by)
    d=generate(client_for).data
    assert {u['uom'] for u in d['summary']['units']}=={lot.uom.code,item.base_uom.code}
    chosen=generate(client_for,lotId=str(other.pk),batch='BEARING-01',heat='H-NOS').data
    rr=rows(client_for,chosen);assert len(rr)==1 and rr[0]['lotId']==str(other.pk) and rr[0]['closingValue']=='0.999999'
    StockEvent.objects.create(lot=other,condition='accepted',qty=-3,unit_cost=Decimal('0.3'),source_key='test:nos-out',actor=lot.created_by)
    residual=generate(client_for,lotId=str(other.pk)).data;rr=rows(client_for,residual)
    assert rr[0]['closingQty']=='0' and rr[0]['closingValue']=='0.099999' and rr[0]['valuationResidual']
    assert residual['summary']['valuationResidualRows']==1
    csv=exported(client_for,residual)[0]
    assert Decimal(csv['inwardValue'])-Decimal(csv['outwardValue'])==Decimal(csv['closingValue'])
    assert not rows(client_for,generate(client_for,batch='NO-SUCH-BATCH').data)
