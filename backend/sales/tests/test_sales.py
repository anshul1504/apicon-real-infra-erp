"""SL-01–07 acceptance: revisions keep issued rates, one bill per verified measurement, abstract = bill, immutable
submission packets, partial certificates keep withheld work visible, receipts post once per bank reference, MIS counts
only posted collections."""
import io
import uuid
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from core.services import business_date
from iam.models import User
from projects.models import AdvanceRecovery, ContractAdvance, LdEntry
from projects.tests.test_work_and_boq import approved_work, approved_agreement, approve_sor, boq, act as boq_act, proof as boq_proof
from sales.models import ClientBillAllocation, ReceivableEvent, WithheldItem

pytestmark = pytest.mark.django_db
TODAY = lambda: str(business_date())


def key(): return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}


def agreement_with_boq(client_for):
    w = approved_work(client_for); a = approved_agreement(client_for); s = approve_sor(client_for, w)
    r = boq(client_for, w, a, s); assert r.status_code == 201, r.data; b = r.data
    boq_proof(client_for, b, 'projects.billofquantities'); boq_act(client_for, b, 'submit', 'client-boqs')
    assert boq_act(client_for, b, 'approve', 'client-boqs', 'pm.sky').status_code == 200
    return a


def go(c, path, d, action, note=''):
    cur = c.get(f'/api/v1/{path}/{d["id"]}').data
    return c.post(f'/api/v1/{path}/{d["id"]}/transitions', {'expectedVersion': cur['version'], 'action': action, 'note': note}, format='json')


def attach(c, d, owner, name='proof.png'):
    b = io.BytesIO(); Image.new('RGB', (20, 20), 'white').save(b, format='PNG')
    r = c.post('/api/v1/files/uploads', {'entityId': d['entityId'], 'ownerType': owner, 'ownerId': d['id'], 'operationId': str(uuid.uuid4()),
                                         'file': SimpleUploadedFile(name, b.getvalue(), content_type='image/png')}, format='multipart')
    assert r.status_code == 201, r.data; f = r.data
    assert c.post(f"/api/v1/files/{f['id']}/complete", {'expectedVersion': f['version'], 'checksum': f['checksum']}, format='json').status_code == 200


def approved_order(client_for, a):
    c = client_for('billing.sky')
    r = c.post('/api/v1/sales-orders', {'agreementId': a['id'], 'clientGstin': '08AAAAA0000A1Z5'}, format='json', **key()); assert r.status_code == 201, r.data
    o = r.data; assert o['total'] == '490000' and o['billingModel'] == 'item_rate'
    assert go(c, 'sales-orders', o, 'submit').status_code == 200
    assert go(c, 'sales-orders', o, 'approve').status_code == 403
    r = go(client_for('pm.sky'), 'sales-orders', o, 'approve'); assert r.status_code == 200, r.data
    return r.data


def measured(client_for, a, qty, line='1.01'):
    c = client_for('billing.sky')
    r = c.post('/api/v1/client-measurements', {'agreementId': a['id'], 'lineKey': line, 'measuredOn': TODAY(), 'location': 'Pier P2 pile cap', 'chainage': '12+450',
                                               'jointRef': f'JMR-{uuid.uuid4().hex[:6]}', 'rows': [{'description': 'Pile cap concrete', 'nos': '1', 'length': str(qty)}]}, format='json', **key())
    assert r.status_code == 201, r.data; m = r.data
    assert go(c, 'client-measurements', m, 'submit').status_code == 200
    r = go(client_for('measurement.sky'), 'client-measurements', m, 'approve'); assert r.status_code == 200, r.data
    return r.data


def bill(client_for, a, ms=(), withheld=(), expect=201, **extra):
    r = client_for('billing.sky').post('/api/v1/ra-bills', {'agreementId': a['id'], 'billDate': TODAY(), 'measurementIds': [m['id'] for m in ms],
                                                            'withheldIds': list(withheld), **extra}, format='json', **key())
    assert r.status_code == expect, r.data
    return r.data


def approved_bill(client_for, a, ms=(), withheld=(), **extra):
    b = bill(client_for, a, ms, withheld, **extra); c = client_for('billing.sky')
    assert go(c, 'ra-bills', b, 'submit').status_code == 200
    r = go(client_for('pm.sky'), 'ra-bills', b, 'approve'); assert r.status_code == 200, r.data
    return r.data


