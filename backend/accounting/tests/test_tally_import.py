"""⭐ TL-02 Tally import: masters (groups, ledgers, opening) and day book vouchers from Tally Prime XML."""
from datetime import date
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile

from accounting.models import GlAccount, Voucher, TallyLedgerMap
from accounting.tally_import import amount, primary_of
from accounting.tests.test_ledger import ent

MASTERS = """<?xml version="1.0" encoding="UTF-16"?>
<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER><BODY><IMPORTDATA><REQUESTDATA>
<TALLYMESSAGE><GROUP NAME="Site Creditors"><PARENT>Sundry Creditors</PARENT></GROUP></TALLYMESSAGE>
<TALLYMESSAGE><GROUP NAME="Bridge Vendors"><PARENT>Site Creditors</PARENT></GROUP></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="HDFC Bank CA"><PARENT>Bank Accounts</PARENT><OPENINGBALANCE>-500000.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Ram Steel Traders"><PARENT>Bridge Vendors</PARENT><OPENINGBALANCE>300000.00</OPENINGBALANCE><PARTYGSTIN>23AAACR1234F1Z5</PARTYGSTIN></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER><NAME.LIST><NAME>Partners Capital</NAME></NAME.LIST><PARENT>Capital Account</PARENT><OPENINGBALANCE>150000.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Profit &amp; Loss A/c"><PARENT>&#4; Primary</PARENT><OPENINGBALANCE>40000.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Cement Purchase"><PARENT>Purchase Accounts</PARENT></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Odd Ledger"><PARENT>Mystery Group</PARENT></LEDGER></TALLYMESSAGE>
</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>"""

DAYBOOK = """<ENVELOPE><BODY><IMPORTDATA><REQUESTDATA>
<TALLYMESSAGE><VOUCHER VCHTYPE="Payment"><DATE>20261105</DATE><GUID>g-pay-1</GUID><VOUCHERTYPENAME>Payment</VOUCHERTYPENAME><VOUCHERNUMBER>12</VOUCHERNUMBER>
 <NARRATION>Part payment Ram Steel</NARRATION><PARTYLEDGERNAME>Ram Steel Traders</PARTYLEDGERNAME>
 <ALLLEDGERENTRIES.LIST><LEDGERNAME>Ram Steel Traders</LEDGERNAME><AMOUNT>-100000.00</AMOUNT><BILLALLOCATIONS.LIST><AMOUNT>-100000.00</AMOUNT></BILLALLOCATIONS.LIST></ALLLEDGERENTRIES.LIST>
 <ALLLEDGERENTRIES.LIST><LEDGERNAME>HDFC Bank CA</LEDGERNAME><AMOUNT>100000.00</AMOUNT></ALLLEDGERENTRIES.LIST></VOUCHER></TALLYMESSAGE>
<TALLYMESSAGE><VOUCHER><DATE>20261110</DATE><GUID>g-pur-1</GUID><VOUCHERTYPENAME>Purchase</VOUCHERTYPENAME><VOUCHERNUMBER>P-7</VOUCHERNUMBER>
 <LEDGERENTRIES.LIST><LEDGERNAME>Ram Steel Traders</LEDGERNAME><AMOUNT>59000.00</AMOUNT></LEDGERENTRIES.LIST>
 <ALLINVENTORYENTRIES.LIST><STOCKITEMNAME>OPC 53</STOCKITEMNAME><ACCOUNTINGALLOCATIONS.LIST><LEDGERNAME>Cement Purchase</LEDGERNAME><AMOUNT>-59000.00</AMOUNT></ACCOUNTINGALLOCATIONS.LIST></ALLINVENTORYENTRIES.LIST></VOUCHER></TALLYMESSAGE>
<TALLYMESSAGE><VOUCHER><DATE>20261111</DATE><GUID>g-can</GUID><VOUCHERTYPENAME>Payment</VOUCHERTYPENAME><ISCANCELLED>Yes</ISCANCELLED>
 <ALLLEDGERENTRIES.LIST><LEDGERNAME>HDFC Bank CA</LEDGERNAME><AMOUNT>5.00</AMOUNT></ALLLEDGERENTRIES.LIST></VOUCHER></TALLYMESSAGE>
<TALLYMESSAGE><VOUCHER><DATE>20261112</DATE><GUID>g-unk</GUID><VOUCHERTYPENAME>Journal</VOUCHERTYPENAME><VOUCHERNUMBER>J-1</VOUCHERNUMBER>
 <ALLLEDGERENTRIES.LIST><LEDGERNAME>Unknown Expense</LEDGERNAME><AMOUNT>-10.00</AMOUNT></ALLLEDGERENTRIES.LIST>
 <ALLLEDGERENTRIES.LIST><LEDGERNAME>HDFC Bank CA</LEDGERNAME><AMOUNT>10.00</AMOUNT></ALLLEDGERENTRIES.LIST></VOUCHER></TALLYMESSAGE>
<TALLYMESSAGE><VOUCHER><DATE>20261113</DATE><GUID>g-stk</GUID><VOUCHERTYPENAME>Stock Journal</VOUCHERTYPENAME></VOUCHER></TALLYMESSAGE>
</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>"""


def up(text, name, utf16=False):
    raw = ('\ufeff' + text).encode('utf-16-le') if utf16 else text.encode('utf-8')
    return SimpleUploadedFile(name, raw, content_type='text/xml')


