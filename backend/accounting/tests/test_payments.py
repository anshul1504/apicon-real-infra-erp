"""AC-03 / 04 / 05 acceptance.
Vendor payment: more than the approved available payable is refused unless the excess is on-account, which adds a separate
approval stage; a bank reference is never reused; a failed transfer keeps its attempt and frees the bills; the bank confirmation
settles the bills and posts one ledger voucher. Customer payment: the SL-07 receipt is the one record — posting it from either
screen gives one ledger transaction on the chosen bank account. Bank reconciliation: re-importing the same statement line keeps
the existing match; 1:1 / split suggestions; fees need a journal; matches are proposed by the clerk and accepted by a checker,
reversed with a reason; the monthly BRS must tie before it is locked and locks the month's matches."""
import io
from django.core.files.uploadedfile import SimpleUploadedFile
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from accounting.models import GlAccount, Voucher, VoucherLine, SourceEvent, VendorPayment, BankStatementLine, BankMatch
from core.services import business_date
from iam.models import User
from procurement.models import MaterialBill
from vendors.models import Vendor
from hr.tests.test_hr import go, key, sky
from .test_ledger import books, sign_policy, code, ent, post_jv, L

pytestmark = pytest.mark.django_db
TODAY = business_date()


def ready(client_for):
    acc, setup = books(client_for)
    fin = client_for('finance.checker')
    sign_policy(acc, fin, setup['policyId'] if 'policyId' in setup else setup['policy']['id'])
    return acc, fin


def bill(no, net, retention='0', days=5):
    v = Vendor.objects.get(org=ent().org, legal_name='Shree Ganesh Steel Traders')
    u = User.objects.get(username='accounts')
    return MaterialBill.objects.create(org=ent().org, entity=ent(), project=sky(), vendor=v, invoice_no=no, invoice_key=no.replace('/', ''), document_no=f'MBIL/{no}',
                                       invoice_date=TODAY - timedelta(days=days), net_payable=Decimal(net), retention_amount=Decimal(retention), gross=Decimal(net),
                                       status='posted', posted_at=timezone.now(), created_by=u, updated_by=u)


def vp(c, lines, expect=201, **kw):
    v = Vendor.objects.get(org=ent().org, legal_name='Shree Ganesh Steel Traders')
    body = {'entityId': str(ent().pk), 'party': 'supplier', 'vendorId': str(v.pk), 'bankAccountId': code('3400'), 'payDate': str(TODAY), 'mode': 'RTGS',
            'lines': [{'billId': str(b.pk), 'amount': a} for b, a in lines], **kw}
    r = c.post('/api/v1/vendor-payments', body, format='json', **key())
    assert r.status_code == expect, r.data
    return r.data


def act(c, d, path, expect=200, **body):
    cur = c.get(f'/api/v1/vendor-payments/{d["id"]}').data
    r = c.post(f'/api/v1/vendor-payments/{d["id"]}/{path}', {'expectedVersion': cur['version'], **body}, format='json')
    assert r.status_code == expect, r.data
    return r.data