def dispatched(client_for, b):
    c = client_for('billing.sky'); cur = c.get(f"/api/v1/ra-bills/{b['id']}").data
    r = c.post(f"/api/v1/ra-bills/{b['id']}/dispatch", {'expectedVersion': cur['version'], 'submittedOn': TODAY(), 'recipient': 'Executive Engineer',
                                                         'recipientOffice': 'PWD NH Division, Jaipur', 'letterRef': f'APC/BILL/{uuid.uuid4().hex[:5]}'}, format='json')
    assert r.status_code == 200, r.data
    return r.data


def certified(client_for, b, lines=None, cert_no=None, finance=True):
    c = client_for('billing.sky')
    r = c.post('/api/v1/client-certificates', {'billId': b['id'], 'certNo': cert_no or f'EE/CERT/{uuid.uuid4().hex[:5]}', 'certDate': TODAY(),
                                               'certifiedByName': 'Executive Engineer, NH Division', 'lines': lines or []}, format='json', **key())
    assert r.status_code == 201, r.data; x = r.data
    assert go(c, 'client-certificates', x, 'submit').data['code'] == 'PROOF_REQUIRED'
    attach(c, x, 'sales.clientcertificate')
    assert go(c, 'client-certificates', x, 'submit').status_code == 200
    if not finance: return x
    assert go(c, 'client-certificates', x, 'approve').status_code == 403
    r = go(client_for('finance.checker'), 'client-certificates', x, 'approve'); assert r.status_code == 200, r.data
    return r.data


def test_order_revision_preserves_issued_bill_rates_and_history(seeded, client_for):
    a = agreement_with_boq(client_for); o = approved_order(client_for, a)
    c = client_for('billing.sky')
    assert c.post('/api/v1/sales-orders', {'agreementId': a['id']}, format='json', **key()).data['code'] == 'ORDER_EXISTS'
    b1 = approved_bill(client_for, a, [measured(client_for, a, 4)])
    assert b1['gross'] == '196000' and b1['lines'][0]['rate'] == '49000' and b1['abstract']['totals']['current'] == '196000'
    dispatched(client_for, b1)
    rev = c.post(f"/api/v1/sales-orders/{o['id']}/revise", {'reason': 'Variation order VO-1: rate revision and quantity deviation'}, format='json'); assert rev.status_code == 201, rev.data
    v = rev.data; assert v['revision'] == 1 and v['status'] == 'draft'
    low = c.patch(f"/api/v1/sales-orders/{v['id']}", {'expectedVersion': v['version'], 'billingModel': 'item_rate',
                  'lines': [{'code': '1.01', 'description': 'Structural concrete', 'uom': 'MT', 'qty': '3', 'rate': '50000'}]}, format='json'); assert low.status_code == 200, low.data
    assert go(c, 'sales-orders', low.data, 'submit').data['code'] == 'REVISION_BELOW_BILLED'
    ok = c.patch(f"/api/v1/sales-orders/{v['id']}", {'expectedVersion': low.data['version'], 'billingModel': 'item_rate',
                 'lines': [{'code': '1.01', 'description': 'Structural concrete', 'uom': 'MT', 'qty': '12', 'rate': '50000'}]}, format='json'); assert ok.status_code == 200, ok.data
    assert go(c, 'sales-orders', ok.data, 'submit').status_code == 200
    assert go(client_for('pm.sky'), 'sales-orders', ok.data, 'approve').status_code == 200
    assert c.get(f"/api/v1/sales-orders/{o['id']}").data['status'] == 'superseded'
    issued = c.get(f"/api/v1/ra-bills/{b1['id']}").data
    assert issued['lines'][0]['rate'] == '49000' and issued['lines'][0]['rateRevision'] == 0 and issued['abstract']['totals']['current'] == '196000'
    b2 = bill(client_for, a, [measured(client_for, a, 6)])
    ln = b2['lines'][0]
    assert ln['rate'] == '50000' and ln['priorQty'] == '4' and ln['priorAmount'] == '196000' and ln['currentAmount'] == '300000' and ln['cumulativeQty'] == '10'
    hist = c.get(f"/api/v1/sales-orders/{ok.data['id']}").data['revisions']
    assert [(h['revision'], h['status']) for h in hist] == [(0, 'superseded'), (1, 'approved')]


