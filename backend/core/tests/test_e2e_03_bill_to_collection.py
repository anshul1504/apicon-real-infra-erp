"""E2E-03 Lead to collection — for a govt contractor the "lead" is the tender / signed agreement (plan §11):
signed agreement + approved client BOQ → approved sales order → JMR approved by the measurement checker → running bill →
abstract → dispatched to the department → client returns nothing / we resubmit → partial certification with a reason →
receivable event posted to the ledger → part collection → bank statement match → reconciled in Sales.
Reported balance (Sales MIS outstanding) and client / project scope are checked at each step."""
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from accounting.models import Voucher, VoucherLine
from accounting.tests.test_ledger import code, ent
from accounting.tests.test_payments import ready
from core.services import business_date
from sales.models import ClientReceipt, ReceivableEvent
from sales.tests.test_sales import agreement_with_boq, approved_bill, approved_order, attach, certified, dispatched, go, key, measured

pytestmark = pytest.mark.django_db
TODAY = business_date()


def _row(client_for, a):
    return [x for x in client_for('pm.sky').get('/api/v1/sales-mis').data['rows'] if x['agreementId'] == a['id']][0]


def test_e2e03_agreement_to_partial_certificate_collection_and_bank_match(seeded, client_for):
    acc, fin = ready(client_for)  # finance-signed posting policy: receivables and receipts post to the books
    a = agreement_with_boq(client_for); approved_order(client_for, a)
    other = client_for('pm.met')  # different project: never sees this client's documents
    m = measured(client_for, a, 4)
    assert other.get(f"/api/v1/client-measurements/{m['id']}").status_code == 404
    b = approved_bill(client_for, a, [m])
    assert other.get(f"/api/v1/ra-bills/{b['id']}").status_code == 404
    assert Decimal(_row(client_for, a)['outstanding']) == 0  # a bill is not a receivable until certified
    dispatched(client_for, b)
    # short certification: 3 of 4 units, with reason; the withheld unit stays open for the next bill
    x = certified(client_for, b, [{'lineKey': '1.01', 'certifiedQty': '3', 'withheldReason': 'Cube results awaited for 1 unit'}], cert_no='EE/E2E/03')
    assert x['partial'] and Decimal(x['withheldGross']) > 0
    assert client_for('billing.sky').get(f"/api/v1/ra-bills/{b['id']}").data['status'] == 'part_certified'
    out = Decimal(x['outstanding'])
    assert Decimal(_row(client_for, a)['outstanding']) == out > 0
    ev = ReceivableEvent.objects.get(certificate_id=x['id'], kind='certificate'); assert ev.debit_total == ev.credit_total
    # part collection into the main bank account
    part = (out * Decimal('0.6')).quantize(Decimal('1'))
    ac = client_for('accountant')
    r = ac.post('/api/v1/client-receipts', {'agreementId': a['id'], 'bankRef': 'UTR SBIN E2E0301', 'receivedOn': str(TODAY), 'amount': str(part), 'mode': 'RTGS',
                                            'bankAccount': '3400 · Bank — main current account', 'allocations': [{'certificateId': x['id'], 'amount': str(part)}]}, format='json', **key())
    assert r.status_code == 201, r.data
    attach(ac, r.data, 'sales.clientreceipt')
    assert go(ac, 'client-receipts', r.data, 'submit').status_code == 200
    assert go(fin, 'client-receipts', r.data, 'approve').data['status'] == 'posted'
    assert other.get(f"/api/v1/client-receipts/{r.data['id']}").status_code == 404
    row = _row(client_for, a)
    assert Decimal(row['collected']) == part and Decimal(row['outstanding']) == out - part
    # ledger: certificate and receipt each post once and balance
    fin.post('/api/v1/ledger/sync', {'entityId': str(ent().pk)}, format='json'); fin.post('/api/v1/ledger/sync', {'entityId': str(ent().pk)}, format='json')
    vs = Voucher.objects.filter(source_key=f'receipt:{r.data["id"]}:post'); assert vs.count() == 1
    bank = VoucherLine.objects.get(voucher=vs.get(), debit__gt=0); assert bank.account.code == '3400' and bank.debit == part
    assert all(v.debit_total == v.credit_total for v in Voucher.objects.filter(entity=ent(), status='posted'))
    # bank statement credit → matched by reference → accepted by a checker → receipt reconciled in Sales
    csv = f'Txn Date,Narration,Chq / Ref No,Withdrawal,Deposit,Balance\n{TODAY:%d-%m-%Y},NEFT CR PWD NH DIVISION,UTRSBINE2E0301,,{part},{part}\n'
    up = acc.post('/api/v1/bank-reco/import', {'entityId': str(ent().pk), 'accountId': code('3400'), 'file': SimpleUploadedFile('s.csv', csv.encode(), content_type='text/csv')}, format='multipart')
    assert up.status_code == 201 and up.data['new'] == 1, up.data
    ws = acc.get(f'/api/v1/bank-reco/workspace?entity={ent().pk}&account={code("3400")}').data
    sg = [s for s in ws['suggestions'] if s['ledgerIds'] == [str(bank.pk)]][0]
    mt = acc.post('/api/v1/bank-reco/match', {'entityId': str(ent().pk), 'accountId': code('3400'), 'statementIds': sg['statementIds'], 'ledgerIds': sg['ledgerIds']}, format='json')
    assert mt.status_code == 201 and fin.post(f'/api/v1/bank-reco/matches/{mt.data["id"]}/accept', {}, format='json').status_code == 200
    assert ClientReceipt.objects.get(pk=r.data['id']).reconciled_on == TODAY
    # the withheld unit is billed again on the next RA bill (resubmission of the short-certified part)
    wid = client_for('billing.sky').get('/api/v1/client-certificates/withheld?status=open').data['items'][0]['id']
    b2 = approved_bill(client_for, a, [measured(client_for, a, 1)], withheld=[wid])
    assert b2['lines'][0]['reclaimedQty'] == '1'