def test_vendor_payment_over_payable_needs_on_account_approval_duplicate_utr_and_failed_transfer_retained(client_for):
    acc, fin = ready(client_for)
    ap, admin = client_for('accounts'), client_for('admin')
    b1, b2 = bill('INV/101', '100000.00', retention='5000.00'), bill('INV/102', '40000.00')
    oi = ap.get(f'/api/v1/vendor-payments/open-items?entity={ent().pk}&party=supplier&vendor={b1.vendor_id}').data
    assert oi['available'] == '140000.00' and oi['retentionHeld'] == '5000.00'
    # more than the approved available payable is refused …
    assert vp(ap, [(b1, '100000.01')], expect=409)['code'] == 'PAYABLE_EXCEEDED'
    # … the excess must be an explicit on-account amount with a reason, and that adds the org-admin stage
    r = ap.post('/api/v1/vendor-payments', {'entityId': str(ent().pk), 'party': 'supplier', 'vendorId': str(b1.vendor_id), 'bankAccountId': code('3400'), 'payDate': str(TODAY),
                                            'mode': 'RTGS', 'lines': [{'billId': str(b1.pk), 'amount': '100000'}], 'onAccount': '2500'}, format='json', **key())
    assert r.status_code == 422 and 'onAccountReason' in r.data['fieldErrors']
    p = vp(ap, [(b1, '100000'), (b2, '40000')], onAccount='2500', onAccountReason='Advance for next HT strand lot (PO-0042)',
           adjustments=[{'accountId': code('5910'), 'amount': '1500', 'note': 'Debit note DN-7 short supply'}])
    assert p['amount'] == '141000.00' and p['allocated'] == '140000.00'
    # the same bills cannot be reserved twice while this payment is live
    go(ap, 'vendor-payments', p, 'submit')
    assert vp(ap, [(b2, '1')], expect=409)['code'] == 'PAYABLE_EXCEEDED'
    assert go(ap, 'vendor-payments', p, 'approve', expect=403)
    s1 = go(fin, 'vendor-payments', p, 'approve')
    assert s1['status'] == 'in_review' and s1['stage']['roles'] == ['ORG_ADMIN']
    assert go(admin, 'vendor-payments', p, 'approve')['status'] == 'approved'
    # bank release → failure keeps the attempt, frees the bills; a failed UTR is never reused
    act(acc, p, 'release', reference='UTR HDFC 0000771')
    assert act(acc, p, 'outcome', outcome='failed', expect=422)
    f = act(acc, p, 'outcome', outcome='failed', reason='Beneficiary account closed — returned by bank')
    assert f['status'] == 'failed' and f['attempts'][0]['outcome'] == 'failed' and Voucher.objects.filter(source_key__startswith='vendor-payment:').count() == 0
    assert act(acc, p, 'release', expect=409, reference='utr-hdfc-0000771')['code'] == 'DUPLICATE_CLEARING_REF'
    act(acc, p, 'release', reference='UTR HDFC 0000802')
    paid = act(acc, p, 'outcome', outcome='paid')
    assert paid['status'] == 'paid' and len(paid['attempts']) == 2 and paid['ledger']['status'] == 'posted'
    v = Voucher.objects.get(source_key=f'vendor-payment:{p["id"]}:paid')
    lines = {(l.account.code, l.debit, l.credit) for l in v.lines.select_related('account')}
    assert ('3400', Decimal('0'), Decimal('141000.00')) in lines and ('5910', Decimal('0'), Decimal('1500.00')) in lines
    assert v.debit_total == v.credit_total == Decimal('142500.00')
    # paid bills are no longer open; a second payment for them is refused; second confirmation is refused
    oi = ap.get(f'/api/v1/vendor-payments/open-items?entity={ent().pk}&party=supplier&vendor={b1.vendor_id}').data
    assert oi['available'] == '0.00'
    assert act(acc, p, 'outcome', expect=409, outcome='paid')['code'] == 'INVALID_TRANSITION'
    assert ap.get('/api/v1/vendor-payments').data['items'][0]['voucher']['documentNo'] == v.document_no
    # an employee sees nothing; management only views
    assert client_for('emp.sky').get('/api/v1/vendor-payments').data['items'] == []
    assert client_for('mgmt').get(f'/api/v1/vendor-payments/{p["id"]}').status_code == 200


def _receipt(client_for, bank_label, amount_extra=0):
    from sales.tests.test_sales import agreement_with_boq, approved_order, approved_bill, measured, dispatched, certified, attach, go as sgo
    a = agreement_with_boq(client_for); approved_order(client_for, a)
    b = approved_bill(client_for, a, [measured(client_for, a, 4)]); dispatched(client_for, b); x = certified(client_for, b)
    out = Decimal(x['outstanding'])
    ac, fin = client_for('accountant'), client_for('finance.checker')
    r = ac.post('/api/v1/client-receipts', {'agreementId': a['id'], 'bankRef': 'UTR SBIN 26120001', 'receivedOn': str(TODAY), 'amount': str(out + amount_extra), 'mode': 'RTGS',
                                            'bankAccount': bank_label, 'allocations': [{'certificateId': x['id'], 'amount': str(out)}]}, format='json', **key())
    assert r.status_code == 201, r.data
    attach(ac, r.data, 'sales.clientreceipt')
    assert sgo(ac, 'client-receipts', r.data, 'submit').status_code == 200
    assert sgo(fin, 'client-receipts', r.data, 'approve').data['status'] == 'posted'
    return r.data, out + amount_extra


