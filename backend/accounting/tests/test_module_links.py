"""Cross-module links (audit 2026-12-11).
Ledger: stores issues / returns, machine fuel, asset capitalisation / depreciation (and its reversal) / disposal and direct-pay
labour wages + payments reach the books through the signed posting policy, balanced and once; a policy revision proposes the
standard account for new module keys. Contracts: failed mandatory QC on billed work holds the contractor bill, and a contractor
settlement cannot pay what an approved Accounts vendor payment already holds. Budget actuals include sub-contract work."""
from decimal import Decimal

import pytest

from accounting import services as svc
from accounting.models import SourceEvent, PostingPolicy
from contracts.models import ContractorBill
from core.services import business_date
from projects import budgets
from .test_ledger import ent
from .test_payments import ready

pytestmark = pytest.mark.django_db


def test_stores_fuel_assets_and_labour_post_to_ledger_once_balanced_and_revision_proposes_new_keys(seeded, client_for):
    from assets.tests.test_assets import test_depreciation_posts_once_per_asset_and_period_with_reversal as dep, test_disposal_freezes_book_value_once_and_retires_asset as disp
    from labour.tests.test_labour import test_failed_transfer_never_marks_paid_and_retry_keeps_obligation as wages
    from plant.tests.test_plant import test_fuel_issue_posts_one_inventory_debit_and_rejects_quarantine as fuel
    acc, fin = ready(client_for)
    dep(client_for); disp(client_for); wages(client_for); fuel(client_for)
    svc.sync()
    evs = SourceEvent.objects.filter(source_type__in=['stores', 'assets', 'labour'])
    kinds = set(evs.values_list('source_type', 'kind'))
    assert {('assets', 'capitalise'), ('assets', 'depreciation_post'), ('assets', 'depreciation_reverse'), ('assets', 'disposal'),
            ('labour', 'wage_accrual'), ('labour', 'wage_payment'), ('stores', 'fuel')} <= kinds, kinds
    bad = list(evs.exclude(status='posted').values_list('source_key', 'error_code', 'error'))
    assert not bad, bad
    for e in evs:
        assert e.voucher.debit_total == e.voucher.credit_total > 0
    n = evs.count()
    svc.sync()
    assert SourceEvent.objects.filter(source_type__in=['stores', 'assets', 'labour']).count() == n  # once only
    tb = svc.trial_balance(ent(), svc.fy_start(ent(), business_date()), business_date())
    assert tb['balanced']
    # a revision of the signed policy keeps every mapping and proposes the standard account for keys added later
    p = PostingPolicy.objects.filter(entity=ent(), status='approved').first()
    old = [r for r in p.rules if r['key'] not in ('DEPRECIATION', 'LABOUR_WAGES')]
    keys = {r['key']: r['accountCode'] for r in svc.with_default_rules(ent(), old)}
    assert keys['DEPRECIATION'] == '5500' and keys['LABOUR_WAGES'] == '5200' and len(keys) == len(p.rules)


def test_failed_qc_holds_contractor_bill_and_settlement_respects_accounts_vendor_payment(seeded, client_for):
    from contracts.tests.test_work_orders import release, go
    from contracts.tests.test_execution import verified, attach
    from contracts.tests.test_bills import draft, settlement
    from quality.tests.test_inspections import failed_inspection, act, respond
    from hr.tests.test_hr import key
    _, wo = release(client_for)
    mb = verified(client_for, wo, '10')
    qc = failed_inspection(client_for, woId=wo['id'])
    c = client_for('accounts')
    d = draft(client_for, wo, mb)
    attach(c, d, 'contracts.contractorbill')
    r = go(c, d, 'submit', '/api/v1/contractor-bills')
    assert r.status_code == 409 and r.data['code'] == 'QC_BILLING_HOLD', r.data
    # rectified and reinspected → the bill can go
    assert act(client_for('qa.lead'), 'quality-inspections', qc, 'approve').status_code == 200
    assert act(client_for('qa.sky'), 'quality-inspections', qc, 'revise', 'Rectified').status_code == 200
    respond(client_for, qc, 'pass', remark='Rechecked after rectification')
    assert act(client_for('qa.sky'), 'quality-inspections', qc, 'submit').status_code == 200
    assert act(client_for('qa.lead'), 'quality-inspections', qc, 'approve').status_code == 200
    assert go(c, d, 'submit', '/api/v1/contractor-bills').data['status'] == 'in_review'
    assert go(client_for('billing.sky'), d, 'approve', '/api/v1/contractor-bills', note='Measurements reconciled').status_code == 200
    out = go(client_for('finance.checker'), d, 'approve', '/api/v1/contractor-bills', note='Financial basis verified')
    assert out.data['status'] == 'posted', out.data
    bill = ContractorBill.objects.get(pk=d['id'])
    # budget actual now carries the certified sub-contract value against the work-order line's WBS
    ctl = budgets.controls(bill.project)
    assert any(r['actualByCategory'].get('subcontract') == bill.gross for r in ctl['rows'])
    # Accounts approves a vendor payment for part of the bill → Contracts cannot pay the full bill again
    acc, fin = ready(client_for)
    from accounting.tests.test_ledger import code
    half = (bill.net_payable / 2).quantize(Decimal('0.01'))
    r = acc.post('/api/v1/vendor-payments', {'entityId': str(bill.entity_id), 'party': 'contractor', 'vendorId': str(bill.vendor_id), 'bankAccountId': code('3400'),
                                             'payDate': str(business_date()), 'mode': 'RTGS', 'lines': [{'billId': str(bill.pk), 'amount': str(half)}]}, format='json', **key())
    assert r.status_code == 201, r.data
    v = r.data
    assert acc.post(f"/api/v1/vendor-payments/{v['id']}/transitions", {'expectedVersion': v['version'], 'action': 'submit'}, format='json').status_code == 200
    cur = fin.get(f"/api/v1/vendor-payments/{v['id']}").data
    assert fin.post(f"/api/v1/vendor-payments/{v['id']}/transitions", {'expectedVersion': cur['version'], 'action': 'approve'}, format='json').data['status'] == 'approved'
    data = {'woId': wo['id'], 'kind': 'payment', 'amount': str(bill.net_payable), 'on': str(business_date()), 'reference': 'BANK/PAY/LINK', 'billId': str(bill.pk)}
    r = c.post('/api/v1/contractor-settlements', data, format='json', **key())
    assert r.status_code == 409 and r.data['code'] == 'PAYMENT_EXCESS' and 'Accounts vendor payment' in r.data['message'], r.data
    assert settlement(client_for, wo, 'payment', str(bill.net_payable - half), 'BANK/PAY/REST', {'id': str(bill.pk)})['status'] == 'posted'
