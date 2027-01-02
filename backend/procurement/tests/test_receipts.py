"""PR-06 acceptance: reasoned partial receipt and pre-post duplicate challan detection."""
import io
from decimal import Decimal
from PIL import Image
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from core.models import Project
from masters.models import Bin
from procurement.models import PurchaseOrder, StockLot, QualityInspection, StockEvent
from procurement.tests.test_po import _approved_award, _po, _pt, _committed

pytestmark = pytest.mark.django_db


def released(client_for, key='receipt'):
    a,g,w=_approved_award(client_for,key)
    b=client_for('buyer');p=_po(b,a,w).data
    _pt(b,p['id'],'submit');return _pt(client_for('proc.approver'),p['id'],'approve').data


def arrival(client_for,p,dc='DC-001'):
    c=client_for('gate.sky')
    g=c.post('/api/v1/gate-entries',{'poId':p['id'],'vehicle':'MH01AB1234','challanNo':dc,'challanDate':timezone.localdate().isoformat()},format='json')
    assert g.status_code==201,g.data
    g=g.data
    image=io.BytesIO();Image.new('RGB',(10,10)).save(image,format='PNG')
    import uuid
    f=c.post('/api/v1/files/uploads',{'entityId':g['entityId'],'ownerType':'procurement.gateentry','ownerId':g['id'],
        'operationId':str(uuid.uuid4()),'file':SimpleUploadedFile('challan.png',image.getvalue(),content_type='image/png')},format='multipart')
    assert f.status_code==201,f.data
    done=c.post(f"/api/v1/files/{f.data['id']}/complete",{'expectedVersion':f.data['version'],'checksum':f.data['checksum']},format='json')
    assert done.status_code==200,done.data
    return g


def receipt(client_for,p,dc='DC-001',qty='10',reason='Truck balance follows'):
    g=arrival(client_for,p,dc)
    s=client_for('store.sky');src=s.get(f"/api/v1/goods-receipts/{g['id']}/arrival-sources").data
    return s.post('/api/v1/goods-receipts',{'gateId':g['id'],'partialReason':reason,'exceptionReason':'Delivery verified',
        'lines':[{'scheduleId':src['schedules'][0]['id'],'itemId':src['schedules'][0]['itemId'],'binId':src['bins'][0]['id'],
                  'qty':qty,'batch':'B-001','heat':'H-001'}]},format='json')


def rt(c,r,action,note='',version=None):
    v=c.get(f"/api/v1/goods-receipts/{r['id']}").data['version'] if version is None else version
    return c.post(f"/api/v1/goods-receipts/{r['id']}/transitions",{'action':action,'expectedVersion':v,'note':note},format='json')


def test_partial_receipt_quarantine_and_duplicate_before_posting(seeded,client_for):
    p=released(client_for);s=client_for('store.sky');checker=client_for('checker.sky')
    assert receipt(client_for,p,'DC-NO-REASON',reason='').status_code==422
    r=receipt(client_for,p).data
    assert rt(s,r,'submit').status_code==200
    assert rt(checker,r,'approve').data['status']=='posted'
    assert PurchaseOrder.objects.get(pk=p['id']).lines.first().received_qty==10
    assert StockLot.objects.count()==1 and QualityInspection.objects.count()==1
    assert StockEvent.objects.get().condition=='quarantine'
    assert rt(checker,r,'approve').status_code==409
    dupe=receipt(client_for,p,'dc / 001').data
    assert 'DUPLICATE_CHALLAN' in dupe['flags']
    assert rt(s,dupe,'submit').data['code']=='DUPLICATE_CHALLAN'
    assert StockEvent.objects.count()==1
    portal=client_for('vendor.western').get(f"/api/v1/portal/purchase-orders/{p['id']}")
    assert portal.data['receipts'][0]['status'] in ('posted','draft')