def test_customer_payment_from_either_screen_is_one_ledger_transaction_and_bank_match_marks_it_reconciled(client_for):
    acc, fin = ready(client_for)
    rc, amt = _receipt(client_for, '3400 · Bank — main current account', 1000)
    assert fin.post('/api/v1/ledger/sync', {'entityId': str(ent().pk)}, format='json').status_code == 200
    fin.post('/api/v1/ledger/sync', {'entityId': str(ent().pk)}, format='json')
    vs = Voucher.objects.filter(source_key=f'receipt:{rc["id"]}:post')
    assert vs.count() == 1
    bank = VoucherLine.objects.get(voucher=vs.get(), debit__gt=0)
    assert bank.account.code == '3400' and bank.debit == amt
    reg = acc.get(f'/api/v1/customer-payments?entity={ent().pk}').data
    row = [x for x in reg['items'] if x['id'] == rc['id']][0]
    assert row['ledger']['voucher']['documentNo'] == vs.get().document_no and reg['summary']['unreconciled'] >= 1
    assert any(b['code'] == '3400' for b in acc.get(f'/api/v1/customer-payments/banks?entity={ent().pk}').data['items'])
    # bank statement credit → suggested 1:1 with reference → clerk proposes, checker accepts → receipt reconciled in Sales too
    csv = f'Txn Date,Narration,Chq / Ref No,Withdrawal,Deposit,Balance\n{TODAY:%d-%m-%Y},NEFT CR NHAI PIU PUNE,UTRSBIN26120001,,{amt},{amt}\n'
    up = acc.post('/api/v1/bank-reco/import', {'entityId': str(ent().pk), 'accountId': code('3400'), 'file': SimpleUploadedFile('statement.csv', csv.encode(), content_type='text/csv')}, format='multipart')
    assert up.status_code == 201 and up.data['new'] == 1, up.data
    ws = acc.get(f'/api/v1/bank-reco/workspace?entity={ent().pk}&account={code("3400")}').data
    sg = [s for s in ws['suggestions'] if s['ledgerIds'] == [str(bank.pk)]][0]
    assert sg['referenceMatch'] and sg['kind'] == 'one'
    m = acc.post('/api/v1/bank-reco/match', {'entityId': str(ent().pk), 'accountId': code('3400'), 'statementIds': sg['statementIds'], 'ledgerIds': sg['ledgerIds']}, format='json')
    assert m.status_code == 201, m.data
    assert acc.post(f'/api/v1/bank-reco/matches/{m.data["id"]}/accept', {}, format='json').status_code == 403  # proposer cannot accept
    assert fin.post(f'/api/v1/bank-reco/matches/{m.data["id"]}/accept', {}, format='json').status_code == 200
    from sales.models import ClientReceipt
    assert ClientReceipt.objects.get(pk=rc['id']).reconciled_on == TODAY
    # wrong match is reversed with an audit reason; the receipt goes back to unreconciled
    assert fin.post(f'/api/v1/bank-reco/matches/{m.data["id"]}/reverse', {'reason': ''}, format='json').status_code == 422
    assert fin.post(f'/api/v1/bank-reco/matches/{m.data["id"]}/reverse', {'reason': 'Matched to wrong credit'}, format='json').status_code == 200
    assert ClientReceipt.objects.get(pk=rc['id']).reconciled_on is None and BankStatementLine.objects.get(pk=sg['statementIds'][0]).match_id is None


