"""AC-06 / 07 / 09 / 10 / 11 / 12, ⭐ TDS / GST-TDS, ⭐ project P&L and TL-01 acceptance.
Statements come from posted vouchers only and reconcile to the trial balance; the balance sheet balances with no unclassified
balance; the direct cash flow ties opening + flow = closing and drops internal transfers; a signed statement is frozen and cannot be
signed while journals are pending. GST / TDS working papers reconcile to the ledgers and an unreconciled paper needs a reviewer note.
Forecasts never touch the ledger, refuse lines before the actual cut-off, freeze on approval and revise by copy. Tally batches dry-run
(missing mapping blocks), freeze control totals, re-export the same bytes, and rejected vouchers flow into the next delta batch."""
from datetime import timedelta

import pytest

from accounting.models import Voucher, VoucherLine, TallyBatchItem
from core.services import business_date
from hr.tests.test_hr import go, key, sky
from .test_ledger import code, ent, jv, post_jv, L
from .test_payments import ready

pytestmark = pytest.mark.django_db
TODAY = business_date()
P = lambda: str(sky().pk)


def seed(acc, fin):
    post_jv(acc, fin, [L('3400', dr=100000), L('1000', cr=100000)], narrative='Promoter capital infusion')
    post_jv(acc, fin, [L('3410', dr=50000), L('4000', cr=50000, projectId=P())], narrative='Pier P4 extra item — site cash collection')
    post_jv(acc, fin, [L('5900', dr=20000, projectId=P()), L('3400', cr=20000)], narrative='Site camp electricity and DG hire')
    post_jv(acc, fin, [L('3410', dr=5000), L('3400', cr=5000)], narrative='Bank to site imprest')


def q(c, path, **kw):
    r = c.get(f'/api/v1/reports/{path}', {'entity': str(ent().pk), **kw})
    assert r.status_code == 200, r.data
    return r.data


def test_statements_reconcile_to_trial_balance_balance_sheet_balances_cash_flow_ties_and_signed_statement_is_frozen(client_for):
    acc, fin = ready(client_for)
    seed(acc, fin)
    p = q(acc, 'pnl')
    assert p['reconciled'] and p['profit'] == '30000.00' and p['income'] == '50000.00' and not p['unclassified']
    assert p['profit'] == p['trialBalanceProfit']
    assert q(acc, 'pnl', project=P())['profit'] == '30000.00'
    row = next(r for r in q(acc, 'project-pnl')['rows'] if r['projectId'] == P())
    assert row['revenue'] == '50000.00' and row['cost'] == '20000.00' and row['profit'] == '30000.00' and row['marginPct'] == '60.00'
    bs = q(acc, 'balance-sheet')
    assert bs['balanced'] and not bs['unclassified'] and bs['totalAssets'] == bs['totalEquityLiabilities'] == '130000.00' and bs['profitForPeriod'] == '30000.00'
    cf = q(acc, 'cash-flow')
    assert cf['ties'] and cf['netFlow'] == '130000.00' and len(cf['internalTransfers']) == 1
    by = {a['key']: a['total'] for a in cf['activities']}
    assert by == {'operating': '30000.00', 'investing': '0.00', 'financing': '100000.00'}
    ex = q(acc, 'expenses')
    assert ex['total'] == '20000.00' and ex['withoutProject'] == 0 and not ex['duplicates']
    assert acc.get('/api/v1/reports/pnl', {'entity': str(ent().pk), 'export': 'csv'})['Content-Type'].startswith('text/csv')
    # signed snapshot: accountant prepares, finance checker signs; later postings never change it
    r = acc.post('/api/v1/financial-statements', {'entityId': str(ent().pk), 'kind': 'pnl', 'periodEnd': str(TODAY)}, format='json', **key())
    assert r.status_code == 201, r.data
    assert 'approve' not in r.data['permittedTransitions']
    go(acc, 'financial-statements', r.data, 'submit')
    signed = go(fin, 'financial-statements', r.data, 'approve')
    assert signed['status'] == 'approved' and signed['data']['profit'] == '30000.00'
    post_jv(acc, fin, [L('5900', dr=1000, projectId=P()), L('3410', cr=1000)], narrative='Night pour tea and snacks')
    assert acc.get(f'/api/v1/financial-statements/{r.data["id"]}').data['data']['profit'] == '30000.00'
    assert go(acc, 'financial-statements', r.data, 'refresh', expect=409)['code'] == 'INVALID_TRANSITION'
    # a journal awaiting approval blocks signing the balance sheet
    pending = jv(acc, [L('5900', dr=700, projectId=P()), L('3410', cr=700)])
    go(acc, 'journals', pending, 'submit')
    b = acc.post('/api/v1/financial-statements', {'entityId': str(ent().pk), 'kind': 'bs', 'periodEnd': str(TODAY)}, format='json', **key())
    assert b.status_code == 201, b.data
    assert go(acc, 'financial-statements', b.data, 'submit', expect=409)['code'] == 'JOURNALS_PENDING'
    go(fin, 'journals', pending, 'approve')
    go(acc, 'financial-statements', b.data, 'submit')
    assert go(fin, 'financial-statements', b.data, 'approve')['status'] == 'approved'
    # auditor reads but cannot prepare
    aud = client_for('auditor')
    assert aud.get('/api/v1/reports/balance-sheet', {'entity': str(ent().pk)}).status_code == 200
    assert aud.post('/api/v1/financial-statements', {'entityId': str(ent().pk), 'kind': 'cf', 'periodEnd': str(TODAY)}, format='json', **key()).status_code in (403, 404)


