"""Govt contract administration acceptance: terms → EOT/LD exposure, IE/AE observation closure, advance recovery, index PV."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from core.models import Project
from core.services import business_date
from iam.models import User
from projects.models import ClientAgreement, Tender

pytestmark = pytest.mark.django_db
B = '/api/v1/project-contracts'


def agreement(sky):
    u = User.objects.get(username='planner.sky')
    t = Tender.objects.create(org=sky.org, entity=sky.entity, project=sky, created_by=u, updated_by=u, status='won', nit_no='NIT-1', nit_key='NIT1',
                              authority='NHAI', authority_key='NHAI', title='Bridge', publication_date=date(2025, 1, 1),
                              submission_deadline=timezone.now(), estimated_value=10_000_000, bid_value=10_000_000, completion_days=365, result_date=date(2025, 2, 1))
    return ClientAgreement.objects.create(org=sky.org, entity=sky.entity, project=sky, tender=t, created_by=u, updated_by=u, status='approved', loa_no='LOA-1',
                                          loa_date=date(2025, 2, 5), agreement_no='AG-1', agreement_key='AG1', agreement_date=date(2025, 2, 10),
                                          contract_value=Decimal('10000000'), commencement_date=date(2025, 3, 1), completion_date=date(2026, 2, 28))


def go(c, kind, d, action, **extra):
    cur = c.get(f"/api/v1/contract-docs/{kind}/{d['id']}").data
    return c.post(f"/api/v1/contract-docs/{kind}/{d['id']}/transitions", {'expectedVersion': cur['version'], 'action': action, **extra}, format='json')


def approved_terms(client_for, sky, **extra):
    c, pm = client_for('contracts.sky'), client_for('pm.sky')
    t = c.post(f'{B}/{sky.pk}/terms', {'ldBasis': 'week', 'ldRatePct': '0.05', 'ldCapPct': '10', 'recoveryStartPct': '10', 'recoveryEndPct': '80',
               'pvFixedPct': '15', 'pvBaseDate': '2025-01-01', 'pvComponents': [{'code': 'L', 'name': 'Labour', 'series': 'CPI-IW', 'weight': 25, 'baseIndex': 100},
                                                                           {'code': 'S', 'name': 'Steel', 'series': 'WPI-STEEL', 'weight': 60, 'baseIndex': 150}], **extra}, format='json')
    assert t.status_code == 201, t.data
    assert go(c, 'terms', t.data, 'submit').data['status'] == 'in_review'
    return go(pm, 'terms', t.data, 'approve', note='Per agreement').data


def test_terms_eot_and_ld_exposure(seeded, client_for):
    sky = Project.objects.get(code='SKY')
    assert client_for('contracts.sky').post(f'{B}/{sky.pk}/terms', {}, format='json').data['code'] == 'NO_AGREEMENT'
    agreement(sky)
    bad = client_for('contracts.sky').post(f'{B}/{sky.pk}/terms', {'pvComponents': [{'code': 'L', 'series': 'X', 'weight': 50, 'baseIndex': 100}], 'pvBaseDate': '2025-01-01'}, format='json')
    assert bad.data['code'] == 'PV_WEIGHTS'
    assert approved_terms(client_for, sky)['status'] == 'approved'
    c, pm = client_for('contracts.sky'), client_for('pm.sky')
    e = c.post(f'{B}/{sky.pk}/eot', {'cause': 'row_land', 'hindranceFrom': '2025-06-01', 'hindranceTo': '2025-07-10', 'claimedDays': 40, 'justification': 'Land not handed over at P4'}, format='json')
    assert e.status_code == 201, e.data
    assert c.post(f'{B}/{sky.pk}/eot', {'cause': 'row_land', 'hindranceFrom': '2025-06-01', 'hindranceTo': '2025-06-10', 'claimedDays': 30, 'justification': 'x'}, format='json').data['code'] == 'EOT_DAYS'
    go(c, 'eot', e.data, 'submit')
    go(pm, 'eot', e.data, 'approve', note='ok')
    assert go(c, 'eot', e.data, 'decision', grantedDays=10, decisionRef='x', on='2025-08-01').status_code == 409
    go(c, 'eot', e.data, 'submit_client', clientRef='APC/NHAI/EOT/1', on='2025-07-15')
    assert go(c, 'eot', e.data, 'decision', grantedDays=50, decisionRef='NHAI/1', on='2025-08-01').data['code'] == 'EOT_DECISION'
    d = go(c, 'eot', e.data, 'decision', grantedDays=30, withLd=False, decisionRef='NHAI/PIU/EOT/1', on='2025-08-01').data
    assert d['status'] == 'partly_granted'
    ld = c.get(f'{B}/{sky.pk}').data['ld']
    assert ld['revisedCompletion'] == date(2026, 3, 30) and ld['eotWithoutLd'] == 30
    from projects import contract_admin as ca
    pos = ca.ld_position(sky, forecast_finish=date(2026, 4, 14))  # 15 days late → 3 started weeks
    assert pos['delayDays'] == 15 and pos['ldUnits'] == 3 and pos['projectedLd'] == Decimal('15000.00')
    capped = ca.ld_position(sky, forecast_finish=date(2031, 1, 1))
    assert capped['capped'] and capped['projectedLd'] == Decimal('1000000.00')
    assert c.post(f'{B}/{sky.pk}/ld', {'kind': 'released', 'amount': '10', 'billRef': 'RA-3', 'on': '2025-09-01'}, format='json').data['code'] == 'LD_OVER_RELEASE'
    assert c.post(f'{B}/{sky.pk}/ld', {'kind': 'withheld', 'amount': '5000', 'billRef': 'RA-3', 'on': '2025-09-01'}, format='json').data['withheld'] == '5000'


def test_ie_observation_closure_advance_recovery_and_price_variation(seeded, client_for):
    sky = Project.objects.get(code='SKY')
    agreement(sky)
    approved_terms(client_for, sky)
    qa, eng, pm = client_for('qa.sky'), client_for('eng.sky'), client_for('pm.sky')
    v = qa.post(f'{B}/{sky.pk}/visits', {'visitDate': str(business_date()), 'inspector': 'R. Menon', 'inspectorOrg': 'IE', 'kind': 'hold_point', 'location': 'P3 pile cap',
                'holdPointReleased': False, 'observations': [{'severity': 'major', 'description': 'Cover blocks missing', 'requiredAction': 'Provide 75 mm cover', 'dueDate': str(business_date() + timedelta(days=2))},
                                                             {'severity': 'minor', 'description': 'Housekeeping'}]}, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert v.status_code == 201, v.data
    o = v.data['observations'][0]['id']
    assert eng.post(f'/api/v1/inspection-observations/{o}/act', {'action': 'close', 'ref': 'x'}, format='json').status_code == 403
    eng.post(f'/api/v1/inspection-observations/{o}/act', {'action': 'respond', 'text': 'Cover blocks fixed, photos attached'}, format='json')
    assert pm.post(f'/api/v1/inspection-observations/{o}/act', {'action': 'close', 'ref': ''}, format='json').data['code'] == 'CLOSURE_REF'
    r = pm.post(f'/api/v1/inspection-observations/{o}/act', {'action': 'close', 'ref': 'IE/SKY/OBS/12'}, format='json').data
    assert r['observations'][0]['status'] == 'closed' and r['status'] == 'recorded'
    # Mobilisation advance within the 10% limit, recovered between 10% and 80% of work done.
    c, fin = client_for('contracts.sky'), client_for('finance.checker')
    assert c.post(f'{B}/{sky.pk}/advances', {'kind': 'mobilisation', 'amount': '1000001', 'receivedOn': '2025-03-10', 'clientRef': 'x'}, format='json').data['code'] == 'ADVANCE_LIMIT'
    a = c.post(f'{B}/{sky.pk}/advances', {'kind': 'mobilisation', 'amount': '700000', 'receivedOn': '2025-03-10', 'clientRef': 'NHAI/MA/1'}, format='json').data
    go(c, 'advance', a, 'submit')
    a = go(fin, 'advance', a, 'approve', note='Credited').data
    rec = lambda **d: c.post(f"/api/v1/contract-docs/advance/{a['id']}/recover", d, format='json')
    x = rec(billRef='RA-1', billDate='2025-06-30', workValue='4500000', principal='300000').data  # 45% → (0.45-0.1)/0.7 = 50%
    assert x['position']['expectedToDate'] == '350000' and x['position']['shortfall'] == '50000'
    assert rec(billRef='RA-2', billDate='2025-07-30', workValue='4000000', principal='1').data['code'] == 'WORK_VALUE_BACKWARDS'
    assert rec(billRef='RA-2', billDate='2025-07-30', workValue='9000000', principal='500000').data['code'] == 'OVER_RECOVERY'
    assert rec(billRef='RA-1', billDate='2025-07-30', workValue='9000000', principal='1').data['code'] == 'DUPLICATE_BILL'
    # Price variation: missing index blocks submission; computed per component with frozen indices.
    for series, val in (('WPI-STEEL', '165'), ):
        assert client_for('contracts.sky').post('/api/v1/price-indices', {'series': series, 'month': '2025-06', 'value': val, 'source': 'RBI WPI release'}, format='json').status_code == 201
    pv = c.post(f'{B}/{sky.pk}/pv-claims', {'period': '2025-06', 'billRef': 'RA-1', 'workValue': '1000000'}, format='json').data
    assert pv['computation']['missing'] == ['CPI-IW 2025-06']
    assert go(c, 'pv', pv, 'submit').data['code'] == 'INDEX_MISSING'
    c.post('/api/v1/price-indices', {'series': 'CPI-IW', 'month': '2025-06', 'value': '110', 'source': 'Labour Bureau'}, format='json')
    assert c.post('/api/v1/price-indices', {'series': 'CPI-IW', 'month': '2025-06', 'value': '111', 'source': 'x'}, format='json').data['code'] == 'DUPLICATE_INDEX'
    s = go(c, 'pv', pv, 'submit').data
    # labour 1,000,000 × 25% × 10/100 = 25,000; steel 1,000,000 × 60% × 15/150 = 60,000
    assert s['status'] == 'in_review' and s['amount'] == '85000'
    assert go(pm, 'pv', pv, 'approve', note='ok').data['status'] == 'approved'
    assert c.post(f'{B}/{sky.pk}/pv-claims', {'period': '2025-06', 'billRef': 'RA-1b', 'workValue': '1'}, format='json').data['code'] == 'DUPLICATE_PERIOD'
