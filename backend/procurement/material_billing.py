"""PR-10: accepted-GRN invoice matching and independently approved AP obligations.

Lock order: PO -> vendor -> GRN lines -> bill. No stock location / lot locks here.
Quantity claims survive commercial holds; rejected/cancelled/reversed bills release them.
"""
from core.services import business_date
import re
from decimal import Decimal
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from core.services import DomainError, Forbidden, check_version, next_document_no
from vendors.models import Vendor
from workflow import engine
from .models import (MaterialBill,MaterialBillLine,MaterialBillMatch,MaterialBillReversal,
    ProcurementApEvent,InvoiceMatchPolicy,GoodsReceiptLine,PurchaseOrder)
from .receipts import require,changed,evidence
from .purchase_orders import money
from .billing_entitlements import posted_base,accepted_base

ZERO=Decimal('0')
EXCLUDED=['cancelled','rejected','reversed']
EDITABLE=['draft','returned','on_hold','rejected']


def q(v):return f'{Decimal(v).normalize():f}'
def key(v):return re.sub(r'[^A-Z0-9]','',v.upper())
def policy(entity):
    p=InvoiceMatchPolicy.objects.filter(entity=entity).first()
    return {'version':p.version if p else 0,'rateTolerancePct':q(p.rate_tolerance_pct if p else 0),
        'taxToleranceAmount':q(p.tax_tolerance_amount if p else 0),'freightToleranceAmount':q(p.freight_tolerance_amount if p else 0),
        'additionalChargeLimit':q(p.additional_charge_limit if p else 0),'normalization':'uppercase_alphanumeric_v1'}


def _lock(vendor_id,line_ids,bill=None):
    ids=set(line_ids)
    if bill:ids.update(bill.lines.values_list('receipt_line_id',flat=True))
    qs=GoodsReceiptLine.objects.filter(pk__in=ids).select_related('receipt__gate__po','schedule__line','item','uom')
    rows=list(qs)
    if len(rows)!=len(ids):raise DomainError('Select existing posted receipt lines',code='INVALID_GRN_LINE')
    po_ids=sorted({r.receipt.gate.po_id for r in rows},key=str)
    list(PurchaseOrder.objects.select_for_update().filter(pk__in=po_ids).order_by('pk'))
    Vendor.objects.select_for_update().get(pk=vendor_id)
    list(GoodsReceiptLine.objects.select_for_update().filter(pk__in=ids).order_by('pk'))
    # Re-read after locks: receipt, schedule and released PO quantities must be current.
    return {r.pk:r for r in qs.all()}


def _scope(obj,rows,authz):
    for row in rows:
        r=row.receipt;po=r.gate.po
        if (r.org_id,r.entity_id,r.project_id,r.site_id)!=(obj.org_id,obj.entity_id,obj.project_id,obj.site_id) or po.vendor_id!=obj.vendor_id:
            raise DomainError('Every GRN must belong to this vendor, entity, project and site',code='GRN_SCOPE_MISMATCH')
        if not authz.can('material_bill','create_draft',r).allowed:raise DomainError('Receipt is outside billing authority',code='GRN_SCOPE_MISMATCH',status=403)
        if r.status!='posted' or not row.schedule_id or row.schedule.line.po_id!=po.pk or row.schedule.line.item_id!=row.item_id:
            raise DomainError('Only posted, scheduled PO materials can be invoiced',code='INVALID_GRN_LINE')


def _fields(obj,data):
    allowed=['invoice_no','invoice_date','due_date','notes','exception_reason','additional_charges','charge_reason','retention_override','retention_reason','tds_amount','tds_reference','invoice_reviewed']
    for field in allowed:
        if field in data:setattr(obj,field,data[field])
    obj.invoice_no=obj.invoice_no.strip();obj.invoice_key=key(obj.invoice_no)
    if not obj.invoice_key or obj.invoice_date>business_date():raise DomainError('Enter a supplier invoice number and a non-future date',code='INVALID_INVOICE')
    if obj.due_date and obj.due_date<obj.invoice_date:raise DomainError('Due date precedes invoice date')
    if min(obj.additional_charges,obj.tds_amount,obj.retention_override or ZERO)<0:raise DomainError('Charges and deductions cannot be negative')
    if obj.additional_charges and not obj.charge_reason.strip():raise DomainError('Explain additional charges')
    if obj.retention_override is not None and not obj.retention_reason.strip():raise DomainError('Explain the retention override')
    if obj.tds_amount and not obj.tds_reference.strip():raise DomainError('Record the reviewed withholding basis/reference')
    if MaterialBill.objects.filter(entity_id=obj.entity_id,vendor_id=obj.vendor_id,invoice_key=obj.invoice_key).exclude(pk=obj.pk).exists():
        raise DomainError('This vendor invoice is already registered in this entity',code='DUPLICATE_VENDOR_INVOICE',status=409)


