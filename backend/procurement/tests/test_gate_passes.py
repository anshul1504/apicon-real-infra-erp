"""PR-13 acceptance: a used physical pass cannot effect a second entry / exit."""
import uuid
from datetime import timedelta
import pytest
from django.utils import timezone
from django.db import DatabaseError,transaction
from procurement.models import MaterialGatePass,GateMovementEvent,GateEntry,StockEvent,PurchaseReturnCredit
from procurement.receipts import balance
from procurement.tests.test_stock import opening
from procurement.tests.test_transfers import create as transfer_create,act as transfer_act,proof
from procurement.tests.test_receipts import released

pytestmark=pytest.mark.django_db
BASE='/api/v1/gate-passes'


def make(client_for,obj,kind='transfer_out',actor='store.sky',key=None,**extra):
    data={'sourceType':kind,'sourceId':obj['id'],'expectedSourceVersion':obj['version'],
          'vehicle':'MH04GTP1301','driverName':'Demo Gate Driver','driverIdentity':'DL-LAST-1301',
          'movementRef':'MOV-'+uuid.uuid4().hex[:8],'validFrom':(timezone.now()-timedelta(minutes=1)).isoformat(),
          'validUntil':(timezone.now()+timedelta(hours=4)).isoformat(),'purpose':'Authorised project material movement'}
    if kind=='po_in':data['challanDate']=timezone.localdate().isoformat()
    data.update(extra)
    return client_for(actor).post(BASE,data,format='json',HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()))


def act(client_for,p,action,actor='store.sky',note='Gate authority checked',version=None):
    c=client_for(actor);d=c.get(f"{BASE}/{p['id']}").data
    return c.post(f"{BASE}/{p['id']}/transitions",{'expectedVersion':version or d['version'],'action':action,'note':note},format='json')


def active(client_for,p,maker='store.sky',checker='checker.sky'):
    r=act(client_for,p,'submit',maker);assert r.status_code==200,r.data
    r=act(client_for,p,'approve',checker);assert r.status_code==200,r.data
    assert r.data['status']=='active';return r.json()


def verify(client_for,p,actor='gate.sky',key=None,**extra):
    data={'expectedVersion':p['version'],'vehicle':p['vehicle'],'driverName':p['driverName'],'driverIdentity':p['driverIdentity'],
          'direction':p['direction'],'note':'Physical load, vehicle, driver ID and gate direction verified'}
    data.update(extra)
    return client_for(actor).post(f"{BASE}/{p['id']}/verify",data,format='json',HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()))


def approved_transfer(client_for):
    lot=opening(client_for);r=transfer_create(client_for,lot);assert r.status_code==201,r.data
    assert transfer_act(client_for,'store.sky',r.data,'submit').status_code==200
    r=transfer_act(client_for,'checker.sky',r.data,'approve');assert r.status_code==200,r.data
    return lot,r.data


def test_used_outward_transfer_pass_cannot_post_a_second_movement(seeded,client_for):
    lot,t=approved_transfer(client_for);r=make(client_for,t);assert r.status_code==201,r.data
    p=active(client_for,r.data)
    assert balance(lot,'accepted')==100
    assert verify(client_for,p).data['code']=='GATE_PROOF_REQUIRED'
    proof(client_for,p,'materialgatepass','gate.sky')
    key=str(uuid.uuid4());r=verify(client_for,p,key=key);assert r.status_code==200,r.data
    assert r.data['status']=='consumed' and balance(lot,'accepted')==80
    assert verify(client_for,p,key=key).json()==r.json()
    assert verify(client_for,r.data).status_code==200
    assert GateMovementEvent.objects.count()==1
    assert StockEvent.objects.filter(source_key__startswith='transfer_out:').count()==1
    with pytest.raises(DatabaseError),transaction.atomic():GateMovementEvent.objects.all().delete()
    assert client_for('store.sky').get(f"/api/v1/material-transfers/{t['id']}").data['status']=='dispatched'