def test_second_running_bill_cannot_consume_same_measurement(seeded, client_for):
    a = agreement_with_boq(client_for); approved_order(client_for, a)
    c = client_for('billing.sky')
    over = c.post('/api/v1/client-measurements', {'agreementId': a['id'], 'lineKey': '1.01', 'measuredOn': TODAY(), 'location': 'P1', 'jointRef': 'JMR-X', 'qty': '11'}, format='json', **key())
    assert over.status_code == 409 and over.data['code'] == 'EXCESS_OVER_ORDER'
    draft = c.post('/api/v1/client-measurements', {'agreementId': a['id'], 'lineKey': '1.01', 'measuredOn': TODAY(), 'location': 'P1', 'jointRef': 'JMR-D', 'qty': '1'}, format='json', **key()).data
    assert bill(client_for, a, [draft], expect=409)['code'] == 'MEASUREMENT_NOT_VERIFIED'
    m = measured(client_for, a, 3)
    b1 = bill(client_for, a, [m])
    assert bill(client_for, a, [m], expect=409)['code'] == 'OPEN_BILL_EXISTS'
    go(c, 'ra-bills', b1, 'submit'); go(client_for('pm.sky'), 'ra-bills', b1, 'approve'); dispatched(client_for, b1)
    assert bill(client_for, a, [m], expect=409)['code'] == 'ALREADY_BILLED'
    with pytest.raises(IntegrityError), transaction.atomic():
        from sales.models import RaBill, ClientMeasurement
        ClientBillAllocation.objects.create(bill=RaBill.objects.get(pk=b1['id']), measurement=ClientMeasurement.objects.get(pk=m['id']), qty=3)
    avail = c.get(f"/api/v1/ra-bills/available?agreement={a['id']}").data
    assert m['id'] not in [x['id'] for x in avail['measurements']]
    assert client_for('pm.met').get(f"/api/v1/ra-bills/{b1['id']}").status_code == 404
    assert client_for('vendor.western').get(f"/api/v1/ra-bills/{b1['id']}").status_code == 404
    assert client_for('finance.checker').post('/api/v1/ra-bills', {'agreementId': a['id'], 'billDate': TODAY(), 'measurementIds': [m['id']]}, format='json', **key()).status_code == 404


def test_abstract_matches_bill_and_client_return_keeps_submitted_packet(seeded, client_for):
    a = agreement_with_boq(client_for); approved_order(client_for, a)
    c = client_for('billing.sky')
    b = approved_bill(client_for, a, [measured(client_for, a, 2), measured(client_for, a, 1.5)])
    ab = b['abstract']
    assert ab['totals']['current'] == b['gross'] == '171500' and sum(Decimal(g['current']) for g in ab['groups']) == Decimal(b['gross'])
    assert len(b['lines'][0]['sources']) == 2 and b['abstractHash']
    assert Decimal(b['gstAmount']) == Decimal('30870') and Decimal(b['invoiceTotal']) == Decimal('202370')
    ded = {d['code']: Decimal(d['amount']) for d in b['deductions']}
    assert ded['retention'] == Decimal('8575') and ded['income_tax_tds'] == Decimal('3430') and ded['gst_tds'] == Decimal('3430') and ded['labour_cess'] == Decimal('1715')
    assert Decimal(b['netReceivable']) == Decimal(b['invoiceTotal']) - sum(ded.values())
    d = dispatched(client_for, b); sub = d['submission']
    assert d['status'] == 'submitted' and sub['packetHash']
    assert c.get(f"/api/v1/ra-bills/{b['id']}/packet").data['verified'] is True
    cur = c.get(f"/api/v1/ra-bills/{b['id']}").data
    assert c.post(f"/api/v1/ra-bills/{b['id']}/dispatch", {'expectedVersion': cur['version'], 'submittedOn': TODAY(), 'recipient': 'EE', 'recipientOffice': 'X', 'letterRef': 'Y'}, format='json').status_code == 409
    ack = c.post(f"/api/v1/ra-bills/{b['id']}/acknowledge", {'submissionVersion': sub['version'], 'on': TODAY(), 'ref': 'Inward 4411'}, format='json'); assert ack.status_code == 200, ack.data
    sub = ack.data['submission']
    ret = c.post(f"/api/v1/ra-bills/{b['id']}/client-return", {'submissionVersion': sub['version'], 'on': TODAY(), 'reason': 'Attach test certificates for pile cap concrete'}, format='json')
    assert ret.status_code == 201, ret.data; n = ret.data
    assert n['revision'] == 1 and n['raNo'] == b['raNo'] and n['status'] == 'draft' and n['gross'] == b['gross'] and n['supersedesId'] == b['id']
    old = c.get(f"/api/v1/ra-bills/{b['id']}").data
    assert old['status'] == 'superseded' and old['submission']['status'] == 'returned' and old['submission']['packetHash'] == sub['packetHash']
    assert old['submission']['submittedOn'] == sub['submittedOn'] and c.get(f"/api/v1/ra-bills/{b['id']}/packet").data['verified'] is True
    assert len(n['measurementIds']) == 2 and ClientBillAllocation.objects.filter(bill_id=b['id'], active=True).count() == 0
    go(c, 'ra-bills', n, 'submit'); go(client_for('pm.sky'), 'ra-bills', n, 'approve')
    resub = dispatched(client_for, n)['submission']
    assert resub['id'] != sub['id'] and resub['documentNo'] != sub['documentNo']