def _lines(obj,data,rows):
    if not data or len(data)>100 or len({r['receipt_line_id'] for r in data})!=len(data):raise DomainError('Allocate 1–100 distinct GRN lines')
    obj.lines.all().delete()
    for d in data:
        if d['qty']<=0 or min(d['rate'],d.get('freight',ZERO),d.get('cgst',ZERO),d.get('sgst',ZERO),d.get('igst',ZERO))<0:raise DomainError('Invoice quantities must be positive; amounts non-negative')
        MaterialBillLine.objects.create(bill=obj,receipt_line=rows[d['receipt_line_id']],**{k:v for k,v in d.items() if k!='receipt_line_id'})


def match(obj,user):
    """Persist facts and exceptions even on hold; re-run under the same vendor lock at posting."""
    p=policy(obj.entity);obj.policy_snapshot=p;flags=[];commercial=False;retention=ZERO
    totals={k:ZERO for k in ['subtotal','freight','cgst','sgst','igst']}
    for ln in obj.lines.select_related('receipt_line__receipt__gate__po','receipt_line__schedule__line'):
        row=ln.receipt_line;po=row.receipt.gate.po;pol=row.schedule.line
        factor=posted_base(row)/row.qty
        accepted=accepted_base(row)/factor
        claimed=MaterialBillLine.objects.filter(receipt_line=row).exclude(bill=obj).exclude(bill__status__in=EXCLUDED).aggregate(q=Sum('qty'))['q'] or ZERO
        po_claimed=MaterialBillLine.objects.filter(receipt_line__schedule__line=pol).exclude(bill=obj).exclude(bill__status__in=EXCLUDED).aggregate(q=Sum('qty'))['q'] or ZERO
        own_po=obj.lines.filter(receipt_line__schedule__line=pol).aggregate(q=Sum('qty'))['q'] or ZERO
        expected_freight=money(pol.freight*ln.qty/pol.released_qty) if pol.released_qty else ZERO
        expected_tax=money(money(ln.qty*pol.rate)*pol.tax_pct/100)
        if po.igst:expected={'cgst':ZERO,'sgst':ZERO,'igst':expected_tax}
        else:
            half=money(expected_tax/2);expected={'cgst':half,'sgst':expected_tax-half,'igst':ZERO}
        lf=[]
        if po.status not in ['released','closed','short_closed']:lf.append('PO_NOT_RELEASED')
        if ln.qty>max(accepted-claimed,ZERO):lf.append('ACCEPTED_QTY_EXCEEDED')
        if own_po+po_claimed>pol.released_qty:lf.append('ORDERED_QTY_EXCEEDED')
        rate_delta=abs(ln.rate-pol.rate)
        if rate_delta>(abs(pol.rate)*Decimal(p['rateTolerancePct'])/100):lf.append('RATE_TOLERANCE')
        if abs(ln.freight-expected_freight)>Decimal(p['freightToleranceAmount']):lf.append('FREIGHT_TOLERANCE')
        for tax in expected:
            if abs(getattr(ln,tax)-expected[tax])>Decimal(p['taxToleranceAmount']):lf.append(tax.upper()+'_TOLERANCE')
        variance=bool(rate_delta or ln.freight!=expected_freight or any(getattr(ln,t)!=expected[t] for t in expected))
        commercial=commercial or variance
        ln.amount=money(ln.qty*ln.rate)
        totals['subtotal']+=ln.amount
        for t in ['freight','cgst','sgst','igst']:totals[t]+=getattr(ln,t)
        retention+=money((ln.amount+ln.freight)*po.retention_pct/100)
        ln.match_snapshot={'poId':str(po.pk),'poNo':po.document_no,'grnId':str(row.receipt_id),'grnNo':row.receipt.document_no,
            'orderedQty':q(pol.released_qty),'receivedQty':q(row.qty),'acceptedQty':q(accepted),'otherInvoiceQty':q(claimed),
            'availableQty':q(max(accepted-claimed,ZERO)),'invoiceQty':q(ln.qty),'baseFactor':q(factor),'poRate':q(pol.rate),
            'expectedFreight':q(expected_freight),'expectedTax':{k:q(v) for k,v in expected.items()},'flags':lf,'commercialVariance':variance}
        ln.save(update_fields=['amount','match_snapshot'])
        flags.extend({'lineId':str(ln.pk),'code':f} for f in lf)
    if obj.additional_charges>Decimal(p['additionalChargeLimit']):flags.append({'code':'ADDITIONAL_CHARGE_TOLERANCE'})
    commercial=commercial or bool(obj.additional_charges or obj.retention_override is not None or obj.tds_amount)
    if commercial and not obj.exception_reason.strip():flags.append({'code':'REVIEW_EXPLANATION_REQUIRED'})
    for k,v in totals.items():setattr(obj,k,money(v))
    obj.gross=money(sum(totals.values())+obj.additional_charges)
    obj.retention_amount=obj.retention_override if obj.retention_override is not None else retention
    obj.net_payable=money(obj.gross-obj.retention_amount-obj.tds_amount)
    if obj.net_payable<0:flags.append({'code':'DEDUCTIONS_EXCEED_INVOICE'})
    obj.match_flags=flags
    MaterialBillMatch.objects.create(bill=obj,version=obj.version,data={'flags':flags,'policy':p,'gross':q(obj.gross),
        'retention':q(obj.retention_amount),'tds':q(obj.tds_amount),'netPayable':q(obj.net_payable),'commercialVariance':commercial,
        'lines':[dict(id=str(x.pk),**x.match_snapshot) for x in obj.lines.all()]},actor=user)
    return flags,commercial


