"""PR-08 acceptance: repeated gate dispatch posts one stock exit and one credit case."""
import io
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from core.models import OutboxEvent, Project
from iam.models import RoleAssignment, User
from procurement.models import PurchaseReturn, PurchaseReturnCredit, StockEvent, StockLot
from procurement.receipts import balance
from procurement.stock import available, reserved
from procurement.tests.test_raw_quality import pending, save, qt, certificate
from procurement.tests.test_issues import demand, reserve

pytestmark = pytest.mark.django_db


def inspected(client_for, key='supplier-return'):
    obj = pending(client_for, key)
    assert save(client_for('qa.sky'), obj).status_code == 200
    certificate(client_for, obj)
    assert qt(client_for('qa.sky'), obj, 'submit').status_code == 200
    approved = qt(client_for('qa.lead'), obj, 'approve')
    assert approved.status_code == 200, approved.data
    return StockLot.objects.get(pk=obj.lot_id)


def create_return(client_for, lot, qty='5', condition='rejected', key=None):
    vendor = lot.receipt_line.receipt.gate.po.vendor_id
    return client_for('store.sky').post('/api/v1/purchase-returns', {
        'vendorId': str(vendor), 'reason': 'Rejected material returned to supplier',
        'lines': [{'lotId': str(lot.pk), 'condition': condition, 'qty': qty}],
    }, format='json', HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()))


def act(c, obj, action, note='', version=None):
    d = c.get(f"/api/v1/purchase-returns/{obj['id']}").data
    return c.post(f"/api/v1/purchase-returns/{obj['id']}/transitions", {
        'action': action, 'expectedVersion': version or d['version'], 'note': note,
    }, format='json')


def approve_return(client_for, obj):
    assert act(client_for('store.sky'), obj, 'submit').status_code == 200
    r = act(client_for('proc.approver'), obj, 'approve')
    assert r.status_code == 200, r.data
    return r.data


def make_pass(client_for, obj, **extra):
    payload = {'expectedVersion': obj['version'], 'vehicle': 'MH04AB1234', 'driverName': 'Demo Driver',
               'dispatchRef': 'RETURN-DC-001', 'validFrom': (timezone.now() - timedelta(minutes=5)).isoformat(),
               'validUntil': (timezone.now() + timedelta(hours=24)).isoformat()}
    payload.update(extra)
    return client_for('store.sky').post(f"/api/v1/purchase-returns/{obj['id']}/passes", payload,
                                        format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))


def proof(client_for, p):
    c = client_for('gate.sky')
    image = io.BytesIO()
    Image.new('RGB', (10, 10)).save(image, format='PNG')
    upload = c.post('/api/v1/files/uploads', {
        'entityId': p['entityId'], 'ownerType': 'procurement.purchasereturnpass', 'ownerId': p['id'],
        'operationId': str(uuid.uuid4()), 'file': SimpleUploadedFile('dispatch.png', image.getvalue(), content_type='image/png'),
    }, format='multipart')
    assert upload.status_code == 201, upload.data
    f = upload.data
    assert c.post(f"/api/v1/files/{f['id']}/complete", {'expectedVersion': f['version'], 'checksum': f['checksum']}, format='json').status_code == 200


def dispatch(client_for, p, key=None, **extra):
    payload = {'expectedVersion': p['version'], 'vehicle': 'MH04 AB 1234', 'driverName': 'Demo Driver',
               'direction': 'outward', 'note': 'Vehicle, driver, batch and outward load verified'}
    payload.update(extra)
    return client_for('gate.sky').post(f"/api/v1/purchase-return-passes/{p['id']}/dispatch", payload,
                                       format='json', HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()))


def credit_action(c, obj, action, note=''):
    d = c.get(f"/api/v1/purchase-return-credits/{obj['id']}").data
    return c.post(f"/api/v1/purchase-return-credits/{obj['id']}/transitions", {
        'expectedVersion': d['version'], 'action': action, 'note': note,
    }, format='json')


