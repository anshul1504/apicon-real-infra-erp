"""E2E-01 Demand to AP, one unbroken chain through the real APIs:
approved MR → approved indent → invited-vendor RFQ → normalised comparison → approved award → released PO → gate entry / DC →
GRN → QC (accepted / rejected / held) → stock → supplier invoice matched to accepted qty → approved payable (AP event → ledger)
→ partial payment → bank statement match → Tally export acknowledgement.
Variations covered here: QC rejection stays out of stock and out of AP, invoice above accepted qty is held, duplicate invoice is
refused, partial payment leaves the balance open, a second payment cannot exceed the payable."""
import uuid
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from accounting.models import BankMatch, SourceEvent, Voucher
from accounting.tests.test_ledger import code, ent
from accounting.tests.test_payments import ready
from core.services import business_date
from hr.tests.test_hr import go, key
from procurement.models import MaterialBill, ProcurementApEvent, ReceiptAcceptanceEvent, StockLot
from procurement.tests.test_material_billing import act as bill_act, attachment, invoice
from procurement.tests.test_purchase_returns import inspected

pytestmark = pytest.mark.django_db
TODAY = business_date()


def _pay(c, bill, amount, expect=201):
    r = c.post('/api/v1/vendor-payments', {'entityId': str(ent().pk), 'party': 'supplier', 'vendorId': str(bill.vendor_id), 'bankAccountId': code('3400'),
                                           'payDate': str(TODAY), 'mode': 'RTGS', 'lines': [{'billId': str(bill.pk), 'amount': str(amount)}]}, format='json', **key())
    assert r.status_code == expect, r.data
    return r.data


def _vp(c, d, path, **body):
    cur = c.get(f'/api/v1/vendor-payments/{d["id"]}').data
    r = c.post(f'/api/v1/vendor-payments/{d["id"]}/{path}', {'expectedVersion': cur['version'], **body}, format='json')
    assert r.status_code == 200, r.data
    return r.data


