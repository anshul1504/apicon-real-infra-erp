"""PR-12: reservations, recipient handover and partial return reconcile batch + WBS."""
from decimal import Decimal
import pytest
from core.models import Project
from iam.models import User
from procurement.models import MaterialRequest,MaterialRequestLine,StockEvent,ConsumptionEvent
from procurement.receipts import balance
from procurement.stock import available,reserved
from procurement.tests.test_stock import opening
pytestmark=pytest.mark.django_db


def demand(client_for,qty='100'):
    from projects.models import WbsNode
    p=Project.objects.get(code='SKY');u=User.objects.get(username='eng.sky')
    m=MaterialRequest.objects.create(org=p.org,entity=p.entity,project=p,status='approved',need_by=__import__('django.utils.timezone',fromlist=['localdate']).localdate(),created_by=u,updated_by=u,document_no='MR-ISSUE-TEST')
    from masters.models import Item
    i=Item.objects.get(code='STL-TMT25')
    l=MaterialRequestLine.objects.create(request=m,line_no=1,item=i,uom=i.base_uom,wbs=WbsNode.objects.filter(project=p).first(),qty=qty,approved_qty=qty)
    return m,l


def reserve(client_for,lot,line,qty='20',key=None):
    import uuid
    line.request.refresh_from_db()
    return client_for('store.sky').post('/api/v1/material-issues',{'requestLineId':str(line.pk),'lotId':str(lot.pk),'qty':qty,
        'recipientId':str(User.objects.get(username='eng.sky').pk),'expectedVersion':line.request.version},format='json',HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()))


def it(c,i,action,version=None,note=''):
    d=c.get(f"/api/v1/material-issues/{i['id']}").data
    return c.post(f"/api/v1/material-issues/{i['id']}/transitions",{'expectedVersion':version if version is not None else d['version'],'action':action,'note':note},format='json')


def test_issue_partial_return_reconciles_lot_and_wbs(seeded,client_for):
    lot=opening(client_for);m,line=demand(client_for);s=client_for('store.sky');recipient=client_for('eng.sky')
    r=reserve(client_for,lot,line);assert r.status_code==201,r.data
    i=r.data;assert balance(lot,'accepted')==100 and reserved(lot)==20 and available(lot)==80
    assert it(s,i,'confirm').status_code==403
    posted=it(recipient,i,'confirm');assert posted.status_code==200,posted.data
    assert balance(lot,'accepted')==80 and reserved(lot)==0
    assert it(recipient,i,'confirm').status_code==409
    line.refresh_from_db();assert line.issued_qty==20 and line.reserved_qty==0
    import uuid
    return_key=str(uuid.uuid4())
    return_payload={'expectedVersion':posted.data['version'],'qty':'5','condition':'accepted','reason':'Unused steel returned'}
    ret=s.post(f"/api/v1/material-issues/{i['id']}/returns",return_payload,format='json',HTTP_IDEMPOTENCY_KEY=return_key)
    replay=s.post(f"/api/v1/material-issues/{i['id']}/returns",return_payload,format='json',HTTP_IDEMPOTENCY_KEY=return_key)
    assert replay.status_code==201 and replay.json()==ret.json()

    assert ret.status_code==201,ret.data
    checker=client_for('checker.sky');rid=ret.data['id']
    result=checker.post(f'/api/v1/material-returns/{rid}/transitions',{'action':'approve','expectedVersion':ret.data['version'],'note':'Inspected; dry and undamaged steel'},format='json')
    assert result.status_code==200,result.data
    assert balance(lot,'accepted')==85
    line.refresh_from_db();assert line.issued_qty==15
    assert sum(ConsumptionEvent.objects.values_list('qty',flat=True))==15
    assert sum(ConsumptionEvent.objects.values_list('amount',flat=True))==1500
    assert checker.post(f'/api/v1/material-returns/{rid}/transitions',{'action':'approve','expectedVersion':result.data['version'],'note':'Retry'},format='json').status_code==409
    cur=s.get(f"/api/v1/material-issues/{i['id']}").data
    assert s.post(f"/api/v1/material-issues/{i['id']}/returns",{'expectedVersion':cur['version'],'qty':'16','condition':'accepted','reason':'Too much'},format='json').data['code']=='OVER_RETURN'