def test_repeat_dispatch_posts_one_movement_and_one_credit_workflow(seeded, client_for):
    lot = inspected(client_for)
    created = create_return(client_for, lot)
    assert created.status_code == 201, created.data
    obj = approve_return(client_for, created.data)
    assert balance(lot, 'rejected') == 6  # reservation has not posted an exit
    p = make_pass(client_for, obj).data
    proof(client_for, p)
    key = str(uuid.uuid4())
    first, replay = dispatch(client_for, p, key), dispatch(client_for, p, key)
    assert first.status_code == replay.status_code == 200, first.data
    assert first.json() == replay.json()
    assert dispatch(client_for, first.data).status_code == 200  # already consumed, no second write
    assert StockEvent.objects.filter(source_key__startswith='purchase_return:').count() == 1
    assert PurchaseReturnCredit.objects.count() == 1
    assert OutboxEvent.objects.filter(topic='purchase_return_credit.opened').count() == 1
    assert balance(lot, 'rejected') == 1 and available(lot) == 21
    obj = client_for('store.sky').get(f"/api/v1/purchase-returns/{obj['id']}").data
    assert obj['status'] == 'dispatched' and obj['creditStatus'] == 'awaiting_credit'
    case = PurchaseReturnCredit.objects.get()
    c = client_for('accounts')
    note = {'expectedVersion': case.version, 'creditNoteNo': 'CN-001', 'creditDate': timezone.localdate().isoformat(),
            'creditedAmount': str(case.expected_amount)}
    updated = c.patch(f'/api/v1/purchase-return-credits/{case.pk}', note, format='json')
    assert updated.status_code == 200, updated.data
    assert credit_action(c, updated.data, 'submit').status_code == 200
    from workflow.models import WorkflowInstance
    assert WorkflowInstance.objects.filter(object_type='procurement.purchasereturncredit', object_id=case.pk).count() == 1
    reconciled = credit_action(client_for('finance.checker'), updated.data, 'approve')
    assert reconciled.status_code == 200 and reconciled.data['status'] == 'reconciled', reconciled.data
    assert balance(lot, 'rejected') == 1 and StockEvent.objects.filter(source_key__startswith='purchase_return:').count() == 1


def test_reservation_shares_issue_balance_edit_cancel_and_count_guard(seeded, client_for):
    lot = inspected(client_for, 'reserve-return')
    key = str(uuid.uuid4())
    first = create_return(client_for, lot, '15', 'accepted', key)
    assert first.status_code == 201, first.data
    assert create_return(client_for, lot, '15', 'accepted', key).json() == first.json()
    assert create_return(client_for, lot, '16', 'accepted', key).data['code'] == 'IDEMPOTENCY_CONFLICT'
    assert available(lot) == 6 and reserved(lot) == 15
    m, line = demand(client_for)
    line.item, line.uom = lot.item, lot.uom
    line.save(update_fields=['item','uom'])
    assert reserve(client_for, lot, line, '7').data['code'] == 'INSUFFICIENT_STOCK'
    assert create_return(client_for, lot, '7', 'accepted').data['code'] == 'INSUFFICIENT_STOCK'
    d = first.data
    patch = client_for('store.sky').patch(f"/api/v1/purchase-returns/{d['id']}", {
        'expectedVersion': d['version'], 'reason': 'Revised surplus quantity', 'lines': [{'lineId': d['lines'][0]['id'], 'qty': '12'}],
    }, format='json')
    assert patch.status_code == 200 and available(lot) == 9, patch.data
    assert act(client_for('store.sky'), patch.data, 'cancel', 'Delivery retained on site').status_code == 200
    assert available(lot) == 21 and balance(lot, 'accepted') == 21
    assert create_return(client_for, lot, '0').status_code == 422
    assert client_for('store.sky').post('/api/v1/purchase-returns', {
        'vendorId': str(lot.receipt_line.receipt.gate.po.vendor_id), 'reason': 'Held stock',
        'lines': [{'lotId': str(lot.pk), 'condition': 'hold', 'qty': '1'}]}, format='json').status_code == 422


