"""AS-01–06 acceptance: duplicate tag rejected per entity, calibration before commissioning, one active custody per asset,
idempotent return with damage routed to maintenance, critical maintenance blocks issue until verified, an asset in custody
cannot be disposed, one disposal per asset, depreciation posts once per asset + period with reversal."""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

from assets.models import Asset, MaintenanceJob, DepreciationLine
from core.models import Project
from core.services import business_date
from iam.models import User

pytestmark = pytest.mark.django_db
TODAY = business_date()


def key(): return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}
def sky(): return Project.objects.get(code='SKY')


def go(c, path, d, action, note='', expect=200):
    cur = c.get(f'/api/v1/{path}/{d["id"]}').data
    r = c.post(f'/api/v1/{path}/{d["id"]}/transitions', {'expectedVersion': cur['version'], 'action': action, 'note': note}, format='json')
    assert r.status_code == expect, r.data
    return r.data


def asset(client_for, tag='TS-01', category='survey_instrument', cost='450000', commission=True, expect=201, **extra):
    p = sky(); c = client_for('asset.sky')
    body = {'entityId': str(p.entity_id), 'projectId': str(p.pk), 'siteId': str(p.sites.get(code='S1').pk), 'tag': tag, 'name': 'Leica TS07 total station',
            'category': category, 'make': 'Leica', 'serialNo': 'SN' + tag, 'acquisitionDate': str(TODAY - timedelta(days=120)), 'cost': cost,
            'invoiceNo': 'INV-778', 'custodianId': str(User.objects.get(username='asset.sky').pk), **extra}
    r = c.post('/api/v1/assets', body, format='json', **key())
    assert r.status_code == expect, r.data
    if expect != 201: return r.data
    go(c, 'assets', r.data, 'submit')
    a = go(client_for('finance.checker'), 'assets', r.data, 'approve')
    assert a['status'] == 'approved' and a['availability'] == 'not_commissioned'
    if not commission: return a
    if a['calibrationRequired']:
        a = c.post(f"/api/v1/assets/{a['id']}/details", {'expectedVersion': a['version'], 'calibrationValidTo': str(TODAY + timedelta(days=200)),
                                                          'calibrationCertNo': 'NABL/CAL/2291'}, format='json').data
    r = c.post(f"/api/v1/assets/{a['id']}/commission", {'expectedVersion': a['version'], 'putToUseOn': str(TODAY - timedelta(days=100))}, format='json')
    assert r.status_code == 200, r.data
    assert r.data['status'] == 'active' and r.data['availability'] == 'available'
    return r.data


def issue(client_for, a, approve=True, handover=True, **extra):
    c = client_for('asset.sky')
    body = {'assetId': a['id'], 'recipientType': 'employee', 'recipientId': str(User.objects.get(username='eng.sky').pk), 'issueDate': str(TODAY - timedelta(days=10)),
            'dueReturn': str(TODAY - timedelta(days=2)), 'conditionOut': 'good', 'purpose': 'Pier P3 layout', 'accessories': 'Tripod, prism, charger', **extra}
    r = c.post('/api/v1/asset-issues', body, format='json', **key())
    assert r.status_code == 201, r.data
    if not approve: return r.data
    go(c, 'asset-issues', r.data, 'submit')
    i = go(client_for('pm.sky'), 'asset-issues', r.data, 'approve')
    if not handover: return i
    r = c.post(f"/api/v1/asset-issues/{i['id']}/handover", {'expectedVersion': i['version'], 'acknowledgedBy': 'Amit Patil'}, format='json')
    assert r.status_code == 200 and r.data['status'] == 'issued', r.data
    return r.data