def test_receipt_invalid_scope_stale_and_short_close(seeded,client_for):
    p=released(client_for,'r-scope');s=client_for('store.sky');r=receipt(client_for,p).data
    assert client_for('eng.met').get(f"/api/v1/goods-receipts/{r['id']}").status_code==404
    assert rt(s,r,'submit',version=999).data['code']=='STALE_VERSION'
    assert rt(s,r,'approve').status_code==409
    rt(s,r,'submit');rt(client_for('checker.sky'),r,'approve')
    b=client_for('buyer');cur=b.get(f"/api/v1/purchase-orders/{p['id']}").data
    assert b.post(f"/api/v1/purchase-orders/{p['id']}/close",{'expectedVersion':cur['version']},format='json').status_code==422
    closed=b.post(f"/api/v1/purchase-orders/{p['id']}/close",{'expectedVersion':cur['version'],'short':True,'note':'Remaining steel cancelled'},format='json')
    assert closed.status_code==200,closed.data
    assert closed.data['status']=='closed'
    assert abs(_committed(p['id']) - Decimal(p['total'])/6)<Decimal('.02')
    assert b.post(f"/api/v1/purchase-orders/{p['id']}/close",{'expectedVersion':cur['version'],'short':True,'note':'Retry'},format='json').status_code==409


def test_receipt_flags_and_invalid_inputs(seeded,client_for):
    p=released(client_for,'r-flags')
    r=receipt(client_for,p,'INV-2026','31').data
    assert {'DC_INVOICE_CONFUSION','OVER_TOLERANCE'} <= set(r['flags'])
    assert rt(client_for('store.sky'),r,'submit').status_code==200
    assert rt(client_for('checker.sky'),r,'approve').data['code']=='RECEIPT_FLAGS'
    assert rt(client_for('checker.sky'),r,'approve','Verified weighbridge excess').data['status']=='posted'
    assert receipt(client_for,p,'DC-ZERO','0').status_code==422