def test_po_inward_pass_creates_one_min_with_photos_without_posting_inventory(seeded,client_for):
    po=released(client_for,'gate-po');r=make(client_for,po,'po_in',movementRef='DC-GTP-001');assert r.status_code==201,r.data
    p=active(client_for,r.data);proof(client_for,p,'materialgatepass','gate.sky')
    r=verify(client_for,p);assert r.status_code==200,r.data
    assert r.data['resultLink'].startswith('/procurement/grn/gate/')
    arrival=GateEntry.objects.get();assert arrival.challan_key=='DCGTP001' and arrival.vehicle==p['vehicle']
    from procurement.receipts import evidence
    assert evidence(arrival).filter(content_type='image/png').exists()
    assert not StockEvent.objects.exists()
    assert verify(client_for,r.data).status_code==200 and GateEntry.objects.count()==1
    duplicate=make(client_for,po,'po_in',movementRef='dc gtp 001')
    assert duplicate.status_code==409 and duplicate.data['code']=='DUPLICATE_CHALLAN',duplicate.data


def test_guard_identity_window_direction_scope_and_independent_roles(seeded,client_for):
    lot,t=approved_transfer(client_for);r=make(client_for,t);assert r.status_code==201,r.data
    p=r.data
    assert client_for('gate.sky').patch(f"{BASE}/{p['id']}",{},format='json').status_code==422
    assert act(client_for,p,'submit',version=999).data['code']=='STALE_VERSION'
    assert verify(client_for,p).status_code==403
    p=active(client_for,p);proof(client_for,p,'materialgatepass','gate.sky')
    for change in [{'vehicle':'WRONG'},{'driverName':'Different driver'},{'driverIdentity':'Different ID'},{'direction':'inward'}]:
        assert verify(client_for,p,**change).data['code']=='PASS_IDENTITY_MISMATCH'
    assert client_for('gate.met').get(f"{BASE}/{p['id']}").status_code==404
    assert client_for('vendor.western').get(f"{BASE}/{p['id']}").status_code==404
    assert client_for('gate.met').get(BASE).data['items']==[]
    model=MaterialGatePass.objects.get(pk=p['id']);model.valid_from=timezone.now()-timedelta(hours=2);model.valid_until=timezone.now()-timedelta(hours=1);model.save()
    assert verify(client_for,p).data['code']=='PASS_EXPIRED'
    assert balance(lot,'accepted')==100 and not GateMovementEvent.objects.exists()


def test_active_amendment_requires_new_approval_cancel_and_consumed_immutable(seeded,client_for):
    lot,t=approved_transfer(client_for);p=active(client_for,make(client_for,t).data)
    data={k:p[k] for k in ['vehicle','driverName','driverIdentity','movementRef','validFrom','validUntil','purpose']}
    data.update(expectedVersion=p['version'],vehicle='MH04CHANGED',reason='Replacement vehicle following breakdown')
    guard=client_for('gate.sky').patch(f"{BASE}/{p['id']}",data,format='json')
    assert guard.status_code==403
    r=client_for('store.sky').patch(f"{BASE}/{p['id']}",data,format='json');assert r.status_code==200,r.data
    assert r.data['status']=='draft'
    assert verify(client_for,r.data).status_code==403
    p=active(client_for,r.data);proof(client_for,p,'materialgatepass','gate.sky')
    used=verify(client_for,p);assert used.status_code==200,used.data
    data['expectedVersion']=used.data['version']
    assert client_for('store.sky').patch(f"{BASE}/{p['id']}",data,format='json').status_code==409
    assert act(client_for,used.data,'cancel').status_code==409
    assert len(used.data['approvals'])==2
    from core.models import AuditEvent
    assert AuditEvent.objects.filter(object_id=p['id'],action='gate_pass.before_amendment').exists()


def test_destination_entry_is_separate_from_actual_receipt_and_double_authority_is_blocked(seeded,client_for):
    lot,t=approved_transfer(client_for);p=active(client_for,make(client_for,t).data);proof(client_for,p,'materialgatepass','gate.sky')
    assert verify(client_for,p).status_code==200
    t=client_for('store.met').get(f"/api/v1/material-transfers/{t['id']}").data
    wrong=make(client_for,t,'transfer_in',actor='store.sky',vehicle=t['vehicle'])
    assert wrong.status_code==403
    r=make(client_for,t,'transfer_in',actor='store.met',vehicle=t['vehicle']);assert r.status_code==201,r.data
    assert make(client_for,t,'transfer_in',actor='store.met',vehicle=t['vehicle']).data['code']=='DUPLICATE_GATE_AUTHORITY'
    p=active(client_for,r.data,'store.met','checker.met');proof(client_for,p,'materialgatepass','gate.met')
    r=verify(client_for,p,'gate.met');assert r.status_code==200,r.data
    from procurement.models import StockLot
    assert not StockLot.objects.filter(project__code='MET').exists()
    assert client_for('store.met').get(f"/api/v1/material-transfers/{t['id']}").data['lines'][0]['inTransit']=='20'
    assert GateMovementEvent.objects.count()==2


