"""PR-10 acceptance: rejected/already-invoiced quantity is held, never posted to AP."""
import uuid
from decimal import Decimal
import pytest
from django.utils import timezone
from procurement.models import MaterialBill,ProcurementApEvent,ReceiptAcceptanceEvent,QualityInspection
from procurement.tests.test_purchase_returns import inspected
from procurement.tests.test_raw_quality import save,qt,certificate
from procurement.tests.test_issues import demand,reserve,it

pytestmark=pytest.mark.django_db


def invoice(client_for,lot,qty='10',number='INV/001',**extra):
    row=lot.receipt_line;po=row.receipt.gate.po;pol=row.schedule.line;q=Decimal(qty)
    freight=(pol.freight*q/pol.released_qty).quantize(Decimal('.01'))
    tax=(q*pol.rate*pol.tax_pct/100).quantize(Decimal('.01'))
    half=(tax/2).quantize(Decimal('.01'))
    line={'receiptLineId':str(row.pk),'qty':qty,'rate':str(pol.rate),'freight':str(freight),
        'cgst':'0' if po.igst else str(half),'sgst':'0' if po.igst else str(tax-half),'igst':str(tax) if po.igst else '0'}
    data={'vendorId':str(po.vendor_id),'invoiceNo':number,'invoiceDate':str(timezone.localdate()),'invoiceReviewed':True,'lines':[line]}
    data.update(extra)
    return client_for('accounts').post('/api/v1/material-bills',data,format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))


def act(client_for,d,action,user='accounts',note=''):
    c=client_for(user);now=c.get(f"/api/v1/material-bills/{d['id']}").data
    return c.post(f"/api/v1/material-bills/{d['id']}/transitions",{'expectedVersion':now['version'],'action':action,'note':note},format='json')


def attachment(client_for,d):
    import io
    from PIL import Image
    from django.core.files.uploadedfile import SimpleUploadedFile
    c=client_for('accounts');b=io.BytesIO();Image.new('RGB',(20,20),'white').save(b,format='PNG')
    r=c.post('/api/v1/files/uploads',{'entityId':d['entityId'],'ownerType':'procurement.materialbill','ownerId':d['id'],'operationId':str(uuid.uuid4()),'file':SimpleUploadedFile('invoice.png',b.getvalue(),content_type='image/png')},format='multipart')
    assert r.status_code==201,r.data
    f=r.data;assert c.post(f"/api/v1/files/{f['id']}/complete",{'expectedVersion':f['version'],'checksum':f['checksum']},format='json').status_code==200


def test_rejected_and_already_invoiced_quantities_raise_match_exceptions(seeded,client_for):
    lot=inspected(client_for,'bill-acceptance') # 30 received; 21 accepted, 6 rejected, 3 held
    assert ReceiptAcceptanceEvent.objects.get().qty==21
    bad=invoice(client_for,lot,'25');assert bad.status_code==201,bad.data
    assert bad.data['status']=='on_hold' and 'ACCEPTED_QTY_EXCEEDED' in [f['code'] for f in bad.data['flags']]
    assert act(client_for,bad.data,'submit').data['status']=='on_hold'
    assert ProcurementApEvent.objects.count()==0
    assert act(client_for,bad.data,'cancel',note='Rejected quantity removed').status_code==200
    first=invoice(client_for,lot,'15','INV-002');assert first.status_code==201,first.data
    assert first.data['status']=='draft',first.data
    second=invoice(client_for,lot,'7','INV-003');assert second.status_code==201,second.data
    assert second.data['status']=='on_hold'
    assert 'ACCEPTED_QTY_EXCEEDED' in [f['code'] for f in second.data['flags']]
    assert second.data['lines'][0]['match']['otherInvoiceQty']=='15'
    assert ProcurementApEvent.objects.count()==0