def test_gate_idempotency_self_approval_and_multiple_batches(seeded,client_for):
    import uuid
    from iam.models import RoleAssignment,User
    p=released(client_for,'r-multi');gate=client_for('gate.sky')
    payload={'poId':p['id'],'vehicle':'MH01','challanNo':'KEY-06','challanDate':timezone.localdate().isoformat()}
    key=str(uuid.uuid4())
    first=gate.post('/api/v1/gate-entries',payload,format='json',HTTP_IDEMPOTENCY_KEY=key)
    again=gate.post('/api/v1/gate-entries',payload,format='json',HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code==201 and first.data==again.data
    assert gate.post('/api/v1/gate-entries',{**payload,'vehicle':'MH02'},format='json',HTTP_IDEMPOTENCY_KEY=key).status_code==409
    r=receipt(client_for,p,'DC-MULTI').data;s=client_for('store.sky')
    from procurement.models import GoodsReceipt,GoodsReceiptLine
    obj=GoodsReceipt.objects.get(pk=r['id']);ln=obj.lines.first()
    GoodsReceiptLine.objects.create(receipt=obj,schedule=ln.schedule,item=ln.item,uom=ln.uom,qty=Decimal('5'),batch='B2',heat='H2',bin=ln.bin)
    rt(s,r,'submit')
    assignment=RoleAssignment.objects.get(user__username='checker.sky',role_id='STORE_CHECKER')
    assignment.pk=None;assignment.user=User.objects.get(username='store.sky');assignment.save();assignment.projects.set([Project.objects.get(code='SKY')])
    assert rt(s,r,'approve').data['code']=='SELF_APPROVAL'
    assert rt(client_for('checker.sky'),r,'approve').status_code==200
    assert PurchaseOrder.objects.get(pk=p['id']).lines.first().received_qty==15
    assert StockLot.objects.count()==2


def test_ocr_proposals_never_post_and_are_scoped(seeded,client_for,monkeypatch):
    from types import SimpleNamespace
    p=released(client_for,'ocr');g=arrival(client_for,p,'DC-OCR')
    from procurement.models import GateEntry
    item=GateEntry.objects.get(pk=g['id']).po.lines.first().item
    monkeypatch.setattr('procurement.challan_ocr.subprocess.run',lambda *a,**k:SimpleNamespace(stdout=f'{item.code} 10 MT'))
    out=client_for('store.sky').get(f"/api/v1/gate-entries/{g['id']}/ocr-proposals")
    assert out.status_code==200 and out.data['proposals'][0]['proposedQty']=='10'
    assert out.data['requiresHumanReview'] and StockEvent.objects.count()==0
    assert client_for('eng.met').get(f"/api/v1/gate-entries/{g['id']}/ocr-proposals").status_code==404


def test_po_without_site_receives_into_site_store(seeded,client_for):
    # Live gap: PO raised without a site could not be counted into the project's site store.
    from core.models import Site
    p=released(client_for,'sitestore')
    po=PurchaseOrder.objects.get(pk=p['id']);PurchaseOrder.objects.filter(pk=po.pk).update(site=None)
    site=Site.objects.filter(project_id=po.project_id).first() or Site.objects.create(project_id=po.project_id,code='S-E2E',name='Site store')
    b=Bin.objects.filter(warehouse__project_id=po.project_id,warehouse__status='active',is_active=True).select_related('warehouse').first()
    b.warehouse.site=site;b.warehouse.save(update_fields=['site'])
    r=receipt(client_for,p,dc='DC-SITE')
    assert r.status_code==201,r.data
    from procurement.models import GoodsReceipt
    assert GoodsReceipt.objects.get(pk=r.data['id']).site_id==site.pk


def test_self_approval_exception_per_person(seeded,client_for):
    # Client: one person (Hitesh) does store work alone for now; others keep maker-checker.
    from iam.models import RoleAssignment, User
    from core.models import AuditEvent
    p=released(client_for,'selfok')
    r=receipt(client_for,p,dc='DC-SELF');assert r.status_code==201,r.data
    s=client_for('store.sky');u=User.objects.get(username='store.sky')
    ra=RoleAssignment.objects.filter(user__username='store.sky').first()
    RoleAssignment.objects.create(user=u,role_id='STORE_CHECKER',org_id=ra.org_id,entity_id=ra.entity_id,all_projects=True)
    assert rt(s,r.data,'submit').status_code==200
    assert 'approve' not in s.get(f"/api/v1/goods-receipts/{r.data['id']}").data['permittedTransitions']  # rule still on
    User.objects.filter(pk=u.pk).update(self_approval_resources=['goods_receipt'])
    s=client_for('store.sky')
    assert 'approve' in s.get(f"/api/v1/goods-receipts/{r.data['id']}").data['permittedTransitions']
    a=rt(s,r.data,'approve');assert a.status_code==200,a.data
    assert AuditEvent.objects.filter(action='workflow.self_approval',object_id=r.data['id']).exists()


def test_grn_straight_from_pending_po_with_material_photos(seeded,client_for):
    # Client: store sees every PO awaiting material (who raised it, when due) and makes the GRN from it; photos on the GRN.
    import uuid
    p=released(client_for,'frompo')
    s=client_for('store.sky')
    pend=s.get('/api/v1/goods-receipts/pending-pos').data['items']
    row=next(x for x in pend if x['id']==p['id'])
    assert row['raisedBy'] and row['items'] and row['canReceive'] and 'expected' in row
    f=s.get(f"/api/v1/goods-receipts/po-form?po={p['id']}").data
    ln=f['lines'][0];assert ln['pending'] and 'spec' in ln and f['bins']
    r=s.post('/api/v1/goods-receipts/from-po',{'poId':p['id'],'vehicle':'mp09ab1234','challanNo':'DC-PO-1','challanDate':timezone.localdate().isoformat(),
        'partialReason':'Balance follows','lines':[{'scheduleId':ln['scheduleId'],'itemId':ln['itemId'],'binId':f['bins'][0]['id'],'qty':'5','batch':'DC-PO-1','heat':'H-9'}]},
        format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert r.status_code==201,r.data
    assert r.data['gate']['vehicle']=='MP09AB1234' and r.data['lines'][0]['heat']=='H-9'
    image=io.BytesIO();Image.new('RGB',(10,10)).save(image,format='PNG')
    up=s.post('/api/v1/files/uploads',{'entityId':r.data['entityId'],'ownerType':'procurement.goodsreceipt','ownerId':r.data['id'],
        'operationId':str(uuid.uuid4()),'file':SimpleUploadedFile('material.png',image.getvalue(),content_type='image/png')},format='multipart')
    assert up.status_code==201,up.data
    assert rt(s,r.data,'submit').status_code==200


def test_po_without_qc_goes_straight_to_stock(seeded,client_for):
    # Client: PO can say QC is not mandatory; GRN posting then accepts the batch without a QC step.
    from iam.models import RoleAssignment, User
    p=released(client_for,'noqc')
    PurchaseOrder.objects.filter(pk=p['id']).update(qc_required=False)
    r=receipt(client_for,p,dc='DC-NOQC');assert r.status_code==201,r.data
    u=User.objects.get(username='store.sky');ra=RoleAssignment.objects.filter(user=u).first()
    RoleAssignment.objects.create(user=u,role_id='STORE_CHECKER',org_id=ra.org_id,entity_id=ra.entity_id,all_projects=True)
    User.objects.filter(pk=u.pk).update(self_approval_resources=['goods_receipt'])
    s=client_for('store.sky')
    assert rt(s,r.data,'submit').status_code==200
    a=rt(s,r.data,'approve');assert a.status_code==200,a.data
    qa=QualityInspection.objects.get(lot__receipt_line__receipt_id=r.data['id'])
    assert qa.status=='posted' and qa.accepted_qty>0
    lot=qa.lot
    from django.db.models import Sum
    assert lot.events.filter(condition='accepted').aggregate(q=Sum('qty'))['q']==qa.accepted_qty
    assert (lot.events.filter(condition='quarantine').aggregate(q=Sum('qty'))['q'] or 0)==0


def _from_po(c,p,dc,qty='5'):
    import uuid
    f=c.get(f"/api/v1/goods-receipts/po-form?po={p['id']}");assert f.status_code==200,f.data
    ln=f.data['lines'][0]
    return c.post('/api/v1/goods-receipts/from-po',{'poId':p['id'],'vehicle':'MP09AB1234','challanNo':dc,'challanDate':timezone.localdate().isoformat(),
        'partialReason':'Balance follows','lines':[{'scheduleId':ln['scheduleId'],'itemId':ln['itemId'],'binId':f.data['bins'][0]['id'],'qty':qty,'batch':dc,'heat':'H-1'}]},
        format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))


def test_grn_posts_without_any_photo(seeded,client_for):
    # Client 2026-12-30: challan / material photos are optional at creation and at Approve & post.
    p=released(client_for,'nophoto');s=client_for('store.sky')
    r=_from_po(s,p,'DC-NOPHOTO');assert r.status_code==201,r.data
    assert rt(s,r.data,'submit').status_code==200
    a=rt(client_for('checker.sky'),r.data,'approve');assert a.status_code==200,a.data
    assert a.data['status']=='posted'


def test_returned_grn_create_again_on_same_po(seeded,client_for):
    # Returned GRN, vendor brings material again: 'redo' closes it (and its gate) and a fresh GRN is made on the same PO.
    from procurement.models import GoodsReceipt
    p=released(client_for,'redo');s=client_for('store.sky');checker=client_for('checker.sky')
    r=_from_po(s,p,'DC-REDO').data
    assert rt(s,r,'submit').status_code==200
    assert rt(checker,r,'return','Wrong quantity counted').data['status']=='returned'
    cur=s.get(f"/api/v1/goods-receipts/{r['id']}").data
    assert 'redo' in cur['permittedTransitions']
    row=next(x for x in s.get('/api/v1/goods-receipts/pending-pos').data['items'] if x['id']==p['id'])
    assert row['openGrn']['canRedo'] and row['openGrn']['version']==cur['version']
    done=rt(s,r,'redo');assert done.status_code==200,done.data
    assert done.data['status']=='cancelled' and done.data['gate']['status']=='cancelled'
    again=_from_po(s,p,'DC-REDO');assert again.status_code==201,again.data  # same challan: old GRN is cancelled, no duplicate
    assert 'DUPLICATE_CHALLAN' not in again.data['flags']
    assert GoodsReceipt.objects.filter(gate__po_id=p['id'],status='cancelled').count()==1


def test_create_grn_again_for_store_checker_not_purchase(seeded,client_for):
    # Client 2026-12-30: purchase must not get 'Create GRN again'; store keeper / store checker / admin do.
    p=released(client_for,'redo-pur');s=client_for('store.sky');checker=client_for('checker.sky');pur=client_for('proc.approver')
    r=_from_po(s,p,'DC-PUR').data
    rt(s,r,'submit');rt(checker,r,'return','Recount')
    pv=pur.get(f"/api/v1/goods-receipts/{r['id']}")
    assert pv.status_code in (200,404)
    if pv.status_code==200:
        assert 'redo' not in pv.data['permittedTransitions']
    assert rt(pur,r,'redo').status_code in (403,404)
    assert pur.get(f"/api/v1/goods-receipts/po-form?po={p['id']}").status_code==404
    assert _from_po_post_only(pur,p,'DC-PUR-X',s).status_code==404
    assert 'redo' in checker.get(f"/api/v1/goods-receipts/{r['id']}").data['permittedTransitions']
    assert rt(checker,r,'redo').status_code==200
    again=_from_po(checker,p,'DC-PUR-2');assert again.status_code==201,again.data
    assert 'submit' in again.data['permittedTransitions']
    assert rt(checker,again.data,'submit').data['status']=='in_review'


def _from_po_post_only(c,p,dc,store):
    import uuid
    f=store.get(f"/api/v1/goods-receipts/po-form?po={p['id']}").data;ln=f['lines'][0]  # valid body built from the store's form
    return c.post('/api/v1/goods-receipts/from-po',{'poId':p['id'],'vehicle':'MP09AB1234','challanNo':dc,'challanDate':timezone.localdate().isoformat(),
        'lines':[{'scheduleId':ln['scheduleId'],'itemId':ln['itemId'],'binId':f['bins'][0]['id'],'qty':'1','batch':dc}]},
        format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))