def test_gst_and_tds_working_papers_reconcile_to_ledger_and_unreconciled_paper_needs_reviewer_note(client_for):
    acc, fin = ready(client_for)
    month = TODAY.strftime('%Y-%m')
    clean = acc.get('/api/v1/tax-working/preview', {'entity': str(ent().pk), 'kind': 'gst', 'month': month}).data
    assert clean['reconciled'] and clean['canPrepare'] and not clean['ledgerOnly']
    # a GST output credit with no certificate behind it is a ledger-only item
    post_jv(acc, fin, [L('3410', dr=1800), L('2100', cr=1800)], narrative='GST on scrap sale — certificate not raised')
    d = acc.get('/api/v1/tax-working/preview', {'entity': str(ent().pk), 'kind': 'gst', 'month': month}).data
    assert not d['reconciled'] and len(d['ledgerOnly']) == 1, d['ledgerOnly']
    paper = acc.post('/api/v1/tax-working', {'entityId': str(ent().pk), 'kind': 'gst', 'month': f'{month}-01'}, format='json', **key())
    assert paper.status_code == 201, paper.data
    assert paper.data['unresolved'] >= 1 and paper.data['reconciled'] is False
    go(acc, 'tax-working', paper.data, 'submit')
    assert go(fin, 'tax-working', paper.data, 'approve', expect=409)['code'] == 'RECONCILIATION_NOTE_REQUIRED'
    ok = go(fin, 'tax-working', paper.data, 'approve', note='Scrap sale invoice to be raised in GSTR-1 of next month; tax paid with this return')
    assert ok['status'] == 'approved' and ok['reviewNote'].startswith('Scrap sale')
    assert acc.get(f'/api/v1/tax-working/{paper.data["id"]}', {'export': 'gstr3b'})['Content-Type'].startswith('text/csv')
    # a second approved GST paper for the same month is refused
    again = acc.post('/api/v1/tax-working', {'entityId': str(ent().pk), 'kind': 'gst', 'month': f'{month}-01'}, format='json', **key())
    go(acc, 'tax-working', again.data, 'submit')
    assert go(fin, 'tax-working', again.data, 'approve', note='dup', expect=409)['code'] == 'DUPLICATE'
    # TDS: the schedule ties to the TDS ledgers; challan due on the 7th of next month
    t = acc.get('/api/v1/tax-working/preview', {'entity': str(ent().pk), 'kind': 'tds', 'month': month}).data
    assert t['reconciled'] and t['challanDue'] and {'192', '194C', '194Q'} >= {s['section'] for s in t['bySection']}
    post_jv(acc, fin, [L('5900', dr=500, projectId=P()), L('2110', cr=500)], narrative='TDS booked by hand')
    assert not acc.get('/api/v1/tax-working/preview', {'entity': str(ent().pk), 'kind': 'tds', 'month': month}).data['reconciled']