def test_invoice_approval_balanced_ap_reversal_and_duplicate_normalization(seeded,client_for):
    lot=inspected(client_for,'bill-post');r=invoice(client_for,lot);assert r.status_code==201,r.data;d=r.data
    assert act(client_for,d,'submit').data['code']=='INVOICE_REQUIRED'
    attachment(client_for,d)
    assert act(client_for,d,'submit').data['status']=='in_review'
    assert act(client_for,d,'approve').status_code==403
    posted=act(client_for,d,'approve','finance.checker');assert posted.status_code==200,posted.data
    assert posted.data['status']=='posted'
    e=ProcurementApEvent.objects.get();assert e.debit_total==e.credit_total==Decimal(posted.data['gross'])
    assert act(client_for,d,'approve','finance.checker').status_code==409
    dup=invoice(client_for,lot,'1',' inv - 001 ');assert dup.status_code==409 and dup.data['code']=='DUPLICATE_VENDOR_INVOICE'
    c=client_for('accounts');r=c.post(f"/api/v1/material-bills/{d['id']}/reverse",{'expectedVersion':posted.data['version'],'reason':'Supplier withdrew this invoice'},format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert r.status_code==201,r.data;rev=r.data['reversals'][0]
    result=client_for('finance.checker').post(f"/api/v1/material-bills/{d['id']}/reversal-decision",{'reversalId':rev['id'],'expectedVersion':rev['version'],'action':'approve','note':'Withdrawal checked; no payment processed'},format='json')
    assert result.status_code==200,result.data;assert result.data['status']=='reversed'
    reverse=ProcurementApEvent.objects.get(kind='reverse')
    assert reverse.debit_total==e.credit_total
    assert reverse.entries==[{'account':r['account'],'debit':r['credit'],'credit':r['debit']} for r in e.entries]
    assert invoice(client_for,lot,'10','INV-REPLACEMENT').data['status']=='draft'
    assert invoice(client_for,lot,'1','INV001').data['code']=='DUPLICATE_VENDOR_INVOICE'


def test_issued_and_reinspected_returns_do_not_create_new_invoice_entitlement(seeded,client_for):
    lot=inspected(client_for,'bill-reinspection');_,line=demand(client_for)
    line.item=lot.item;line.uom=lot.uom;line.save(update_fields=['item','uom'])
    issued=reserve(client_for,lot,line,'10').data
    result=it(client_for('eng.sky'),issued,'confirm');assert result.status_code==200,result.data
    # Physical issue does not destroy original vendor entitlement.
    assert invoice(client_for,lot,'10','ISSUED-BILL').data['status']=='draft'
    ret=client_for('store.sky').post(f"/api/v1/material-issues/{issued['id']}/returns",{'expectedVersion':result.data['version'],'qty':'5','condition':'quarantine','reason':'Wet stock needs independent reinspection'},format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert ret.status_code==201,ret.data
    r=client_for('checker.sky').post(f"/api/v1/material-returns/{ret.data['id']}/transitions",{'expectedVersion':ret.data['version'],'action':'approve','note':'Quarantine condition checked'},format='json')
    assert r.status_code==200,r.data
    inspection=QualityInspection.objects.get(source_kind='return')
    assert inspection.source_pool_qty==5
    assert save(client_for('qa.sky'),inspection,acceptedQty='5',rejectedQty='0',heldQty='0').status_code==200
    certificate(client_for,inspection);assert qt(client_for('qa.sky'),inspection,'submit').status_code==200
    assert qt(client_for('qa.lead'),inspection,'approve').status_code==200
    assert sum(ReceiptAcceptanceEvent.objects.values_list('qty',flat=True))==21
    assert ReceiptAcceptanceEvent.objects.count()==1


def test_billing_scope_stale_and_policy_authority(seeded,client_for):
    lot=inspected(client_for,'bill-security');d=invoice(client_for,lot).data
    assert client_for('eng.met').get(f"/api/v1/material-bills/{d['id']}").status_code==404
    assert client_for('vendor.western').get('/api/v1/material-bills').data['items']==[]
    assert client_for('accounts').patch(f"/api/v1/material-bills/{d['id']}",{'expectedVersion':999,'notes':'stale'},format='json').data['code']=='STALE_VERSION'
    body={'entityId':d['entityId'],'expectedVersion':0,'rateTolerancePct':'1','taxToleranceAmount':'0.02','freightToleranceAmount':'1','additionalChargeLimit':'0','reason':'Signed invoice matching controls'}
    assert client_for('accounts').post('/api/v1/material-bills/policy',body,format='json').status_code==403
    r=client_for('finance.checker').post('/api/v1/material-bills/policy',body,format='json');assert r.status_code==200,r.data
    assert r.data['version']==1
    assert client_for('finance.checker').post('/api/v1/material-bills/policy',body,format='json').data['code']=='STALE_VERSION'