@transaction.atomic
def create(user,*,vendor,lines,authz,invoice_file=None,invoice_file_version=None,**data):
    rows=_lock(vendor.pk,[r['receipt_line_id'] for r in lines])
    if not rows:raise DomainError('Allocate accepted GRN lines')
    first=next(iter(rows.values())).receipt
    obj=MaterialBill(org_id=first.org_id,entity_id=first.entity_id,project_id=first.project_id,site_id=first.site_id,vendor=vendor,created_by=user,updated_by=user)
    require(authz,obj,'create_draft');_scope(obj,rows.values(),authz);_fields(obj,data)
    obj.document_no=next_document_no(obj.entity,obj.DOC_TYPE);obj.save()
    if invoice_file is not None:
        from files.models import FileObject
        from core.services import audit
        f=FileObject.objects.select_for_update().filter(pk=invoice_file,uploaded_by=user,entity_id=obj.entity_id,org_id=obj.org_id,status='complete',is_removed=False,owner_type='',owner_id=None).first()
        if not f:raise Forbidden('Select your completed, unlinked supplier invoice upload in this entity')
        check_version(f,invoice_file_version);f.owner_type=obj._meta.label_lower;f.owner_id=obj.pk;f.doc_type='invoice';f.owner_revision=obj.version;f.version+=1;f.save(update_fields=['owner_type','owner_id','doc_type','owner_revision','version'])
        audit('material_bill.invoice_attached',obj,actor=user,data={'fileId':str(f.pk),'checksum':f.checksum_sha256})
    _lines(obj,lines,rows);flags,_=match(obj,user);obj.status='on_hold' if flags else 'draft';changed(obj,user,'create');return obj


@transaction.atomic
def update(user,bill,expected_version,*,lines=None,authz,**data):
    rows=_lock(bill.vendor_id,[r['receipt_line_id'] for r in lines] if lines is not None else [],bill)
    obj=MaterialBill.objects.select_for_update().get(pk=bill.pk);check_version(obj,expected_version);require(authz,obj,'edit_draft')
    if obj.status not in EDITABLE:raise DomainError('Invoice cannot be edited',code='NOT_EDITABLE',status=409)
    _scope(obj,rows.values(),authz);_fields(obj,data)
    if lines is not None:_lines(obj,lines,rows)
    flags,_=match(obj,user);obj.status='on_hold' if flags else 'draft';changed(obj,user,'update',obj.exception_reason);return obj


def post_event(obj,user,reversal=None):
    if reversal:
        original=ProcurementApEvent.objects.get(bill=obj,kind='post')
        entries=[{'account':r['account'],'debit':r['credit'],'credit':r['debit']} for r in original.entries]
    else:
        entries=[{'account':a,'debit':q(d),'credit':q(c)} for a,d,c in [
            ('goods_grni',obj.subtotal+obj.freight+obj.additional_charges,ZERO),('input_cgst',obj.cgst,ZERO),
            ('input_sgst',obj.sgst,ZERO),('input_igst',obj.igst,ZERO),('vendor_payable',ZERO,obj.net_payable),
            ('retention_payable',ZERO,obj.retention_amount),('withholding_payable',ZERO,obj.tds_amount)] if d or c]
    event=ProcurementApEvent.objects.create(bill=obj,reversal=reversal,kind='reverse' if reversal else 'post',
        source_key=f'material_bill:{reversal.pk if reversal else obj.pk}:{"reverse" if reversal else "post"}',entries=entries,
        debit_total=sum(Decimal(r['debit']) for r in entries),credit_total=sum(Decimal(r['credit']) for r in entries),actor=user)
    from core.services import emit
    emit('procurement.ap_obligation',event.source_key,{'id':str(event.pk),'billId':str(obj.pk),'kind':event.kind,'entries':entries})
    return event