def test_no_quarantine_issue_scope_stale_and_cancel(seeded,client_for):
    lot=opening(client_for);m,line=demand(client_for)
    StockEvent.objects.create(lot=lot,condition='accepted',qty=-100,unit_cost=100,source_key='test:accepted-out',actor=lot.created_by)
    StockEvent.objects.create(lot=lot,condition='quarantine',qty=100,unit_cost=100,source_key='test:quarantine-in',actor=lot.created_by)
    assert reserve(client_for,lot,line).data['code']=='INSUFFICIENT_STOCK'
    StockEvent.objects.create(lot=lot,condition='accepted',qty=50,unit_cost=100,source_key='test:usable',actor=lot.created_by)
    i=reserve(client_for,lot,line).data
    assert client_for('eng.met').get(f"/api/v1/material-issues/{i['id']}").status_code==404
    assert it(client_for('eng.sky'),i,'confirm',version=999).data['code']=='STALE_VERSION'
    assert reserve(client_for,lot,line,'40').data['code']=='INSUFFICIENT_STOCK'
    assert it(client_for('store.sky'),i,'cancel',note='Pour postponed').status_code==200
    assert available(lot)==50 and reserved(lot)==0
    line.refresh_from_db();assert line.reserved_qty==0 and line.issued_qty==0


@pytest.mark.django_db(transaction=True)
def test_concurrent_reservations_cannot_overdraw(seeded,client_for):
    from concurrent.futures import ThreadPoolExecutor
    from django.db import close_old_connections
    from rest_framework.test import APIClient
    import uuid
    lot=opening(client_for);m,line=demand(client_for)
    user=User.objects.get(username='store.sky');recipient=User.objects.get(username='eng.sky')
    payload={'requestLineId':str(line.pk),'lotId':str(lot.pk),'qty':'80','recipientId':str(recipient.pk),'expectedVersion':m.version}
    def attempt(_):
        close_old_connections()
        try:
            c=APIClient();c.force_authenticate(user)
            r=c.post('/api/v1/material-issues',payload,format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
            return r.status_code
        finally:close_old_connections()
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(attempt,range(2)))
    assert sorted(results)==[201,409],results
    assert available(lot)==20 and reserved(lot)==80


def test_base_uom_conversion_and_weighted_average_return_cost(seeded,client_for):
    from masters.models import Uom,UomConversion
    from procurement.models import StockLot
    from procurement.tests.test_stock import adjustment,at
    lot=opening(client_for);m,line=demand(client_for,'100000')
    kg=Uom.objects.get(code='KG');line.uom=kg;line.save()
    UomConversion.objects.create(item=lot.item,from_uom=kg,to_uom=lot.uom,factor=Decimal('.001'))
    # A second approved opening adds the same material at a different cost.
    data={'binId':str(lot.bin_id),'itemId':str(lot.item_id),'kind':'opening','countedQty':'100','unitCost':'200','reason':'Second signed opening','batch':'OPEN-02','heat':'HEAT02'}
    a=client_for('store.sky').post('/api/v1/stock-adjustments',data,format='json').data
    at(client_for('store.sky'),a,'submit');assert at(client_for('checker.sky'),a,'approve').status_code==200
    issue=reserve(client_for,lot,line,'10').data
    line.refresh_from_db();assert line.reserved_qty==10000  # request KG, lot MT
    posted=it(client_for('eng.sky'),issue,'confirm').data
    assert Decimal(posted['unitCost'])==150
    line.refresh_from_db();assert line.issued_qty==10000
    ret=client_for('store.sky').post(f"/api/v1/material-issues/{issue['id']}/returns",{'expectedVersion':posted['version'],'qty':'.5','condition':'accepted','reason':'Unused'},format='json').data
    result=client_for('checker.sky').post(f"/api/v1/material-returns/{ret['id']}/transitions",{'expectedVersion':ret['version'],'action':'approve','note':'Inspected usable'},format='json')
    assert result.status_code==200,result.data
    line.refresh_from_db();assert line.issued_qty==9500 and balance(lot,'accepted')==Decimal('90.5')
    assert sum(ConsumptionEvent.objects.values_list('amount',flat=True))==1425


def test_assistant_store_records_respect_scope(seeded,client_for):
    from assistant.tools import run
    lot=opening(client_for)
    assert run(User.objects.get(username='eng.met'),'search_store_records',{'kind':'stock'})==[]
    rows=run(User.objects.get(username='store.sky'),'search_store_records',{'kind':'stock'})
    assert rows[0]['available']=='100' and rows[0]['link'].endswith(str(lot.pk))
    assert run(User.objects.get(username='vendor.western'),'search_store_records',{'kind':'stock'})==[]


def test_returnable_material_out_register(seeded,client_for):
    lot=opening(client_for);m,line=demand(client_for)
    MaterialRequestLine.objects.filter(pk=line.pk).update(usage='non_consumable')
    i=reserve(client_for,lot,line,qty='5').data
    s=client_for('store.sky')
    assert s.get('/api/v1/material-issues/returnable').data['count']==0  # reserved only: not out yet
    assert it(client_for('eng.sky'),i,'confirm').status_code==200
    out=s.get('/api/v1/material-issues/returnable').data
    assert out['count']==1 and out['items'][0]['outstanding']=='5' and out['items'][0]['holder']