def test_e2e01_demand_to_ap_payment_bank_match_and_tally(seeded, client_for):
    # --- demand → sourcing → PO → receipt → QC: 30 received, 21 accepted, 6 rejected, 3 held
    lot = inspected(client_for, 'e2e01')
    po = lot.receipt_line.receipt.gate.po
    assert po.status == 'released' and po.award.status == 'approved'
    from procurement.models import Indent, MaterialRequest, Rfq
    assert MaterialRequest.objects.get().status == 'approved' and Indent.objects.get().status not in ('draft', 'in_review', 'rejected')
    assert Rfq.objects.get().status not in ('draft', 'cancelled')
    assert ReceiptAcceptanceEvent.objects.get().qty == 21  # only accepted qty becomes stock / AP entitlement
    lot.refresh_from_db()
    # --- invoice: above accepted qty is held, nothing reaches AP
    over = invoice(client_for, lot, '25', 'E2E/INV/OVER').data
    assert over['status'] == 'on_hold' and 'ACCEPTED_QTY_EXCEEDED' in [f['code'] for f in over['flags']]
    assert bill_act(client_for, over, 'cancel', note='Rejected quantity removed from invoice').status_code == 200
    # matched invoice for accepted 20 → evidence → maker submits → finance approves → AP event
    r = invoice(client_for, lot, '20', 'E2E/INV/001'); assert r.status_code == 201, r.data
    d = r.data; attachment(client_for, d)
    assert bill_act(client_for, d, 'submit').data['status'] == 'in_review'
    posted = bill_act(client_for, d, 'approve', 'finance.checker'); assert posted.data['status'] == 'posted', posted.data
    assert invoice(client_for, lot, '1', 'e2e inv 001').data['code'] == 'DUPLICATE_VENDOR_INVOICE'
    ev = ProcurementApEvent.objects.get(kind='post'); assert ev.debit_total == ev.credit_total
    # --- finance signs the posting policy → the AP event posts exactly once to the ledger
    acc, fin = ready(client_for)
    for _ in range(2): assert fin.post('/api/v1/ledger/sync', {'entityId': str(ent().pk)}, format='json').status_code == 200
    se = SourceEvent.objects.get(source_type='procurement_ap')
    assert se.status == 'posted' and se.voucher.debit_total == se.voucher.credit_total == ev.debit_total
    # --- partial payment, then the balance stays open and cannot be over-paid
    bill = MaterialBill.objects.get(pk=d['id'])
    ap = client_for('accounts')
    half = (bill.net_payable / 2).quantize(Decimal('.01'))
    p = _pay(ap, bill, half)
    go(ap, 'vendor-payments', p, 'submit'); assert go(fin, 'vendor-payments', p, 'approve')['status'] == 'approved'
    _vp(acc, p, 'release', reference='UTR HDFC E2E0101')
    paid = _vp(acc, p, 'outcome', outcome='paid'); assert paid['status'] == 'paid' and paid['ledger']['status'] == 'posted'
    oi = ap.get(f'/api/v1/vendor-payments/open-items?entity={ent().pk}&party=supplier&vendor={bill.vendor_id}').data
    assert Decimal(oi['available']) == bill.net_payable - half
    assert _pay(ap, bill, bill.net_payable - half + Decimal('1'), expect=409)['code'] == 'PAYABLE_EXCEEDED'
    # --- bank statement: the debit with the UTR is matched to the payment and accepted by a checker
    csv = ('Date,Description,Ref No,Debit,Credit,Balance\n'
           f'{TODAY:%d/%m/%Y},RTGS DR SUPPLIER,UTR HDFC E2E0101,"{half:,.2f}",,0\n')
    up = acc.post('/api/v1/bank-reco/import', {'entityId': str(ent().pk), 'accountId': code('3400'),
                                               'file': SimpleUploadedFile('stmt.csv', csv.encode(), content_type='text/csv')}, format='multipart')
    assert up.status_code in (200, 201) and up.data['new'] == 1, up.data
    ws = acc.get(f'/api/v1/bank-reco/workspace?entity={ent().pk}&account={code("3400")}').data
    one = [s for s in ws['suggestions'] if s['kind'] == 'one']
    assert one, ws
    m = acc.post('/api/v1/bank-reco/match', {'entityId': str(ent().pk), 'accountId': code('3400'), 'statementIds': one[0]['statementIds'], 'ledgerIds': one[0]['ledgerIds']}, format='json')
    assert m.status_code == 201, m.data
    assert fin.post(f'/api/v1/bank-reco/matches/{m.data["id"]}/accept', {}, format='json').status_code == 200
    assert BankMatch.objects.get(pk=m.data['id']).status == 'accepted'
    # --- Tally: dry run with mappings → freeze → export → acknowledgement ties count / debit / credit
    b = acc.post('/api/v1/tally-exports', {'entityId': str(ent().pk), 'periodStart': str(TODAY.replace(day=1)), 'periodEnd': str(TODAY)}, format='json', **key())
    assert b.status_code == 201, b.data
    acc.post('/api/v1/tally-exports/mappings', {'entityId': str(ent().pk), 'suggest': True}, format='json')
    ref = go(acc, 'tally-exports', b.data, 'refresh'); assert ref['dryRunOk'], ref['dryRun']
    posted_vouchers = Voucher.objects.filter(entity=ent(), status='posted').count()
    assert len(ref['items']) == posted_vouchers >= 2
    go(acc, 'tally-exports', b.data, 'submit'); frozen = go(fin, 'tally-exports', b.data, 'approve')
    assert frozen['control']['debit'] == frozen['control']['credit']
    assert acc.get(f'/api/v1/tally-exports/{b.data["id"]}/download').status_code == 200
    x = acc.get(f'/api/v1/tally-exports/{b.data["id"]}').data
    a = acc.post(f'/api/v1/tally-exports/{b.data["id"]}/acknowledge', {'expectedVersion': x['version'], 'tallyRef': 'TallyPrime import E2E-01', 'rejected': []}, format='json')
    assert a.status_code == 200, a.data
    assert a.data['status'] == 'acknowledged' and a.data['reconciliation']['ties'] and a.data['reconciliation']['accepted'] == posted_vouchers
    # rejected QC qty never became stock or payable
    assert StockLot.objects.get(pk=lot.pk).pk and MaterialBill.objects.filter(status='posted').count() == 1