def test_partial_certificate_keeps_uncertified_portion_for_follow_up(seeded, client_for):
    a = agreement_with_boq(client_for); approved_order(client_for, a)
    b = approved_bill(client_for, a, [measured(client_for, a, 4)]); dispatched(client_for, b)
    bad = client_for('billing.sky').post('/api/v1/client-certificates', {'billId': b['id'], 'certNo': 'EE-1', 'certDate': TODAY(), 'certifiedByName': 'EE',
                                                                         'lines': [{'lineKey': '1.01', 'certifiedQty': '3'}]}, format='json', **key())
    assert bad.status_code == 422
    x = certified(client_for, b, [{'lineKey': '1.01', 'certifiedQty': '3', 'withheldReason': 'Cube test results awaited for 1 MT'}], cert_no='EE/2026/17')
    assert x['partial'] and x['certifiedGross'] == '147000' and x['withheldGross'] == '49000'
    assert x['withheld'][0]['status'] == 'open' and x['withheld'][0]['qty'] == '1'
    ev = ReceivableEvent.objects.get(certificate_id=x['id'], kind='certificate'); assert ev.debit_total == ev.credit_total
    assert Decimal(x['netCertified']) == Decimal(x['outstanding']) > 0
    c = client_for('billing.sky')
    assert c.get(f"/api/v1/ra-bills/{b['id']}").data['status'] == 'part_certified'
    dup = c.post('/api/v1/client-certificates', {'billId': b['id'], 'certNo': 'EE/2026/17', 'certDate': TODAY(), 'certifiedByName': 'EE'}, format='json', **key())
    assert dup.status_code == 409
    follow = c.get('/api/v1/client-certificates/withheld?status=open').data['items']; assert len(follow) == 1
    wid = follow[0]['id']
    b2 = approved_bill(client_for, a, [measured(client_for, a, 2)], withheld=[wid])
    ln = b2['lines'][0]; assert ln['priorQty'] == '3' and ln['reclaimedQty'] == '1' and ln['currentQty'] == '2' and ln['cumulativeQty'] == '6'
    assert b2['gross'] == '147000'
    dispatched(client_for, b2); x2 = certified(client_for, b2)
    assert not x2['partial'] and WithheldItem.objects.get(pk=wid).status == 'reclaimed'
    corr = c.post('/api/v1/client-certificates', {'billId': b2['id'], 'certNo': 'EE/2026/17-A', 'certDate': TODAY(), 'certifiedByName': 'EE', 'correctsId': x2['id'],
                                                  'correctionReason': 'Arithmetic correction by division'}, format='json', **key())
    assert corr.status_code == 201, corr.data
    attach(c, corr.data, 'sales.clientcertificate'); go(c, 'client-certificates', corr.data, 'submit')
    assert go(client_for('finance.checker'), 'client-certificates', corr.data, 'approve').status_code == 200
    assert c.get(f"/api/v1/client-certificates/{x2['id']}").data['status'] == 'superseded'
    assert ReceivableEvent.objects.filter(certificate_id=x2['id'], kind='certificate_reversal').count() == 1