def test_statement_reimport_keeps_match_split_and_fee_journal_and_monthly_brs_must_tie_before_lock(client_for):
    acc, fin = ready(client_for)
    last = (TODAY.replace(day=1) - timedelta(days=1))
    d1, d2 = last.replace(day=10), last.replace(day=12)
    # two contractor-style payments out of the bank last month, one deposit in
    post_jv(acc, fin, [L('1000', cr='500000'), L('3400', dr='500000')], on=last.replace(day=2), narrative='Capital infusion — SBI')
    p1 = post_jv(acc, fin, [L('3400', cr='30000'), L('5400', dr='30000')], on=d1, narrative='Crane hire part 1')
    p2 = post_jv(acc, fin, [L('3400', cr='20000'), L('5400', dr='20000')], on=d1, narrative='Crane hire part 2')
    csv = ('Date,Description,Ref No,Debit,Credit,Balance\n'
           f'{last.replace(day=2):%d/%m/%Y},BY TRANSFER CAPITAL,CAP001,,"5,00,000.00",500000\n'
           f'{d1:%d/%m/%Y},RTGS DR WESTERN CRANE,UTR77812,"50,000.00",,450000\n'
           f'{d2:%d/%m/%Y},SMS CHARGES Q3,,59.00,,449941\n')
    up = acc.post('/api/v1/bank-reco/import', {'entityId': str(ent().pk), 'accountId': code('3400'), 'file': SimpleUploadedFile('statement.csv', csv.encode(), content_type='text/csv')}, format='multipart')
    assert up.data['new'] == 3
    ws = acc.get(f'/api/v1/bank-reco/workspace?entity={ent().pk}&account={code("3400")}').data
    split = [s for s in ws['suggestions'] if s['kind'] == 'split'][0]
    assert sorted(split['ledgerIds']) == sorted(str(VoucherLine.objects.get(voucher_id=p['id'], account__code='3400').pk) for p in (p1, p2))
    one = [s for s in ws['suggestions'] if s['kind'] == 'one'][0]
    fee = [x for x in ws['exceptions'] if x['exception'] == 'fee'][0]
    # a difference cannot be forced into a match
    bad = acc.post('/api/v1/bank-reco/match', {'entityId': str(ent().pk), 'accountId': code('3400'), 'statementIds': [fee['id']], 'ledgerIds': split['ledgerIds'][:1]}, format='json')
    assert bad.status_code == 409 and bad.data['code'] == 'MATCH_DIFFERENCE'
    ids = []
    for s in (one, split):
        m = acc.post('/api/v1/bank-reco/match', {'entityId': str(ent().pk), 'accountId': code('3400'), 'statementIds': s['statementIds'], 'ledgerIds': s['ledgerIds']}, format='json')
        assert m.status_code == 201, m.data
        ids.append(m.data['id'])
    # re-importing the same statement leaves existing lines and their matches intact
    again = acc.post('/api/v1/bank-reco/import', {'entityId': str(ent().pk), 'accountId': code('3400'), 'file': SimpleUploadedFile('statement.csv', csv.encode(), content_type='text/csv')}, format='multipart')
    assert again.data['new'] == 0 and again.data['duplicates'] == 3
    assert BankStatementLine.objects.filter(account_id=code('3400')).count() == 3 and BankMatch.objects.filter(pk__in=ids, status='proposed').count() == 2
    # BRS cannot be submitted with proposed matches or an unexplained difference
    wrong = acc.post('/api/v1/bank-reconciliations', {'entityId': str(ent().pk), 'accountId': code('3400'), 'month': str(last), 'statementBalance': '449000'}, format='json', **key())
    assert wrong.status_code == 201, wrong.data
    for mid in ids: assert fin.post(f'/api/v1/bank-reco/matches/{mid}/accept', {}, format='json').status_code == 200
    assert go(acc, 'bank-reconciliations', wrong.data, 'submit', expect=409)['code'] == 'NOT_RECONCILED'
    go(acc, 'bank-reconciliations', wrong.data, 'cancel', note='Keyed the wrong closing balance')
    # statement balance read from the imported file; the bank charge not yet in books is a BRS item
    r = acc.post('/api/v1/bank-reconciliations', {'entityId': str(ent().pk), 'accountId': code('3400'), 'month': str(last)}, format='json', **key())
    assert r.status_code == 201, r.data
    brs = r.data
    assert brs['statementBalance'] == '449941.00' and brs['bookBalance'] == '450000.00' and brs['difference'] == '0.00'
    assert brs['snapshot']['bankDebitsNotInBooks'] == '59.00'
    # proposed (unaccepted) matches block submission
    j = acc.post('/api/v1/bank-reco/charge-journal', {'statementId': fee['id'], 'accountId': code('5400')}, format='json')
    assert j.status_code == 201, j.data
    go(acc, 'journals', j.data, 'submit'); assert go(fin, 'journals', j.data, 'approve')['status'] == 'posted'
    jl = VoucherLine.objects.get(voucher_id=j.data['id'], account__code='3400')
    m = acc.post('/api/v1/bank-reco/match', {'entityId': str(ent().pk), 'accountId': code('3400'), 'statementIds': [fee['id']], 'ledgerIds': [str(jl.pk)]}, format='json')
    assert m.status_code == 201
    assert go(acc, 'bank-reconciliations', brs, 'submit', expect=409)['code'] == 'MATCHES_PENDING'
    assert fin.post(f'/api/v1/bank-reco/matches/{m.data["id"]}/accept', {}, format='json').status_code == 200
    out = go(acc, 'bank-reconciliations', brs, 'refresh')
    assert out['difference'] == '0.00' and out['bookBalance'] == '449941.00' and out['snapshot']['items']['statementOnly'] == []
    go(acc, 'bank-reconciliations', brs, 'submit')
    assert go(acc, 'bank-reconciliations', brs, 'approve', expect=403)
    assert go(fin, 'bank-reconciliations', brs, 'approve')['status'] == 'approved'
    # a match inside the locked month cannot be reversed until the BRS is reopened
    rv = fin.post(f'/api/v1/bank-reco/matches/{ids[0]}/reverse', {'reason': 'Wrong'}, format='json')
    assert rv.status_code == 409 and rv.data['code'] == 'RECONCILIATION_LOCKED'
    assert go(fin, 'bank-reconciliations', brs, 'reopen', note='Statement correction from bank')['status'] == 'reopened'
    assert fin.post(f'/api/v1/bank-reco/matches/{ids[0]}/reverse', {'reason': 'Wrong'}, format='json').status_code == 200
    # roles: AP/AR clerk only views reconciliation; employee sees nothing
    ap = client_for('accounts')
    assert ap.get(f'/api/v1/bank-reco?entity={ent().pk}').status_code == 200
    assert ap.post('/api/v1/bank-reco/import', {'entityId': str(ent().pk), 'accountId': code('3400'), 'file': SimpleUploadedFile('statement.csv', csv.encode(), content_type='text/csv')}, format='multipart').status_code in (403, 404)
    assert client_for('emp.sky').get('/api/v1/bank-reco').status_code == 404