def test_forecast_refuses_lines_before_cutoff_never_touches_ledger_freezes_on_approval_and_revises_by_copy(client_for):
    acc, fin = ready(client_for)
    seed(acc, fin)
    before = VoucherLine.objects.count()
    m0 = TODAY.replace(day=1)
    prev = (m0 - timedelta(days=1)).replace(day=1)
    body = {'entityId': str(ent().pk), 'name': 'Q4 cash plan', 'kind': 'base', 'actualCutoff': str(TODAY), 'horizonStart': str(prev), 'horizonMonths': 4,
            'assumptions': 'NHAI pays RA bills 45 days after certification',
            'lines': [{'month': str(prev), 'category': 'client_receipts', 'amount': '100000'}]}
    bad = acc.post('/api/v1/cash-forecasts', body, format='json', **key())
    assert bad.status_code == 422 and 'lines[0]' in bad.data['fieldErrors']
    body.update(horizonStart=str(m0), lines=[{'month': str(m0), 'category': 'client_receipts', 'amount': '400000', 'projectId': P()},
                                             {'month': str(m0), 'category': 'contractor_payments', 'amount': '150000'},
                                             {'month': str(m0), 'category': 'overheads', 'amount': '-5'}])
    neg = acc.post('/api/v1/cash-forecasts', body, format='json', **key())
    assert neg.status_code == 422 and 'lines[2]' in neg.data['fieldErrors']
    body['lines'].pop()
    s = acc.post('/api/v1/cash-forecasts', body, format='json', **key())
    assert s.status_code == 201, s.data
    v = s.data['view']
    assert v['opening'] == '0.00' and v['months'][0]['forecastNet'] == '250000.00' and v['months'][0]['actualNet'] == '130000.00'
    assert v['months'][0]['closing'] == '250000.00' and v['months'][1]['actualNet'] is None
    s2 = acc.post(f'/api/v1/cash-forecasts/{s.data["id"]}/import-drivers', {'expectedVersion': s.data['version']}, format='json')
    assert s2.status_code == 200, s2.data
    assert {l['category'] for l in s2.data['lines'] if l['driver'] == 'manual'} == {'client_receipts', 'contractor_payments'}
    go(acc, 'cash-forecasts', s.data, 'submit')
    ok = go(fin, 'cash-forecasts', s.data, 'approve')
    assert ok['status'] == 'approved' and ok['isBaseline'] and 'revise' not in ok['permittedTransitions']
    cur = acc.get(f'/api/v1/cash-forecasts/{s.data["id"]}').data
    assert 'revise' in cur['permittedTransitions'] and not cur['canEdit']
    assert acc.patch(f'/api/v1/cash-forecasts/{s.data["id"]}', {'expectedVersion': cur['version'], 'name': 'Changed'}, format='json').status_code == 409
    rev = acc.post(f'/api/v1/cash-forecasts/{s.data["id"]}/revise', {}, format='json')
    assert rev.status_code == 201 and rev.data['revisionNo'] == 2 and rev.data['status'] == 'draft' and rev.data['revises']['id'] == s.data['id']
    assert acc.get(f'/api/v1/cash-forecasts/{s.data["id"]}').data['name'] == 'Q4 cash plan'
    assert VoucherLine.objects.count() == before  # the ledger is never touched