def test_receipt_duplicate_reference_posts_once_and_mis_counts_posted_only(seeded, client_for):
    a = agreement_with_boq(client_for); approved_order(client_for, a)
    b = approved_bill(client_for, a, [measured(client_for, a, 4)]); dispatched(client_for, b); x = certified(client_for, b)
    out = Decimal(x['outstanding']); ac = client_for('accounts'); fin = client_for('finance.checker')
    r = ac.post('/api/v1/client-receipts', {'agreementId': a['id'], 'bankRef': 'utr-sbin-0001', 'receivedOn': TODAY(), 'amount': str(out + 1000), 'mode': 'RTGS',
                                            'bankAccount': 'SBI CC A/c 1234', 'allocations': [{'certificateId': x['id'], 'amount': str(out + 1)}]}, format='json', **key())
    assert r.status_code == 409 and r.data['code'] == 'OVER_ALLOCATION'
    r = ac.post('/api/v1/client-receipts', {'agreementId': a['id'], 'bankRef': 'utr-sbin-0001', 'receivedOn': TODAY(), 'amount': str(out + 1000), 'mode': 'RTGS',
                                            'bankAccount': 'SBI CC A/c 1234', 'allocations': [{'certificateId': x['id'], 'amount': str(out)}]}, format='json', **key())
    assert r.status_code == 201, r.data; rc = r.data; assert rc['onAccount'] == '1000' and rc['duplicateOf'] is None
    mis = client_for('pm.sky').get('/api/v1/sales-mis').data
    row = [x for x in mis['rows'] if x['agreementId'] == a['id']][0]; assert row['collected'] == '0' and Decimal(row['outstanding']) == out
    assert go(ac, 'client-receipts', rc, 'submit').data['code'] == 'PROOF_REQUIRED'
    attach(ac, rc, 'sales.clientreceipt'); assert go(ac, 'client-receipts', rc, 'submit').status_code == 200
    assert go(ac, 'client-receipts', rc, 'approve').status_code == 403
    posted = go(fin, 'client-receipts', rc, 'approve'); assert posted.status_code == 200, posted.data
    assert posted.data['status'] == 'posted'
    again = go(fin, 'client-receipts', rc, 'approve'); assert again.status_code == 409 and again.data['code'] == 'ALREADY_POSTED'
    assert ReceivableEvent.objects.filter(receipt_id=rc['id'], kind='receipt').count() == 1
    dup = ac.post('/api/v1/client-receipts', {'agreementId': a['id'], 'bankRef': 'UTR SBIN 0001', 'receivedOn': TODAY(), 'amount': '500', 'mode': 'RTGS', 'bankAccount': 'SBI CC A/c 1234'}, format='json', **key())
    assert dup.status_code == 201 and dup.data['duplicateOf']['id'] == rc['id']
    attach(ac, dup.data, 'sales.clientreceipt')
    assert go(ac, 'client-receipts', dup.data, 'submit').data['code'] == 'DUPLICATE_BANK_REF'
    fixed = ac.patch(f"/api/v1/client-receipts/{dup.data['id']}", {'expectedVersion': ac.get(f"/api/v1/client-receipts/{dup.data['id']}").data['version'], 'duplicateNote': 'Bank says same UTR reused'}, format='json')
    assert fixed.status_code == 200 and go(ac, 'client-receipts', dup.data, 'submit').status_code == 200
    assert go(fin, 'client-receipts', dup.data, 'approve').data['code'] == 'DUPLICATE_BANK_REF'
    mis = client_for('pm.sky').get('/api/v1/sales-mis').data
    row = [x for x in mis['rows'] if x['agreementId'] == a['id']][0]
    assert Decimal(row['collected']) == out and row['outstanding'] == '0' and row['onAccountBalance'] == '1000' and 'posted receipt' in mis['basis']['collected']
    cur = fin.get(f"/api/v1/client-receipts/{rc['id']}").data
    rec = fin.post(f"/api/v1/client-receipts/{rc['id']}/reconcile", {'expectedVersion': cur['version'], 'on': TODAY(), 'statementRef': 'SBI stmt Dec p4'}, format='json'); assert rec.status_code == 200
    assert fin.post(f"/api/v1/client-receipts/{rc['id']}/reconcile", {'expectedVersion': rec.data['version'], 'on': TODAY(), 'statementRef': 'again'}, format='json').status_code == 409
    rv = ac.post(f"/api/v1/client-receipts/{rc['id']}/reversal", {'reason': 'Cheque / RTGS recalled by bank'}, format='json'); assert rv.status_code == 201, rv.data
    v = rv.data['reversals'][0]
    s1 = ac.post(f"/api/v1/client-receipts/{rc['id']}/reversals/{v['id']}/transitions", {'expectedVersion': v['version'], 'action': 'submit'}, format='json'); assert s1.status_code == 200, s1.data
    v = s1.data['reversals'][0]
    s2 = fin.post(f"/api/v1/client-receipts/{rc['id']}/reversals/{v['id']}/transitions", {'expectedVersion': v['version'], 'action': 'approve'}, format='json'); assert s2.status_code == 200, s2.data
    assert s2.data['status'] == 'reversed' and ReceivableEvent.objects.filter(receipt_id=rc['id']).count() == 2
    row = [x for x in client_for('pm.sky').get('/api/v1/sales-mis').data['rows'] if x['agreementId'] == a['id']][0]
    assert row['collected'] == '0' and Decimal(row['outstanding']) == out
    assert client_for('pm.met').get(f"/api/v1/client-receipts/{rc['id']}").status_code == 404
    csv = fin.get('/api/v1/sales-mis/export'); assert csv.status_code == 200 and b'Collected (receipt date)' in csv.content