def test_supplier_return_gate_adapter_posts_one_exit_and_one_credit_case(seeded,client_for):
    from procurement.tests.test_purchase_returns import inspected,create_return,approve_return,make_pass
    lot=inspected(client_for,'generic-return');r=approve_return(client_for,create_return(client_for,lot).data)
    legacy=make_pass(client_for,r).data
    r=make(client_for,legacy,'supplier_return',vehicle=legacy['vehicle'],driverName=legacy['driverName'],movementRef=legacy['dispatchRef'],validFrom=legacy['validFrom'],validUntil=legacy['validUntil'])
    assert r.status_code==201,r.data
    p=active(client_for,r.data);proof(client_for,p,'materialgatepass','gate.sky')
    r=verify(client_for,p);assert r.status_code==200,r.data
    assert balance(lot,'rejected')==1 and PurchaseReturnCredit.objects.count()==1
    assert verify(client_for,r.data).status_code==200
    assert StockEvent.objects.filter(source_key__startswith='purchase_return:').count()==1


def test_pass_approval_sod_ceiling_guard_separation_stale_source_and_cancellation(seeded,client_for):
    from iam.models import User,RoleAssignment
    from decimal import Decimal
    lot,t=approved_transfer(client_for);p=make(client_for,t).data
    assert act(client_for,p,'submit').status_code==200
    original=RoleAssignment.objects.get(user__username='checker.sky',role_id='STORE_CHECKER')
    clone=RoleAssignment.objects.get(pk=original.pk);clone.pk=None;clone.user=User.objects.get(username='store.sky');clone.all_projects=True;clone.save()
    assert act(client_for,p,'approve','store.sky').data['code']=='SELF_APPROVAL'
    original.amount_ceiling=Decimal('1');original.save(update_fields=['amount_ceiling'])
    assert act(client_for,p,'approve','checker.sky').data['code']=='OVER_THRESHOLD'
    original.amount_ceiling=None;original.save(update_fields=['amount_ceiling'])
    p=act(client_for,p,'approve','checker.sky').data
    guard=RoleAssignment.objects.get(user__username='gate.sky',role_id='GATE_OPERATOR')
    guard.pk=None;guard.user=User.objects.get(username='checker.sky');guard.all_projects=True;guard.save()
    proof(client_for,p,'materialgatepass','gate.sky')
    assert verify(client_for,p,'checker.sky').data['code']=='SELF_GATE_VERIFICATION'
    from procurement.models import MaterialTransfer
    model=MaterialTransfer.objects.get(pk=t['id']);model.version+=1;model.save(update_fields=['version'])
    assert verify(client_for,p).data['code']=='STALE_SOURCE'
    assert act(client_for,p,'cancel',note='Load plan changed; reissue after correction').status_code==200
    assert verify(client_for,client_for('gate.sky').get(f"{BASE}/{p['id']}").data).status_code==403
    assert balance(lot,'accepted')==100 and not GateMovementEvent.objects.exists()
    latest=client_for('store.sky').get(f"/api/v1/material-transfers/{t['id']}").data
    assert make(client_for,latest).status_code==201


@pytest.mark.django_db(transaction=True)
def test_parallel_guards_record_one_gate_event_and_one_stock_dispatch(seeded,client_for):
    from concurrent.futures import ThreadPoolExecutor
    from django.db import close_old_connections
    from rest_framework.test import APIClient
    from iam.models import User
    lot,t=approved_transfer(client_for);p=active(client_for,make(client_for,t).data);proof(client_for,p,'materialgatepass','gate.sky')
    payload={'expectedVersion':p['version'],'vehicle':p['vehicle'],'driverName':p['driverName'],'driverIdentity':p['driverIdentity'],'direction':p['direction'],'note':'Concurrent physical exit verified'}
    def run(_):
        close_old_connections()
        try:
            c=APIClient();c.force_authenticate(User.objects.get(username='gate.sky'));r=c.post(f"{BASE}/{p['id']}/verify",payload,format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()));return r.status_code,r.data
        finally:close_old_connections()
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(run,range(2)))
    assert sorted(r[0] for r in results)==[200,409],results
    assert GateMovementEvent.objects.count()==1 and balance(lot,'accepted')==80
    assert StockEvent.objects.filter(source_key__startswith='transfer_out:').count()==1