def send(c, kind, text, name, utf16=False):
    return c.post('/api/v1/tally-imports/upload', {'entityId': str(ent().pk), 'kind': kind, 'file': up(text, name, utf16)}, format='multipart')


def test_tally_amounts_and_group_chain():
    assert amount('-1,250.50') == Decimal('-1250.50') and amount('1000 Dr') == Decimal('-1000.00') and amount('') == 0
    groups = {'bridge vendors': {'parent': 'Site Creditors'}, 'site creditors': {'parent': 'Sundry Creditors'}}
    assert primary_of('Bridge Vendors', groups)[0] == 'Sundry Creditors' and primary_of('Mystery', {})[0] is None


def test_tally_masters_opening_and_day_book_import(client_for):
    acc = client_for('accountant')
    assert client_for('emp.sky').post('/api/v1/tally-imports/upload', {'entityId': str(ent().pk), 'kind': 'masters', 'file': up(MASTERS, 'm.xml', True)},
                                      format='multipart').status_code in (403, 404)
    # 1. masters preview (UTF-16 file with &#4; control references) — books are installed on apply if missing
    r = send(acc, 'masters', MASTERS, 'Master.xml', utf16=True)
    assert r.status_code == 201, r.data
    s = r.data['summary']
    assert (s['ledgers'], s['create'], s['unknown']) == (6, 4, 1) and s['unknownGroups'][0]['group'] == 'Mystery Group'
    assert Decimal(s['openingDr']) == 500000 and Decimal(s['openingCr']) == 490000 and Decimal(s['difference']) == 10000
    rows = {x['name']: x for x in r.data['rows']}
    assert rows['Ram Steel Traders']['group'] == 'LI-TP' and rows['Ram Steel Traders']['chain'] == ['Bridge Vendors', 'Site Creditors', 'Sundry Creditors']
    assert rows['Profit & Loss A/c']['action'] == 'retained' and rows['Partners Capital']['group'] == 'EQ-SC'
    assert acc.post(f"/api/v1/tally-imports/{r.data['id']}/apply", {}, format='json').status_code == 422  # books-from date needed
    a = acc.post(f"/api/v1/tally-imports/{r.data['id']}/apply", {'booksFrom': '2026-04-01'}, format='json')
    assert a.status_code == 200, a.data
    res = a.data['result']
    assert res['created'] == 4 and res['opening']['date'] == '2026-03-31' and res['opening']['difference'] is True
    assert any('Odd Ledger' == x['ledger'] for x in res['skipped'])
    ram = GlAccount.objects.get(entity=ent(), name='Ram Steel Traders')
    assert (ram.group.code, ram.kind, ram.posting_allowed) == ('LI-TP', 'payable', True) and '23AAACR1234F1Z5' in ram.description
    assert GlAccount.objects.get(entity=ent(), name='HDFC Bank CA').kind == 'bank'
    assert TallyLedgerMap.objects.filter(account=ram, tally_name='Ram Steel Traders').exists()
    op = Voucher.objects.get(entity=ent(), kind='opening', status='posted')
    assert op.debit_total == op.credit_total == Decimal('500000.00') and op.source_type == 'tally'
    assert acc.post(f"/api/v1/tally-imports/{r.data['id']}/apply", {'booksFrom': '2026-04-01'}, format='json').status_code == 409
    # 2. day book: payment + invoice-mode purchase post; cancelled / inventory-only skipped; unknown ledger reported
    d = send(acc, 'vouchers', DAYBOOK, 'DayBook.xml')
    assert d.status_code == 201, d.data
    ds = d.data['summary']
    assert (ds['vouchers'], ds['ready'], ds['withIssues']) == (3, 2, 1) and ds['skipped'] == {'cancelled': 1, 'no accounting entries': 1}
    assert ds['missingLedgers'][0]['ledger'] == 'Unknown Expense' and (ds['from'], ds['to']) == ('2026-11-05', '2026-11-12')
    p = acc.post(f"/api/v1/tally-imports/{d.data['id']}/apply", {}, format='json')
    assert p.status_code == 200 and p.data['result']['posted'] == 2 and p.data['result']['failedCount'] == 1
    pay = Voucher.objects.get(entity=ent(), source_type='tally', source_ref='Payment 12')
    assert pay.kind == 'system' and pay.status == 'posted' and pay.voucher_date == date(2026, 11, 5) and pay.narrative == 'Part payment Ram Steel'
    # the same file again: nothing doubles
    again = send(acc, 'vouchers', DAYBOOK, 'DayBook.xml').data['summary']
    assert again['ready'] == 0 and again['alreadyImported'] == 2
    tb = acc.get('/api/v1/ledger/trial-balance', {'entity': str(ent().pk), 'from': '2026-04-01', 'to': '2026-12-31'}).data
    bal = {x['name']: x for x in tb['rows']}
    assert tb['balanced'] and Decimal(bal['HDFC Bank CA']['closingDr']) == 400000
    assert Decimal(bal['Ram Steel Traders']['closingCr']) == Decimal('259000.00')  # 300000 − 100000 + 59000
    lst = acc.get('/api/v1/tally-imports').data
    assert len(lst['items']) == 3 and {i['status'] for i in lst['items']} == {'applied', 'ready'}