def test_gate_entry_detail_shows_receipt_lines(seeded,client_for):
    p=released(client_for,'gate-detail');s=client_for('store.sky')
    r=_from_po(s,p,'DC-GATE',qty='4').data
    g=s.get(f"/api/v1/gate-entries/{r['gate']['id']}").data
    assert g['createdAt'] and g['createdBy'] and g['receipt']['id']==r['id']
    assert g['receipt']['lines'][0]['qty']=='4' and g['vehicle']=='MP09AB1234'


def test_super_admin_approves_own_grn_through_both_stages(seeded,client_for):
    # Client 2027-01-02: super admin gets the GRN approve option even after making it / clearing stage 1.
    from iam.models import RoleAssignment, User
    p=released(client_for,'supergrn')
    r=receipt(client_for,p,dc='DC-SUPER');assert r.status_code==201,r.data
    s=client_for('store.sky');u=User.objects.get(username='store.sky')
    ra=RoleAssignment.objects.filter(user__username='store.sky').first()
    assert rt(s,r.data,'submit').status_code==200
    assert 'approve' not in s.get(f"/api/v1/goods-receipts/{r.data['id']}").data['permittedTransitions']
    RoleAssignment.objects.create(user=u,role_id='SUPER_ADMIN',org_id=ra.org_id,entity_id=ra.entity_id,all_projects=True)
    s=client_for('store.sky')
    assert 'approve' in s.get(f"/api/v1/goods-receipts/{r.data['id']}").data['permittedTransitions']
    for _ in range(3):  # every stage (receipt checker, then purchase verification where configured)
        a=rt(s,r.data,'approve');assert a.status_code==200,a.data
        if a.data['status']=='posted': break
    assert a.data['status']=='posted'