def test_tag_unique_finance_verification_and_calibration_before_commissioning(client_for):
    a = asset(client_for, commission=False)
    assert a['lifeMonths'] == 120 and a['calibrationRequired'] and a['residualValue'] == '22500.00' and 'Sch. II' in a['policyBasis']
    dup = asset(client_for, tag='ts-01', expect=409)
    assert dup['code'] == 'DUPLICATE_TAG'
    c = client_for('asset.sky')
    # Custodian cannot verify their own registration; finance already did. Commissioning needs a calibration certificate.
    r = c.post(f"/api/v1/assets/{a['id']}/commission", {'expectedVersion': a['version'], 'putToUseOn': str(TODAY - timedelta(days=5))}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'CALIBRATION_REQUIRED'
    a = c.post(f"/api/v1/assets/{a['id']}/details", {'expectedVersion': a['version'], 'calibrationValidTo': str(TODAY + timedelta(days=90)),
                                                      'calibrationCertNo': 'NABL/1'}, format='json').data
    r = c.post(f"/api/v1/assets/{a['id']}/commission", {'expectedVersion': a['version'], 'putToUseOn': str(TODAY - timedelta(days=5))}, format='json')
    assert r.status_code == 200 and r.data['availability'] == 'available'
    # Cost is frozen after verification; archive only after disposal.
    assert c.patch(f"/api/v1/assets/{a['id']}", {'expectedVersion': r.data['version'], 'cost': '1'}, format='json').status_code == 409
    assert c.post(f"/api/v1/assets/{a['id']}/archive", {'expectedVersion': r.data['version'], 'reason': 'x'}, format='json').status_code == 409
    # Finance cannot commission; labour supervisor cannot see the register.
    assert client_for('finance.checker').post(f"/api/v1/assets/{a['id']}/commission", {'expectedVersion': r.data['version']}, format='json').status_code == 403
    assert client_for('labour.sky').get(f"/api/v1/assets/{a['id']}").status_code == 404


def test_one_active_custody_idempotent_return_and_damage_routes_to_maintenance(client_for):
    a = asset(client_for)
    c = client_for('asset.sky')
    first = issue(client_for, a, approve=False)
    second = issue(client_for, a, approve=False)
    go(c, 'asset-issues', first, 'submit')
    assert go(c, 'asset-issues', second, 'submit', expect=409)['code'] == 'CUSTODY_OPEN'
    assert c.get(f"/api/v1/assets/{a['id']}").data['availability'] == 'reserved'
    # Maker cannot approve own custody change; PM approves, recipient signs at handover.
    i = go(client_for('pm.sky'), 'asset-issues', first, 'approve')
    r = c.post(f"/api/v1/asset-issues/{i['id']}/handover", {'expectedVersion': i['version'], 'acknowledgedBy': ''}, format='json')
    assert r.status_code == 422
    i = c.post(f"/api/v1/asset-issues/{i['id']}/handover", {'expectedVersion': i['version'], 'acknowledgedBy': 'Amit Patil'}, format='json').data
    assert i['status'] == 'issued' and i['exceptions'] == ['overdue']
    a = c.get(f"/api/v1/assets/{a['id']}").data
    assert a['availability'] == 'issued' and a['holder']['name'] == 'Amit Patil' and 'return_overdue' in a['flags']
    # An asset in active custody cannot be disposed.
    r = c.post('/api/v1/asset-disposals', {'assetId': a['id'], 'disposalType': 'scrap', 'value': '1000', 'reason': 'Old', 'effectiveDate': str(TODAY)}, format='json', **key())
    assert r.status_code == 409 and r.data['code'] == 'CUSTODY_OPEN'
    # Damaged return needs a note, opens a blocking maintenance job; repeat acknowledgement changes nothing.
    url = f"/api/v1/asset-issues/{i['id']}/return"
    assert c.post(url, {'expectedVersion': i['version'], 'conditionIn': 'damaged'}, format='json').status_code == 422
    r = c.post(url, {'expectedVersion': i['version'], 'conditionIn': 'damaged', 'damageNote': 'Eyepiece cracked', 'returnedOn': str(TODAY)}, format='json')
    assert r.status_code == 200 and r.data['status'] == 'closed' and r.data['returnOutcome'] == 'maintenance'
    assert set(r.data['exceptions']) == {'late_return', 'damaged'} and r.data['maintenanceJob']
    again = c.post(url, {'expectedVersion': i['version'], 'conditionIn': 'good', 'returnedOn': str(TODAY)}, format='json')
    assert again.status_code == 200 and again.data['version'] == r.data['version'] and again.data['conditionIn'] == 'damaged'
    assert MaintenanceJob.objects.filter(asset_id=a['id']).count() == 1
    assert c.get(f"/api/v1/assets/{a['id']}").data['availability'] == 'maintenance'
    # Blocking maintenance stops a new issue until the maintenance checker verifies completion.
    r = c.post('/api/v1/asset-issues', {'assetId': a['id'], 'recipientType': 'site', 'siteId': str(sky().sites.get(code='S1').pk),
                                        'issueDate': str(TODAY), 'conditionOut': 'good'}, format='json', **key())
    assert r.status_code == 409 and r.data['code'] == 'MAINTENANCE_OPEN'
    job = c.get(f"/api/v1/asset-maintenance/{MaintenanceJob.objects.get(asset_id=a['id']).pk}").data
    assert go(c, 'asset-maintenance', job, 'submit', expect=422)['fieldErrors']['completedOn']
    job = c.patch(f"/api/v1/asset-maintenance/{job['id']}", {'expectedVersion': job['version'], 'completedOn': str(TODAY), 'startedOn': str(TODAY),
                                                              'findings': 'Eyepiece replaced, collimation checked', 'partsCost': '8500', 'labourCost': '1500'}, format='json').data
    assert job['totalCost'] == '10000.00'
    go(c, 'asset-maintenance', job, 'submit')
    assert c.get(f"/api/v1/assets/{a['id']}").data['availability'] == 'maintenance'  # still held until verified
    assert client_for('pm.sky').get(f"/api/v1/asset-maintenance/{job['id']}").data['permittedTransitions'] == []
    job = go(client_for('maint.checker'), 'asset-maintenance', job, 'approve')
    assert job['status'] == 'closed'
    assert c.get(f"/api/v1/assets/{a['id']}").data['availability'] == 'available'


def test_calibration_expiry_blocks_issue_and_calibration_job_renews(client_for):
    a = asset(client_for, tag='AL-07')
    Asset.objects.filter(pk=a['id']).update(calibration_valid_to=TODAY - timedelta(days=1))
    c = client_for('asset.sky')
    r = c.post('/api/v1/asset-issues', {'assetId': a['id'], 'recipientType': 'employee', 'recipientId': str(User.objects.get(username='eng.sky').pk),
                                        'issueDate': str(TODAY), 'conditionOut': 'good'}, format='json', **key())
    assert r.status_code == 409 and r.data['code'] == 'CALIBRATION_EXPIRED'
    assert 'calibration_expired' in c.get(f"/api/v1/assets/{a['id']}").data['flags']
    j = c.post('/api/v1/asset-maintenance', {'assetId': a['id'], 'kind': 'calibration', 'task': 'Annual NABL calibration', 'blocksIssue': False,
                                             'completedOn': str(TODAY), 'findings': 'Within tolerance'}, format='json', **key()).data
    assert go(c, 'asset-maintenance', j, 'submit', expect=409)['code'] == 'CALIBRATION_CERT_REQUIRED'
    j = c.patch(f"/api/v1/asset-maintenance/{j['id']}", {'expectedVersion': c.get(f"/api/v1/asset-maintenance/{j['id']}").data['version'],
                                                          'calibrationCertNo': 'NABL/CAL/9', 'calibrationValidTo': str(TODAY + timedelta(days=365))}, format='json').data
    go(c, 'asset-maintenance', j, 'submit')
    go(client_for('maint.checker'), 'asset-maintenance', j, 'approve')
    a = c.get(f"/api/v1/assets/{a['id']}").data
    assert a['calibrationCertNo'] == 'NABL/CAL/9' and 'calibration_expired' not in a['flags']


def test_depreciation_posts_once_per_asset_and_period_with_reversal(client_for):
    a = asset(client_for, tag='LAP-1', category='computer_it', cost='73000', method='slm')
    assert a['lifeMonths'] == 36 and a['residualValue'] == '3650.00'
    acc = client_for('accounts')
    ent = str(sky().entity_id)
    start, end = TODAY - timedelta(days=100), TODAY - timedelta(days=1)
    body = {'entityId': ent, 'periodStart': str(start), 'periodEnd': str(end)}
    # Custodian cannot run depreciation.
    assert client_for('asset.sky').post('/api/v1/asset-depreciation', body, format='json', **key()).status_code == 404
    r1 = acc.post('/api/v1/asset-depreciation', body, format='json', **key()).data
    r2 = acc.post('/api/v1/asset-depreciation', body, format='json', **key()).data
    line = next(l for l in acc.get(f"/api/v1/asset-depreciation/{r1['id']}").data['lines'] if l['tag'] == 'LAP-1')
    days = (end - (TODAY - timedelta(days=100))).days + 1
    expected = (Decimal('69350') * 12 / 36 * days / 365).quantize(Decimal('0.01'))
    assert line['days'] == days and Decimal(line['charge']) == expected and not line['posted']
    go(acc, 'asset-depreciation', r1, 'submit'); go(acc, 'asset-depreciation', r2, 'submit')
    fin = client_for('finance.checker')
    p1 = go(fin, 'asset-depreciation', r1, 'approve')
    assert p1['status'] == 'posted'
    a = acc.get(f"/api/v1/assets/{a['id']}").data
    assert Decimal(a['accumulated']) == expected and str(a['depPostedTo']) == str(end)
    assert go(fin, 'asset-depreciation', r2, 'approve', expect=409)['code'] == 'DUPLICATE_POSTING'
    assert DepreciationLine.objects.filter(asset_id=a['id'], posted=True).count() == 1
    # Disposal effective before the posted period is blocked until the run is reversed.
    c = client_for('asset.sky')
    r = c.post('/api/v1/asset-disposals', {'assetId': a['id'], 'disposalType': 'scrap', 'value': '500', 'reason': 'Board failure', 'effectiveDate': str(end - timedelta(days=5))},
               format='json', **key())
    assert r.status_code == 409 and r.data['code'] == 'DEPRECIATION_AFTER_DISPOSAL'
    # Reversal (finance only, reason required) restores the basis.
    assert acc.post(f"/api/v1/asset-depreciation/{r1['id']}/reverse", {'expectedVersion': p1['version'], 'reason': 'Wrong period'}, format='json').status_code == 403
    assert fin.post(f"/api/v1/asset-depreciation/{r1['id']}/reverse", {'expectedVersion': p1['version']}, format='json').status_code == 422
    rv = fin.post(f"/api/v1/asset-depreciation/{r1['id']}/reverse", {'expectedVersion': p1['version'], 'reason': 'Wrong period'}, format='json')
    assert rv.status_code == 200 and rv.data['status'] == 'reversed'
    a = acc.get(f"/api/v1/assets/{a['id']}").data
    assert Decimal(a['accumulated']) == 0 and a['depPostedTo'] is None


def test_disposal_freezes_book_value_once_and_retires_asset(client_for):
    a = asset(client_for, tag='DG-2', category='power_equipment', cost='600000')
    Asset.objects.filter(pk=a['id']).update(accumulated=Decimal('100000'))
    c = client_for('asset.sky')
    body = {'assetId': a['id'], 'disposalType': 'sale', 'value': '420000', 'buyerName': 'Shree Traders', 'buyerGstin': '27ABCDE1234F1Z5', 'gstRate': '18',
            'reference': 'Disposal committee minutes 12/2026', 'reason': 'Surplus after deck casting', 'effectiveDate': str(TODAY)}
    assert c.post('/api/v1/asset-disposals', {**body, 'buyerName': ''}, format='json', **key()).status_code == 422
    x = c.post('/api/v1/asset-disposals', body, format='json', **key()).data
    assert x['bookValueAt'] == '500000.00' and x['gainLoss'] == '-80000.00' and x['gstAmount'] == '75600.00'
    r = c.post('/api/v1/asset-disposals', {**body, 'disposalType': 'scrap'}, format='json', **key())
    assert r.status_code == 409 and r.data['code'] == 'DUPLICATE_DISPOSAL'
    go(c, 'asset-disposals', x, 'submit')
    assert client_for('asset.sky').get(f"/api/v1/asset-disposals/{x['id']}").data['permittedTransitions'] == []  # custodian cannot authorise
    x = go(client_for('finance.checker'), 'asset-disposals', x, 'approve')
    assert x['status'] == 'approved'
    a = c.get(f"/api/v1/assets/{a['id']}").data
    assert a['status'] == 'disposed' and a['availability'] == 'disposed' and a['canArchive']
    r = c.post('/api/v1/asset-issues', {'assetId': a['id'], 'recipientType': 'site', 'siteId': str(sky().sites.get(code='S1').pk),
                                        'issueDate': str(TODAY), 'conditionOut': 'good'}, format='json', **key())
    assert r.status_code == 409 and r.data['code'] == 'ASSET_NOT_ACTIVE'
    r = c.post(f"/api/v1/assets/{a['id']}/archive", {'expectedVersion': a['version'], 'reason': 'Sold'}, format='json')
    assert r.status_code == 200 and r.data['status'] == 'archived'
    # Register export carries book values; summary on list.
    lst = client_for('finance.checker').get('/api/v1/assets?all=1').data
    assert any(i['tag'] == 'DG-2' for i in lst['items'])
    assert client_for('finance.checker').get('/api/v1/assets/export').status_code == 200


def test_assistant_search_assets_is_scoped_and_lists_due_items(client_for):
    from assistant.tools import run
    a = asset(client_for, tag='TS-9')
    Asset.objects.filter(pk=a['id']).update(calibration_valid_to=TODAY + timedelta(days=10))
    rows = run(User.objects.get(username='pm.sky'), 'search_assets', {'kind': 'register', 'dueOnly': True})
    hit = [r for r in rows if r['tag'] == 'TS-9']
    assert hit and 'calibration_due' in hit[0]['flags'] and hit[0]['availability'] == 'available' and hit[0]['link'].startswith('/assets/register/')
    assert run(User.objects.get(username='pm.sky'), 'search_assets', {'kind': 'register', 'text': 'TS-9'})[0]['tag'] == 'TS-9'
    assert run(User.objects.get(username='labour.sky'), 'search_assets', {'kind': 'register'}) == []
    assert run(User.objects.get(username='asset.sky'), 'search_assets', {'kind': 'disposals'}) == []
