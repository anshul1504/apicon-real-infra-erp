"""AC-01 / 02 / 08 / 13 + E2E-07 acceptance.
Chart: an account with postings cannot be physically deleted; codes are unique; closing is prospective; the group tree stays
acyclic and group totals reconcile with account totals. Journals: unbalanced or locked-period journals are rejected with no line
posted; maker ≠ checker; correction only by a linked reversal. Module events: nothing posts before the finance-signed posting
policy; each source key becomes exactly one voucher; an unmapped key stays a visible exception until mapped; system vouchers
are corrected in their module. Trial balance: debits equal credits and every figure drills to its voucher."""
from datetime import timedelta
from decimal import Decimal

import pytest

from accounting.models import GlAccount, Voucher, VoucherLine, SourceEvent, FiscalPeriod
from core.services import business_date
from hr.payroll_models import PayrollPosting
from hr.tests.test_hr import go, key, sky
from iam.models import User

pytestmark = pytest.mark.django_db
TODAY = business_date()


def ent(): return sky().entity


def books(client_for):
    acc = client_for('accountant')
    r = acc.post('/api/v1/gl-accounts/install', {'entityId': str(ent().pk)}, format='json')
    assert r.status_code == 201, r.data
    return acc, r.data


def code(c): return str(GlAccount.objects.get(entity=ent(), code=c).pk)


def jv(c, lines, on=None, expect=201, kind='manual', narrative='Site imprest top-up for Pier P4 night pour'):
    r = c.post('/api/v1/journals', {'entityId': str(ent().pk), 'kind': kind, 'voucherDate': str(on or TODAY), 'narrative': narrative, 'lines': lines},
               format='json', **key())
    assert r.status_code == expect, r.data
    return r.data


def L(acct, dr=0, cr=0, **kw): return {'accountId': code(acct), 'debit': str(dr), 'credit': str(cr), **kw}


def post_jv(acc, fin, lines, on=None, **kw):
    v = jv(acc, lines, on, **kw)
    go(acc, 'journals', v, 'submit')
    out = go(fin, 'journals', v, 'approve')
    assert out['status'] == 'posted', out
    return out


def sign_policy(acc, fin, pid):
    go(acc, 'posting-policies', {'id': pid}, 'submit')
    return go(fin, 'posting-policies', {'id': pid}, 'approve')