def test_advance_recovery_and_ld_flow_into_contract_admin_on_certification(seeded, client_for):
    a = agreement_with_boq(client_for); approved_order(client_for, a)
    u = User.objects.get(username='finance.checker')
    from projects.models import ClientAgreement
    ag = ClientAgreement.objects.get(pk=a['id'])
    adv = ContractAdvance.objects.create(org=ag.org, entity=ag.entity, project=ag.project, created_by=u, updated_by=u, status='approved', document_no='ADV/T/1', kind='mobilisation',
                                         amount=Decimal('49000'), received_on=business_date(), client_ref='EE/ADV/1', recovery_start_pct=Decimal('10'), recovery_end_pct=Decimal('80'))
    b = approved_bill(client_for, a, [measured(client_for, a, 4)], extraDeductions=[{'code': 'liquidated_damages', 'amount': '5000', 'reason': 'LD for milestone 1 delay'}])
    rec = [d for d in b['deductions'] if d.get('advanceId') == str(adv.pk)]
    # Cumulative 196000 of 490000 = 40 % → (40−10)/(80−10) of 49000 = 21000.
    assert rec and Decimal(rec[0]['amount']) == Decimal('21000')
    dispatched(client_for, b); x = certified(client_for, b)
    assert AdvanceRecovery.objects.get(advance=adv).principal == Decimal('21000')
    assert LdEntry.objects.get(project_id=ag.project_id, bill_ref=x['documentNo']).amount == Decimal('5000')
    b2 = bill(client_for, a, [measured(client_for, a, 4)])
    rec2 = [d for d in b2['deductions'] if d.get('advanceId') == str(adv.pk)]
    # Cumulative 392000 = 80 % → full 49000 expected; 21000 already recovered.
    assert Decimal(rec2[0]['amount']) == Decimal('28000')


def test_milestone_order_weights_and_measurement_scope(seeded, client_for):
    w = approved_work(client_for); a = approved_agreement(client_for)
    c = client_for('billing.sky')
    bad = c.post('/api/v1/sales-orders', {'agreementId': a['id'], 'billingModel': 'milestone', 'lines': [{'code': 'M1', 'description': 'Foundation complete', 'weightPct': '40'}]}, format='json', **key())
    assert bad.status_code == 422 and bad.data['code'] == 'MILESTONE_WEIGHT'
    r = c.post('/api/v1/sales-orders', {'agreementId': a['id'], 'billingModel': 'milestone', 'lines': [{'code': 'M1', 'description': 'Foundation complete', 'weightPct': '40'},
                                                                                                    {'code': 'M2', 'description': 'Superstructure complete', 'weightPct': '60'}]}, format='json', **key())
    assert r.status_code == 201, r.data and r.data['total'] == '490000'
    o = r.data; assert [l['amount'] for l in c.get(f"/api/v1/sales-orders/{o['id']}").data['lines']] == ['196000', '294000']
    go(c, 'sales-orders', o, 'submit'); go(client_for('pm.sky'), 'sales-orders', o, 'approve')
    m = measured(client_for, a, 50, line='M1')
    b = bill(client_for, a, [m]); assert b['gross'] == '98000'
    assert client_for('pm.met').get(f"/api/v1/client-measurements/{m['id']}").status_code == 404
    assert client_for('accounts').post('/api/v1/sales-orders', {'agreementId': a['id']}, format='json', **key()).status_code == 404