def test_return_scope_stale_sod_threshold_and_rejection_release(seeded, client_for):
    lot = inspected(client_for, 'return-security')
    obj = create_return(client_for, lot).data
    assert client_for('eng.met').get(f"/api/v1/purchase-returns/{obj['id']}").status_code == 404
    assert client_for('vendor.western').get(f"/api/v1/purchase-returns/{obj['id']}").status_code == 404
    assert act(client_for('store.sky'), obj, 'submit', version=999).data['code'] == 'STALE_VERSION'
    assert make_pass(client_for, obj).data['code'] == 'NOT_APPROVED'
    assert act(client_for('store.sky'), obj, 'submit').status_code == 200
    assignment = RoleAssignment.objects.get(user__username='proc.approver', role_id='PROCUREMENT_APPROVER')
    assignment.amount_ceiling = Decimal('0')
    assignment.save()
    assert act(client_for('proc.approver'), obj, 'approve').status_code == 403
    assignment.amount_ceiling = None
    assignment.save()
    clone = RoleAssignment.objects.get(pk=assignment.pk)
    clone.pk = None
    clone.user = User.objects.get(username='store.sky')
    clone.save()
    assert act(client_for('store.sky'), obj, 'approve').data['code'] == 'SELF_APPROVAL'
    assert act(client_for('proc.approver'), obj, 'reject', 'Retain for testing').status_code == 200
    assert create_return(client_for, lot, '6').status_code == 201  # rejected draft releases its reservation


def test_gate_identity_proof_expiry_cancellation_and_stale_guard(seeded, client_for):
    from freezegun import freeze_time
    lot = inspected(client_for, 'gate-return')
    obj = approve_return(client_for, create_return(client_for, lot).data)
    p = make_pass(client_for, obj).data
    assert dispatch(client_for, p, vehicle='WRONG').data['code'] == 'PASS_IDENTITY_MISMATCH'
    assert dispatch(client_for, p).data['code'] == 'DISPATCH_PROOF_REQUIRED'
    proof(client_for, p)
    with freeze_time(timezone.now() + timedelta(days=2)):
        assert dispatch(client_for, p).data['code'] == 'PASS_EXPIRED'
    assert dispatch(client_for, p, expectedVersion=999).data['code'] == 'STALE_VERSION'
    cancel = client_for('store.sky').post(f"/api/v1/purchase-return-passes/{p['id']}/cancel", {
        'expectedVersion': p['version'], 'note': 'Vehicle changed'}, format='json')
    assert cancel.status_code == 200
    assert dispatch(client_for, cancel.data).data['code'] == 'PASS_NOT_ACTIVE'
    assert StockEvent.objects.filter(source_key__startswith='purchase_return:').count() == 0
    assert PurchaseReturnCredit.objects.count() == 0


def test_credit_variance_and_finance_separation(seeded, client_for):
    lot = inspected(client_for, 'credit-return')
    p = make_pass(client_for, approve_return(client_for, create_return(client_for, lot).data)).data
    proof(client_for, p)
    assert dispatch(client_for, p).status_code == 200
    case = PurchaseReturnCredit.objects.get()
    accounts = client_for('accounts')
    assert client_for('gate.sky').get(f'/api/v1/purchase-return-credits/{case.pk}').status_code == 404
    data = {'expectedVersion': case.version, 'creditNoteNo': 'CN-VAR', 'creditDate': timezone.localdate().isoformat(), 'creditedAmount': '1'}
    assert accounts.patch(f'/api/v1/purchase-return-credits/{case.pk}', data, format='json').data['code'] == 'CREDIT_VARIANCE'
    data['varianceReason'] = 'Vendor credit held freight for independent verification'
    updated = accounts.patch(f'/api/v1/purchase-return-credits/{case.pk}', data, format='json')
    assert updated.status_code == 200
    assert credit_action(accounts, updated.data, 'submit').status_code == 200
    assert credit_action(client_for('finance.checker'), updated.data, 'approve').data['code'] == 'CREDIT_VARIANCE'
    assert credit_action(client_for('finance.checker'), updated.data, 'approve', 'Freight variance agreed and documented').data['status'] == 'reconciled'