def test_chart_install_acyclic_groups_unique_codes_and_account_with_postings_cannot_be_deleted(client_for):
    acc, setup = books(client_for)
    assert acc.post('/api/v1/gl-accounts/install', {'entityId': str(ent().pk)}, format='json').status_code == 409
    fin = client_for('finance.checker')
    groups = {g['code']: g for g in acc.get('/api/v1/account-groups').data['items']}
    # acyclic: moving a parent group under its own child is refused
    sub = acc.post('/api/v1/account-groups', {'entityId': str(ent().pk), 'code': 'AS-CB-SITE', 'name': 'Site bank accounts', 'parentId': groups['AS-CB']['id']},
                   format='json')
    assert sub.status_code == 422 and 'holds accounts' in str(sub.data)  # a group with accounts cannot take sub-groups
    a1 = acc.post('/api/v1/account-groups', {'entityId': str(ent().pk), 'code': 'AS-DEP', 'name': 'Deposits', 'parentId': groups['AS']['id']}, format='json').data
    a2 = acc.post('/api/v1/account-groups', {'entityId': str(ent().pk), 'code': 'AS-DEP-EMD', 'name': 'EMD with govt departments', 'parentId': a1['id']},
                  format='json').data
    cyc = acc.patch(f"/api/v1/account-groups/{a1['id']}", {'expectedVersion': 1, 'parentId': a2['id']}, format='json')
    assert cyc.status_code == 409 and cyc.data['code'] == 'GROUP_CYCLE'
    # new bank account: draft → finance approves (maker cannot), duplicate code refused
    body = {'entityId': str(ent().pk), 'groupId': groups['AS-CB']['id'], 'code': '3420', 'name': 'SBI — NHAI escrow account', 'kind': 'bank',
            'bankName': 'State Bank of India', 'bankAccountLast4': '4321', 'ifsc': 'SBIN0001234'}
    new = acc.post('/api/v1/gl-accounts', body, format='json', **key())
    assert new.status_code == 201, new.data
    assert acc.post('/api/v1/gl-accounts', {**body, 'name': 'Duplicate'}, format='json', **key()).status_code == 409
    assert acc.post('/api/v1/gl-accounts', {**body, 'code': '1000'}, format='json', **key()).status_code == 409  # default chart code
    go(acc, 'gl-accounts', new.data, 'submit')
    assert 'approve' not in acc.get(f"/api/v1/gl-accounts/{new.data['id']}").data['permittedTransitions']
    ok = go(fin, 'gl-accounts', new.data, 'approve')
    assert ok['state'] == 'open'
    post_jv(acc, fin, [L('3420', dr=250000), L('3400', cr=250000)])
    # an account with postings is never physically deleted — it is closed prospectively
    d = acc.delete(f"/api/v1/gl-accounts/{new.data['id']}")
    assert d.status_code == 409 and d.data['code'] in ('ACCOUNT_HAS_POSTINGS', 'INVALID_TRANSITION')
    assert GlAccount.objects.filter(pk=new.data['id']).exists()
    cur = fin.get(f"/api/v1/gl-accounts/{new.data['id']}").data
    assert cur['hasPostings'] and cur['balance'] == {'amount': '250000.00', 'side': 'Dr'} and not cur['canDelete']
    assert fin.post(f"/api/v1/gl-accounts/{new.data['id']}/close", {'expectedVersion': cur['version'], 'closedFrom': str(TODAY), 'reason': 'Escrow closed'},
                    format='json').status_code == 422  # postings exist today → close after that
    closed = fin.post(f"/api/v1/gl-accounts/{new.data['id']}/close", {'expectedVersion': cur['version'], 'closedFrom': str(TODAY + timedelta(days=1)),
                                                                     'reason': 'Escrow closed by NHAI'}, format='json')
    assert closed.status_code == 200 and closed.data['closedFrom']
    late = jv(acc, [L('3420', cr=1000), L('3400', dr=1000)], TODAY + timedelta(days=2), expect=409)
    assert late['code'] == 'ACCOUNT_CLOSED'
    # a fresh draft without postings can be deleted
    tmp = acc.post('/api/v1/gl-accounts', {**body, 'code': '3421', 'name': 'Typo account'}, format='json', **key()).data
    assert acc.delete(f"/api/v1/gl-accounts/{tmp['id']}").status_code == 204
    # AC-02: group view totals equal the account view
    tree = acc.get('/api/v1/account-groups').data
    top = tree['tree']
    assert sum(Decimal(g['debit']) for g in top) == Decimal(tree['totals']['debit'])
    assert sum(Decimal(g['closingDr']) - Decimal(g['closingCr']) for g in top) == Decimal(tree['totals']['closingDr']) - Decimal(tree['totals']['closingCr'])