def test_accounts_records_a_paid_payment_in_one_submit_with_utr_or_screenshot(client_for):
    """Client 2026-12-30: mode, date, UTR or screenshot, bank → submit → paid + ledger; the AP maker alone cannot skip approval."""
    acc, fin = ready(client_for)
    b = bill('INV/301', '50000.00')
    ch = acc.get(f'/api/v1/vendor-payments/choices?entity={ent().pk}&party=supplier').data
    assert ch['canRecordPaid'] and any(v['name'] == 'Shree Ganesh Steel Traders' for v in ch['vendors'])
    assert all(not x['label'].startswith('3400') for x in ch['banks'])
    body = {'entityId': str(ent().pk), 'party': 'supplier', 'vendorId': str(b.vendor_id), 'bankAccountId': code('3400'), 'payDate': str(TODAY), 'mode': 'NEFT',
            'lines': [{'billId': str(b.pk), 'amount': '50000'}]}
    r = acc.post('/api/v1/vendor-payments/record-paid', body, format='json', **key())
    assert r.status_code == 422 and 'reference' in r.data['fieldErrors']
    r = acc.post('/api/v1/vendor-payments/record-paid', {**body, 'reference': 'UTR-NEFT-55501'}, format='json', **key())
    assert r.status_code == 201, r.data
    assert r.data['status'] == 'paid' and r.data['clearingRef'] == 'UTR-NEFT-55501' and r.data['ledger']['status'] == 'posted'
    # screenshot instead of UTR (an on-account advance): still paid, the document no. stands in as the bank reference
    r = acc.post('/api/v1/vendor-payments/record-paid', {**body, 'lines': [], 'onAccount': '1000', 'onAccountReason': 'Advance', 'hasProof': True}, format='json', **key())
    assert r.status_code == 201 and r.data['status'] == 'paid', r.data
    # the AP maker (no release / outcome rights) keeps the draft → approve → release route
    ap = client_for('accounts')
    assert not ap.get(f'/api/v1/vendor-payments/choices?entity={ent().pk}&party=supplier').data['canRecordPaid']
    b2 = bill('INV/302', '1000.00')
    assert ap.post('/api/v1/vendor-payments/record-paid', {**body, 'lines': [{'billId': str(b2.pk), 'amount': '1000'}], 'reference': 'UTR-X-99'}, format='json', **key()).status_code == 403


def test_make_payment_with_one_amount_settles_open_bills_first_and_the_rest_is_advance(client_for):
    acc, fin = ready(client_for)
    b = bill('INV/401', '30000.00')
    body = {'entityId': str(ent().pk), 'party': 'supplier', 'vendorId': str(b.vendor_id), 'bankAccountId': code('3400'), 'payDate': str(TODAY), 'mode': 'IMPS',
            'amountPaid': '35000', 'reference': 'UTR-IMPS-40101'}
    r = acc.post('/api/v1/vendor-payments/record-paid', body, format='json', **key())
    assert r.status_code == 201, r.data
    assert r.data['status'] == 'paid' and r.data['allocated'] == '30000.00' and r.data['onAccount'] == '5000.00' and r.data['amount'] == '35000.00'
    # PO advance: the whole amount stays on account
    r = acc.post('/api/v1/vendor-payments/record-paid', {**body, 'amountPaid': '2000', 'advanceOnly': True, 'reference': 'UTR-IMPS-40102'}, format='json', **key())
    assert r.status_code == 201 and r.data['allocated'] == '0.00' and r.data['onAccount'] == '2000.00', r.data
    # the AP maker sends the same simple request for approval (draft)
    r = client_for('accounts').post('/api/v1/vendor-payments', {k: v for k, v in body.items() if k != 'reference'} | {'amountPaid': '1000'}, format='json', **key())
    assert r.status_code == 201 and r.data['status'] == 'draft' and r.data['onAccount'] == '1000.00', r.data