def test_supplier_return_rejects_non_grn_and_duplicate_credit_note(seeded, client_for):
    from procurement.tests.test_stock import opening
    opening_lot = opening(client_for)
    from vendors.models import Vendor
    r = client_for('store.sky').post('/api/v1/purchase-returns', {
        'vendorId': str(Vendor.objects.first().pk), 'reason': 'Opening stock has no supplier GRN',
        'lines': [{'lotId': str(opening_lot.pk), 'condition': 'accepted', 'qty': '1'}]}, format='json')
    assert r.data['code'] == 'GRN_REQUIRED'
    lot = inspected(client_for, 'duplicate-credit')
    cases = []
    for i in range(2):
        obj = approve_return(client_for, create_return(client_for, lot, '2').data)
        p = make_pass(client_for, obj).data
        proof(client_for, p)
        assert dispatch(client_for, p).status_code == 200
        cases.append(PurchaseReturnCredit.objects.get(purchase_return_id=obj['id']))
    c = client_for('accounts')
    payload = {'expectedVersion': cases[0].version, 'creditNoteNo': 'CN-DUP-01',
               'creditDate': timezone.localdate().isoformat(), 'creditedAmount': str(cases[0].expected_amount)}
    first = c.patch(f'/api/v1/purchase-return-credits/{cases[0].pk}', payload, format='json')
    assert first.status_code == 200
    payload.update(expectedVersion=cases[1].version, creditNoteNo='cn / dup / 01', creditedAmount=str(cases[1].expected_amount))
    assert c.patch(f'/api/v1/purchase-return-credits/{cases[1].pk}', payload, format='json').data['code'] == 'DUPLICATE_CREDIT_NOTE'
    assert balance(lot, 'rejected') == 2


def test_return_list_cursor_and_rejected_reservation_blocks_count(seeded, client_for):
    lot = inspected(client_for, 'return-cursor')
    a, b = create_return(client_for, lot, '2'), create_return(client_for, lot, '2')
    assert a.status_code == b.status_code == 201
    c = client_for('store.sky')
    first = c.get('/api/v1/purchase-returns?limit=1').data
    second = c.get('/api/v1/purchase-returns', {'limit': 1, 'cursor': first['nextCursor']}).data
    assert len(first['items']) == len(second['items']) == 1 and first['items'][0]['id'] != second['items'][0]['id']
    assert c.get('/api/v1/purchase-returns?cursor=bad').data['code'] == 'INVALID_CURSOR'
    count = c.post('/api/v1/stock-adjustments', {'binId': str(lot.bin_id), 'itemId': str(lot.item_id),
        'lotId': str(lot.pk), 'kind': 'count', 'countedQty': '21', 'unitCost': '1', 'reason': 'Count while return is held'}, format='json')
    assert count.data['code'] == 'RESERVATIONS_EXIST'
    assert client_for('eng.met').get('/api/v1/purchase-returns').data['items'] == []


@pytest.mark.django_db(transaction=True)
def test_concurrent_supplier_return_reservations_and_dispatch(seeded, client_for):
    from concurrent.futures import ThreadPoolExecutor
    from django.db import close_old_connections
    from rest_framework.test import APIClient
    lot = inspected(client_for, 'concurrent-return')
    maker, guard = User.objects.get(username='store.sky'), User.objects.get(username='gate.sky')
    payload = {'vendorId': str(lot.receipt_line.receipt.gate.po.vendor_id), 'reason': 'Parallel return reservation',
               'lines': [{'lotId': str(lot.pk), 'condition': 'rejected', 'qty': '4'}]}
    def command(user, url, data):
        close_old_connections()
        try:
            c = APIClient()
            c.force_authenticate(user)
            r = c.post(url, data, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
            return r.status_code, r.data
        finally:
            close_old_connections()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: command(maker, '/api/v1/purchase-returns', payload), range(2)))
    assert sorted(r[0] for r in results) == [201, 409], results
    obj = next(r[1] for r in results if r[0] == 201)
    p = make_pass(client_for, approve_return(client_for, obj)).data
    proof(client_for, p)
    data = {'expectedVersion': p['version'], 'vehicle': p['vehicle'], 'driverName': p['driverName'],
            'direction': 'outward', 'note': 'Physical identity and load verified'}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: command(guard, f"/api/v1/purchase-return-passes/{p['id']}/dispatch", data), range(2)))
    assert sorted(r[0] for r in results) == [200, 409], results
    assert PurchaseReturnCredit.objects.count() == 1
    assert StockEvent.objects.filter(source_key__startswith='purchase_return:').count() == 1
    assert balance(lot, 'rejected') == 2