@transaction.atomic
def transition(user,bill,action,expected_version,note='',authz=None):
    _lock(bill.vendor_id,[],bill);obj=MaterialBill.objects.select_for_update().get(pk=bill.pk)
    check_version(obj,expected_version)
    if action in ['match','submit'] and obj.status in EDITABLE:
        require(authz,obj,'submit' if action=='submit' else 'edit_draft')
        flags,_=match(obj,user)
        if flags:obj.status='on_hold'
        elif action=='submit':
            if not obj.invoice_reviewed:raise DomainError('Review the invoice, quantities, tax and OCR proposals before submission',code='INVOICE_REVIEW_REQUIRED')
            if not evidence(obj).exists():raise DomainError('Attach the supplier invoice before submission',code='INVOICE_REQUIRED')
            engine.submit(obj,user,amount=obj.gross);obj.status='in_review'
        else:obj.status='draft'
    elif action in ['approve','return','reject'] and obj.status=='in_review':
        task,reason=engine.eligible_task(obj,user,authz)
        if not task:raise Forbidden('You cannot decide this invoice',code=reason)
        if action=='approve':
            require(authz,obj,'approve');flags,commercial=match(obj,user)
            if flags:
                # Preserve the new hold and cancel the approval route instead of rolling match facts back.
                engine.cancel(obj);obj.status='on_hold';changed(obj,user,'match_hold');return obj
            if commercial and not note.strip():raise DomainError('Finance checker must explain deductions and commercial differences',code='FINANCE_REVIEW_NOTE_REQUIRED')
        outcome=engine.decide(obj,user,action,note,authz=authz)
        if outcome=='approved':
            obj.status='posted';obj.posted_at=timezone.now();post_event(obj,user)
            from .rates import record_bill;record_bill(obj)
        elif outcome in ['returned','rejected']:obj.status=outcome
    elif action=='cancel' and obj.status in EDITABLE:
        require(authz,obj,'edit_draft')
        if not note.strip():raise DomainError('Cancellation reason required')
        obj.status='cancelled'
    else:raise DomainError('Invalid invoice transition',code='INVALID_TRANSITION',status=409)
    changed(obj,user,action,note);return obj


@transaction.atomic
def reverse_create(user,bill,expected_version,*,reason,authz):
    _lock(bill.vendor_id,[],bill);bill=MaterialBill.objects.select_for_update().get(pk=bill.pk)
    check_version(bill,expected_version);require(authz,bill,'create_draft')
    if bill.status!='posted' or bill.reversals.exclude(status__in=['rejected','cancelled']).exists():raise DomainError('Only a posted invoice without an open reversal may be reversed',code='REVERSAL_NOT_AVAILABLE',status=409)
    if not reason.strip():raise DomainError('Reversal reason required')
    obj=MaterialBillReversal.objects.create(org_id=bill.org_id,entity_id=bill.entity_id,project_id=bill.project_id,site_id=bill.site_id,
        bill=bill,reason=reason,created_by=user,updated_by=user,document_no=next_document_no(bill.entity,'MBREV'))
    engine.submit(obj,user,amount=bill.gross);obj.status='in_review';changed(obj,user,'reversal_requested',reason);changed(bill,user,'reversal_requested',reason);return obj


@transaction.atomic
def reverse_decide(user,reversal,action,expected_version,note='',authz=None):
    _lock(reversal.bill.vendor_id,[],reversal.bill)
    bill=MaterialBill.objects.select_for_update().get(pk=reversal.bill_id)
    obj=MaterialBillReversal.objects.select_for_update().get(pk=reversal.pk);check_version(obj,expected_version)
    if obj.status!='in_review' or action not in ['approve','reject','return']:raise DomainError('Invalid reversal decision',code='INVALID_TRANSITION',status=409)
    if not note.strip():raise DomainError('Finance reversal finding required')
    outcome=engine.decide(obj,user,action,note,authz=authz)
    if outcome=='approved':
        if bill.status!='posted':raise DomainError('Invoice is no longer posted',status=409)
        post_event(bill,user,obj);bill.status='reversed';obj.status='posted';changed(bill,user,'reversed',obj.reason)
    elif outcome in ['returned','rejected']:obj.status='rejected' # fresh reviewed request retains original history
    changed(obj,user,action,note);return obj
