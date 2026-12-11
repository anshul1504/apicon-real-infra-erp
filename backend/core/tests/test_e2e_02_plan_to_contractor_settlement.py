"""E2E-02 Plan to contractor settlement: released work order (project WBS) → verified measurement book → failed QC holds the
bill → rectified / re-inspected → contractor bill (only verified qty is billable; a higher claim needs a reconciliation reason)
→ checker + finance approval → AP accrual posted once to the ledger → budget actual (sub-contract) carries the bill once and the
work order stays a commitment → part payment from Accounts → contractor settlement pays only the rest."""
from decimal import Decimal

import pytest

from accounting.models import SourceEvent
from accounting.tests.test_ledger import code, ent
from accounting.tests.test_payments import ready
from contracts.models import ContractorApEvent, ContractorBill
from core.services import business_date
from projects import budgets

pytestmark = pytest.mark.django_db
BASE = '/api/v1/contractor-bills'


def test_e2e02_wo_measurement_qc_bill_ledger_budget_and_settlement(seeded, client_for):
    from contracts.tests.test_bills import body, draft, settlement
    from contracts.tests.test_execution import attach, verified
    from contracts.tests.test_work_orders import go, key, release
    from quality.tests.test_inspections import act, failed_inspection, respond
    acc, fin = ready(client_for)
    _, wo = release(client_for)
    mb = verified(client_for, wo, '10')  # verified work, separate from progress reported in DPRs
    c = client_for('accounts')
    # only eligible (verified) quantity can be invoiced: a claim of 12 without reason is refused
    assert c.post(BASE, body(wo, mb, 'E2E/WO/INV/1', claimed='12'), format='json', **key()).status_code == 422
    qc = failed_inspection(client_for, woId=wo['id'])
    d = draft(client_for, wo, mb, 'E2E/WO/INV/1', reconciliationReason='Contractor claimed 12, MB verified 10',
              allocations=[{'measurementId': mb['id'], 'claimedQty': '12'}])
    attach(c, d, 'contracts.contractorbill')
    assert go(c, d, 'submit', BASE).data['code'] == 'QC_BILLING_HOLD'
    assert act(client_for('qa.lead'), 'quality-inspections', qc, 'approve').status_code == 200
    assert act(client_for('qa.sky'), 'quality-inspections', qc, 'revise', 'Rectified').status_code == 200
    respond(client_for, qc, 'pass', remark='Rechecked after rectification')
    assert act(client_for('qa.sky'), 'quality-inspections', qc, 'submit').status_code == 200
    assert act(client_for('qa.lead'), 'quality-inspections', qc, 'approve').status_code == 200
    assert go(c, d, 'submit', BASE).data['status'] == 'in_review'
    assert go(client_for('billing.sky'), d, 'approve', BASE, note='Measurements reconciled').status_code == 200
    out = go(client_for('finance.checker'), d, 'approve', BASE, note='Financial basis verified').data
    assert out['status'] == 'posted' and out['allocations'][0]['certifiedQty'] == '10' and Decimal(out['claimedAmount']) > Decimal(out['gross'])
    bill = ContractorBill.objects.get(pk=d['id'])
    ev = ContractorApEvent.objects.get(bill_id=bill.pk, kind='bill'); assert ev.debit_total == ev.credit_total == bill.gross
    # accrual reaches the books once
    fin.post('/api/v1/ledger/sync', {'entityId': str(ent().pk)}, format='json'); fin.post('/api/v1/ledger/sync', {'entityId': str(ent().pk)}, format='json')
    se = SourceEvent.objects.filter(source_type__startswith='contract', status='posted')
    assert se.count() >= 1 and all(s.voucher.debit_total == s.voucher.credit_total for s in se)
    assert SourceEvent.objects.filter(source_key=se.first().source_key).count() == 1
    # project cost: one actual for the bill; the WO remains the commitment for forecasting
    ctl = budgets.controls(bill.project)
    assert sum(r['actualByCategory'].get('subcontract', 0) for r in ctl['rows']) == bill.gross
    # part payment from Accounts, rest through the contractor settlement — never more than payable in total
    half = (bill.net_payable / 2).quantize(Decimal('0.01'))
    r = acc.post('/api/v1/vendor-payments', {'entityId': str(bill.entity_id), 'party': 'contractor', 'vendorId': str(bill.vendor_id), 'bankAccountId': code('3400'),
                                             'payDate': str(business_date()), 'mode': 'RTGS', 'lines': [{'billId': str(bill.pk), 'amount': str(half)}]}, format='json', **key())
    assert r.status_code == 201, r.data
    v = r.data
    acc.post(f"/api/v1/vendor-payments/{v['id']}/transitions", {'expectedVersion': v['version'], 'action': 'submit'}, format='json')
    cur = fin.get(f"/api/v1/vendor-payments/{v['id']}").data
    assert fin.post(f"/api/v1/vendor-payments/{v['id']}/transitions", {'expectedVersion': cur['version'], 'action': 'approve'}, format='json').data['status'] == 'approved'
    over = c.post('/api/v1/contractor-settlements', {'woId': wo['id'], 'kind': 'payment', 'amount': str(bill.net_payable), 'on': str(business_date()),
                                                     'reference': 'E2E/PAY/ALL', 'billId': str(bill.pk)}, format='json', **key())
    assert over.status_code == 409 and over.data['code'] == 'PAYMENT_EXCESS'
    assert settlement(client_for, wo, 'payment', str(bill.net_payable - half), 'E2E/PAY/REST', {'id': str(bill.pk)})['status'] == 'posted'