def test_journal_rejects_unbalanced_and_locked_period_without_posting_and_corrects_by_reversal(client_for):
    acc, _ = books(client_for)
    fin = client_for('finance.checker')
    before = VoucherLine.objects.count()
    bad = jv(acc, [L('5900', dr=5000), L('3410', cr=4999)], expect=422)
    assert bad['code'] == 'UNBALANCED' and VoucherLine.objects.count() == before and not Voucher.objects.filter(kind='manual').exists()
    assert jv(acc, [L('3300', dr=100), L('4000', cr=100, projectId=str(sky().pk))], expect=422)['code'] == 'CONTROL_ACCOUNT'  # receivable: module only
    assert jv(acc, [L('3410', dr=100), L('4000', cr=100)], expect=422)['code'] == 'PROJECT_REQUIRED'
    assert jv(acc, [L('3410', dr=100), L('3400', cr=100)], kind='opening', expect=201)  # opening balance JV (BS accounts only)
    # last month: post, then lock; a journal dated there is then refused with nothing written
    last = TODAY.replace(day=1) - timedelta(days=3)
    old = post_jv(acc, fin, [L('5400', dr=1180), L('3400', cr=1180)], last, narrative='SBI CC processing charges')
    assert acc.post(f"/api/v1/journals/{old['id']}/reverse", {'expectedVersion': old['version'], 'reason': 'x'}, format='json').status_code == 403
    per = FiscalPeriod.objects.get(entity=ent(), start=last.replace(day=1))
    for p in FiscalPeriod.objects.filter(entity=ent(), start__lt=per.start, status='open'): p.status = 'locked'; p.save()
    assert acc.post(f'/api/v1/fiscal-periods/{per.pk}/lock', {}, format='json').status_code == 403  # accountant cannot lock
    lk = fin.post(f'/api/v1/fiscal-periods/{per.pk}/lock', {'reason': 'Month-end close'}, format='json')
    assert lk.status_code == 200, lk.data
    n = VoucherLine.objects.count()
    locked = jv(acc, [L('5900', dr=500), L('3410', cr=500)], last, expect=409)
    assert locked['code'] == 'PERIOD_LOCKED' and VoucherLine.objects.count() == n
    # maker cannot approve own journal
    v = jv(acc, [L('5900', dr=2360, narration='Diesel for DG set'), L('3410', cr=2360)])
    go(acc, 'journals', v, 'submit')
    assert 'approve' not in acc.get(f"/api/v1/journals/{v['id']}").data['permittedTransitions']
    posted = go(fin, 'journals', v, 'approve')
    assert posted['status'] == 'posted' and all(x.posted for x in VoucherLine.objects.filter(voucher_id=v['id']))
    # correction by reversal in an open period; the original stays, linked both ways
    assert fin.post(f"/api/v1/journals/{old['id']}/reverse", {'expectedVersion': old['version'], 'reason': 'Bank refunded charges', 'on': str(last)},
                    format='json').status_code == 409  # locked period
    rv = fin.post(f"/api/v1/journals/{v['id']}/reverse", {'expectedVersion': posted['version'], 'reason': 'Charged to the wrong site'}, format='json')
    assert rv.status_code == 201, rv.data
    assert rv.data['kind'] == 'reversal' and rv.data['reversalOf']['id'] == v['id']
    assert {(x['account']['code'], x['debit'], x['credit']) for x in rv.data['lines']} == {('5900', '0.00', '2360.00'), ('3410', '2360.00', '0.00')}
    orig = fin.get(f"/api/v1/journals/{v['id']}").data
    assert orig['status'] == 'reversed' and orig['reversedBy']['id'] == rv.data['id']
    assert fin.post(f"/api/v1/journals/{v['id']}/reverse", {'expectedVersion': orig['version'], 'reason': 'again'}, format='json').status_code == 409
    # AC-08: debits = credits; drafts never count; the account drills to vouchers
    tb = acc.get('/api/v1/ledger/trial-balance', {'from': str(last.replace(day=1)), 'to': str(TODAY)}).data
    assert tb['balanced'] and tb['totals']['debit'] == tb['totals']['credit']
    row = next(r for r in tb['rows'] if r['code'] == '5900')
    assert row['debit'] == '2360.00' and row['credit'] == '2360.00' and row['closingDr'] == '0.00'
    led = acc.get(f"/api/v1/ledger/account/{code('5400')}", {'from': str(last.replace(day=1)), 'to': str(TODAY)}).data
    assert [r['documentNo'] for r in led['rows']] == [old['documentNo']] and led['closing'] == '1180.00' and led['closingSide'] == 'Dr'
    assert acc.get('/api/v1/ledger/trial-balance', {'export': 'csv'}).status_code == 200