def test_tally_batch_dry_run_freeze_identical_reexport_and_rejected_voucher_goes_to_delta(client_for):
    acc, fin = ready(client_for)
    seed(acc, fin)
    start = TODAY.replace(day=1)
    b = acc.post('/api/v1/tally-exports', {'entityId': str(ent().pk), 'periodStart': str(start), 'periodEnd': str(TODAY)}, format='json', **key())
    assert b.status_code == 201, b.data
    assert b.data['kind'] == 'full' and len(b.data['items']) == 4 and not b.data['dryRunOk']
    assert {e['code'] for e in b.data['dryRun']['errors']} == {'MISSING_MAPPING'}
    assert go(acc, 'tally-exports', b.data, 'submit', expect=409)['code'] == 'DRY_RUN_FAILED'
    assert acc.post('/api/v1/tally-exports/mappings', {'entityId': str(ent().pk), 'suggest': True}, format='json').data['mapped'] > 0
    m = acc.get('/api/v1/tally-exports/mappings', {'entity': str(ent().pk)}).data
    assert m['unmapped'] == 0 and next(r for r in m['rows'] if r['code'] == '3400')['tallyGroup'] == 'Bank Accounts'
    ref = go(acc, 'tally-exports', b.data, 'refresh')
    assert ref['dryRunOk'] and ref['dryRun']['debit'] == '175000.00'
    assert acc.get(f'/api/v1/tally-exports/{b.data["id"]}/download').status_code == 409  # not frozen
    go(acc, 'tally-exports', b.data, 'submit')
    frozen = go(fin, 'tally-exports', b.data, 'approve')
    assert frozen['status'] == 'approved' and frozen['control']['vouchers'] == 4 and frozen['control']['debit'] == frozen['control']['credit'] == '175000.00'
    assert {i['type'] for i in frozen['items']} == {'Receipt', 'Payment', 'Contra'} | ({'Journal'} & {i['type'] for i in frozen['items']})
    f1 = acc.get(f'/api/v1/tally-exports/{b.data["id"]}/download')
    f2 = acc.get(f'/api/v1/tally-exports/{b.data["id"]}/download')
    assert f1.status_code == 200 and f1.content[:2] == b'PK' and f1.content == f2.content
    assert client_for('auditor').get(f'/api/v1/tally-exports/{b.data["id"]}/download').status_code == 403
    x = acc.get(f'/api/v1/tally-exports/{b.data["id"]}').data
    assert x['status'] == 'exported' and x['exportCount'] == 2 and 'acknowledge' in x['permittedTransitions']
    rej = x['items'][0]['voucherUid']
    a = acc.post(f'/api/v1/tally-exports/{b.data["id"]}/acknowledge', {'expectedVersion': x['version'], 'tallyRef': 'TallyPrime import log 11-Dec',
                                                                      'rejected': [{'voucherUid': rej, 'reason': 'Ledger not found'}]}, format='json')
    assert a.status_code == 200, a.data
    assert a.data['status'] == 'acknowledged' and a.data['reconciliation']['accepted'] == 3 and a.data['reconciliation']['rejected'] == 1 and not a.data['reconciliation']['ties']
    # a new posting plus the rejected voucher go into the next (delta) batch; accepted vouchers never repeat
    post_jv(acc, fin, [L('5900', dr=300, projectId=P()), L('3410', cr=300)], narrative='Courier of RA bill to NHAI PIU')
    d = acc.post('/api/v1/tally-exports', {'entityId': str(ent().pk), 'periodStart': str(start), 'periodEnd': str(TODAY)}, format='json', **key())
    assert d.status_code == 201, d.data
    assert d.data['kind'] == 'delta' and d.data['base']['id'] == b.data['id'] and d.data['dryRunOk']
    assert {i['voucherUid'] for i in d.data['items']} == {rej, TallyBatchItem.objects.filter(batch_id=d.data['id']).exclude(voucher_uid=rej).get().voucher_uid}
    assert len(d.data['items']) == 2
    assert Voucher.objects.filter(entity=ent(), status='posted').count() == 5