def test_expected_credit_keeps_the_posted_receipt_uom_basis(seeded, client_for):
    from masters.models import Uom, UomConversion
    from procurement.models import PurchaseOrder, QualityInspection
    from procurement.tests.test_receipts import released, receipt, rt
    po = released(client_for, 'return-frozen-uom')
    pol = PurchaseOrder.objects.get(pk=po['id']).lines.first()
    quoted_uom = Uom.objects.get(code='NOS')
    conversion = UomConversion.objects.create(item=pol.item, from_uom=quoted_uom, to_uom=pol.item.base_uom, factor=Decimal('2'))
    pol.uom = quoted_uom
    pol.save(update_fields=['uom'])
    grn = receipt(client_for, po, 'DC-RETURN-UOM', '30').data
    assert rt(client_for('store.sky'), grn, 'submit').status_code == 200
    assert rt(client_for('checker.sky'), grn, 'approve').status_code == 200
    inspection = QualityInspection.objects.get()
    assert inspection.sampled_qty == 60
    assert save(client_for('qa.sky'), inspection, acceptedQty='50', rejectedQty='6', heldQty='4').status_code == 200
    certificate(client_for, inspection)
    qt(client_for('qa.sky'), inspection, 'submit')
    assert qt(client_for('qa.lead'), inspection, 'approve').status_code == 200
    conversion.factor = Decimal('4')
    conversion.save()  # later master maintenance must not change the historical receipt's commercial basis
    r = create_return(client_for, inspection.lot, '2')
    assert r.status_code == 201, r.data
    expected = ((pol.amount + pol.tax + pol.freight) / pol.released_qty).quantize(Decimal('.01'))
    assert Decimal(r.data['expectedCredit']) == expected


def test_rejected_credit_correction_retains_one_case_and_independent_history(seeded, client_for):
    from workflow.models import WorkflowInstance
    lot = inspected(client_for, 'credit-correction')
    obj = approve_return(client_for, create_return(client_for, lot).data)
    p = make_pass(client_for, obj).data
    proof(client_for, p)
    dispatch(client_for, p)
    case = PurchaseReturnCredit.objects.get()
    c = client_for('accounts')
    data = {'expectedVersion': case.version, 'creditNoteNo': 'CN-ORIGINAL',
            'creditDate': timezone.localdate().isoformat(), 'creditedAmount': str(case.expected_amount)}
    saved = c.patch(f'/api/v1/purchase-return-credits/{case.pk}', data, format='json').data
    credit_action(c, saved, 'submit')
    clone = RoleAssignment.objects.get(user__username='finance.checker', role_id='FINANCE_CHECKER')
    clone.pk = None
    clone.user = User.objects.get(username='accounts')
    clone.save()
    assert credit_action(c, saved, 'approve').data['code'] == 'SELF_APPROVAL'
    rejected = credit_action(client_for('finance.checker'), saved, 'reject', 'Incorrect vendor note reference').data
    data.update(expectedVersion=rejected['version'], creditNoteNo='CN-CORRECTED')
    assert c.patch(f'/api/v1/purchase-return-credits/{case.pk}', data, format='json').data['code'] == 'CORRECTION_REASON_REQUIRED'
    data['correctionReason'] = 'Vendor reissued the credit with corrected reference'
    corrected = c.patch(f'/api/v1/purchase-return-credits/{case.pk}', data, format='json')
    assert corrected.status_code == 200 and corrected.data['status'] == 'returned', corrected.data
    credit_action(c, corrected.data, 'submit')
    assert credit_action(client_for('finance.checker'), corrected.data, 'approve').data['status'] == 'reconciled'
    assert PurchaseReturnCredit.objects.count() == 1
    assert WorkflowInstance.objects.filter(object_type='procurement.purchasereturncredit', object_id=case.pk).count() == 2
    assert StockEvent.objects.filter(source_key__startswith='purchase_return:').count() == 1