def test_module_postings_wait_for_signed_policy_post_once_and_unmapped_keys_stay_exceptions(client_for):
    acc, setup = books(client_for)
    fin = client_for('finance.checker')
    e, p = ent(), sky()
    actor = User.objects.get(username='payroll')

    def payroll(n, entries):
        tot = sum(Decimal(x['debit']) for x in entries)
        return PayrollPosting.objects.create(org=e.org, entity=e, source_key=f'payroll-run:test{n}:accrual', kind='payroll_accrual', on=TODAY,
                                             entries=entries, debit_total=tot, credit_total=tot, actor=actor)
    payroll(1, [{'account': 'SALARY_AND_WAGES', 'debit': '52000.00', 'credit': '0', 'projectId': str(p.pk)},
                {'account': 'EMPLOYER_PF_CONTRIBUTION', 'debit': '1800.00', 'credit': '0', 'projectId': str(p.pk)},
                {'account': 'NET_SALARY_PAYABLE', 'debit': '0', 'credit': '48600.00'}, {'account': 'PF_PAYABLE', 'debit': '0', 'credit': '3600.00'},
                {'account': 'PROFESSION_TAX_PAYABLE', 'debit': '0', 'credit': '200.00'}, {'account': 'TDS_PAYABLE_SALARY', 'debit': '0', 'credit': '1400.00'}])
    payroll(2, [{'account': 'NIGHT_POUR_ALLOWANCE', 'debit': '900.00', 'credit': '0'}, {'account': 'NET_SALARY_PAYABLE', 'debit': '0', 'credit': '900.00'}])
    # nothing posts before the finance checker signs the posting policy (E2E-07)
    s = acc.post('/api/v1/ledger/sync', {'entityId': str(e.pk)}, format='json').data
    assert s == {'posted': 0, 'exceptions': 2} and set(SourceEvent.objects.values_list('error_code', flat=True)) == {'NO_POLICY'}
    assert not Voucher.objects.filter(kind='system').exists()
    pol = sign_policy(acc, fin, setup['policyId'])
    assert pol['status'] == 'approved'
    acc.post('/api/v1/ledger/sync', {'entityId': str(e.pk)}, format='json')
    ev1, ev2 = SourceEvent.objects.get(source_key='payroll-run:test1:accrual'), SourceEvent.objects.get(source_key='payroll-run:test2:accrual')
    assert ev1.status == 'posted' and ev1.voucher.debit_total == Decimal('53800.00')
    assert ev2.status == 'exception' and ev2.error_code == 'UNMAPPED_KEY' and ev2.missing_keys == ['NIGHT_POUR_ALLOWANCE']
    summary = acc.get('/api/v1/ledger').data
    assert summary['unmapped'] == [{'key': 'NIGHT_POUR_ALLOWANCE', 'events': 1}]
    # re-sync never posts twice
    for _ in range(2): acc.post('/api/v1/ledger/sync', {'entityId': str(e.pk)}, format='json')
    assert Voucher.objects.filter(source_key='payroll-run:test1:accrual').count() == 1 and Voucher.objects.filter(kind='system').count() == 1
    # system vouchers are corrected in the source module, not by a JV reversal
    sv = fin.get(f'/api/v1/journals/{ev1.voucher_id}').data
    assert sv['sourceType'] == 'payroll' and sv['kind'] == 'system' and 'reverse' not in sv['permittedTransitions']
    assert fin.post(f'/api/v1/journals/{ev1.voucher_id}/reverse', {'expectedVersion': sv['version'], 'reason': 'x'}, format='json').data['code'] == 'SOURCE_OWNED'
    # the accountant maps the new key in a revised policy; once signed, the exception posts
    rev = acc.post('/api/v1/posting-policies/revise', {'fromId': setup['policyId']}, format='json')
    assert rev.status_code == 201, rev.data
    rules = rev.data['rules'] + [{'key': 'NIGHT_POUR_ALLOWANCE', 'accountId': code('5200'), 'note': 'Site night-pour allowance'}]
    upd = acc.patch(f"/api/v1/posting-policies/{rev.data['id']}", {'expectedVersion': rev.data['version'], 'rules': rules}, format='json')
    assert upd.status_code == 200, upd.data
    sign_policy(acc, fin, rev.data['id'])
    acc.post('/api/v1/ledger/sync', {'entityId': str(e.pk)}, format='json')
    ev2.refresh_from_db()
    assert ev2.status == 'posted' and acc.get('/api/v1/ledger').data['unmapped'] == []
    tb = acc.get('/api/v1/ledger/trial-balance').data
    assert tb['balanced'] and tb['unpostedEvents'] == 0
    sal = next(r for r in tb['rows'] if r['code'] == '5200')
    assert sal['debit'] == '52900.00'
    proj = acc.get('/api/v1/ledger/trial-balance', {'project': str(p.pk)}).data
    assert next(r for r in proj['rows'] if r['code'] == '5200')['debit'] == '52000.00'  # project dimension kept from the source line


def test_books_scope_maker_checker_roles(client_for):
    acc, _ = books(client_for)
    apar, mgmt, emp = client_for('accounts'), client_for('mgmt'), client_for('emp.sky')
    assert apar.get('/api/v1/ledger/trial-balance').status_code == 200
    assert apar.post('/api/v1/journals', {'entityId': str(ent().pk), 'voucherDate': str(TODAY), 'narrative': 'x', 'lines': []}, format='json', **key()).status_code == 404
    assert mgmt.get('/api/v1/gl-accounts').status_code == 200 and mgmt.post('/api/v1/gl-accounts/install', {'entityId': str(ent().pk)}, format='json').status_code == 404
    assert emp.get('/api/v1/ledger/trial-balance').status_code == 404 and emp.get('/api/v1/journals').data['items'] == []
    fin = client_for('finance.checker')
    assert fin.post('/api/v1/journals', {'entityId': str(ent().pk), 'voucherDate': str(TODAY), 'narrative': 'x', 'lines': []}, format='json', **key()).status_code == 404