def test_every_role_with_a_sales_grant_can_open_the_sales_module():
    """Measurement checkers, finance checkers etc. must reach their approval screens, not a locked module."""
    from iam import catalogue, modules
    from sales.integration import RESOURCES
    roles = {code for code, row in catalogue.ROLES.items() if set(row[4]) & RESOURCES} - {'SUPER_ADMIN', 'ORG_ADMIN'}
    assert roles, 'sales grants not installed in the role catalogue'
    missing = {r for r in roles if 'sales' not in modules.for_roles([r])}
    assert not missing, missing


def test_accounts_user_lists_receipt_agreements_without_measurement_access(seeded, client_for):
    """AP/AR maker records receipts; the agreement picker must not depend on the measurement grant."""
    a = agreement_with_boq(client_for); approved_order(client_for, a)
    ac = client_for('accounts'); p = ac.get('/api/v1/sales-orders').data['items'][0]['projectId']
    assert ac.get(f'/api/v1/client-measurements/choices?project={p}').status_code == 404
    r = ac.get(f'/api/v1/client-receipts/agreements?project={p}'); assert r.status_code == 200, r.data
    assert a['id'] in [x['id'] for x in r.data['agreements']] and r.data['canCreate'] is True


def test_assistant_search_sales_is_scoped_and_lists_outstanding_certificates(seeded, client_for):
    from assistant.tools import run
    a = agreement_with_boq(client_for); approved_order(client_for, a)
    b = approved_bill(client_for, a, [measured(client_for, a, 4)]); dispatched(client_for, b); x = certified(client_for, b)
    rows = run(User.objects.get(username='finance.checker'), 'search_sales', {'kind': 'certificates', 'outstandingOnly': True})
    hit = [r for r in rows if r['documentNo'] == x['documentNo']]
    assert hit and Decimal(hit[0]['outstandingINR']) == Decimal(x['outstanding']) and hit[0]['link'].startswith('/sales/certified/')
    assert run(User.objects.get(username='pm.met'), 'search_sales', {'kind': 'bills'}) == []
    assert run(User.objects.get(username='accounts'), 'search_sales', {'kind': 'measurements'}) == []


def test_einvoice_json_and_irn_on_approved_bill(seeded, client_for):
    from core.models import LegalEntity
    from sales.models import RaBill, SalesOrder
    a = agreement_with_boq(client_for); approved_order(client_for, a)
    b = approved_bill(client_for, a, [measured(client_for, a, 4)]); c = client_for('billing.sky')
    rb = RaBill.objects.get(pk=b['id'])
    LegalEntity.objects.filter(pk=rb.entity_id).update(gstin='08AABCA1234F1Z5', pincode='302001', city='Jaipur')
    SalesOrder.objects.filter(pk=rb.order_id).update(client_gstin='')
    assert c.get(f"/api/v1/ra-bills/{b['id']}/einvoice").status_code == 409            # client GSTIN missing → not ready
    SalesOrder.objects.filter(pk=rb.order_id).update(client_gstin='08AAAGP0001A1Z9')
    j = c.get(f"/api/v1/ra-bills/{b['id']}/einvoice").data
    assert j['ItemList'][0]['HsnCd'] == '9954' and j['ValDtls']['IgstVal'] == 0 and j['ValDtls']['CgstVal'] + j['ValDtls']['SgstVal'] == float(rb.gst_amount)
    assert c.post(f"/api/v1/ra-bills/{b['id']}/einvoice", {'irn': 'x', 'ackNo': '1', 'ackDate': TODAY()}, format='json').status_code in (400, 422)
    r = c.post(f"/api/v1/ra-bills/{b['id']}/einvoice", {'irn': 'a' * 64, 'ackNo': '112410000123456', 'ackDate': TODAY(), 'signedQr': 'eyJ.x.y'}, format='json')
    assert r.status_code == 200 and r.data['einvoice']['irn'] == 'a' * 64 and not r.data['einvoice']['canRecord']
