"""PL-07 acceptance: approved revision never rewrites the original baseline; actual/committed/forecast with explicit rules."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from core.models import Project
from procurement.models import Commitment
from projects.models import Budget, ForecastVersion
from projects.tests.test_estimates import build

pytestmark = pytest.mark.django_db


def key():
    return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}


def act(c, b, action, note=''):
    d = c.get(f"/api/v1/budgets/{b['id']}").data
    return c.post(f"/api/v1/budgets/{b['id']}/transitions", {'expectedVersion': d['version'], 'action': action, 'note': note}, format='json')


def test_budget_baseline_controls_and_frozen_forecast(seeded, client_for):
    Project.objects.filter(code='SKY').update(start_date=date(2026, 4, 1), end_date=date(2026, 9, 30))
    c, sky, e, lid = build(client_for)
    pm, fin = client_for('pm.sky'), client_for('finance.checker')
    e = c.post(f"/api/v1/estimates/{e['id']}/transitions", {'expectedVersion': e['version'], 'action': 'submit'}, format='json').data
    e = pm.post(f"/api/v1/estimates/{e['id']}/transitions", {'expectedVersion': e['version'], 'action': 'approve', 'note': 'ok'}, format='json').data
    assert e['status'] == 'approved', e
    b = c.post(f'/api/v1/project-budgets/{sky.pk}/revisions', {'reason': 'Contract budget', 'fromEstimate': True}, format='json', **key())
    assert b.status_code == 201, b.data
    b = b.data
    assert Decimal(b['total']) == Decimal(e['total']) and {l['period'] for l in b['lines']} == {f'2026-0{m}' for m in range(4, 10)}
    assert {l['category'] for l in b['lines']} == {'material', 'labour', 'overhead'}
    assert act(c, b, 'submit').data['status'] == 'in_review'
    assert act(pm, b, 'approve', 'x').status_code in (403, 409, 422)
    b = act(fin, b, 'approve', 'Funds available').data
    assert b['isBaseline'] and b['isCurrent']
    original = Decimal(b['total'])
    root = next(l['wbsId'] for l in b['lines'])
    # Commitments mapped by indent budget code; unmatched codes stay visible as Unallocated.
    for code, amt in (('1', '5000'), ('NO-SUCH', '700')):
        Commitment.objects.create(org=sky.org, project=sky, budget_code=code, source_type='procurement.purchaseorder', source_id=uuid.uuid4(), document_no='PO/T', amount=Decimal(amt), reason='release')
    ctl = c.get(f'/api/v1/project-budgets/{sky.pk}/controls').data
    row = next(r for r in ctl['rows'] if r['wbs'] == '1')
    assert row['committed'] == '5000' and row['openCommitment'] == '5000' and Decimal(row['eac']) == original and not row['overrun']
    assert any(r['wbs'] == 'Unallocated' and r['committed'] == '700' for r in ctl['rows']) and ctl['rules']['eac']
    # Revision raises the budget; the original baseline stays as approved.
    r = c.post(f'/api/v1/project-budgets/{sky.pk}/revisions', {'reason': 'Variation 1 — additional pile'}, format='json', **key()).data
    r = c.patch(f"/api/v1/budgets/{r['id']}", {'expectedVersion': r['version'], 'cells': [{'wbsId': root, 'category': 'subcontract', 'period': '2026-07', 'amount': '20000'}]}, format='json').data
    assert Decimal(r['total']) == original + 20000
    assert c.patch(f"/api/v1/budgets/{r['id']}", {'expectedVersion': r['version'], 'cells': [{'wbsId': root, 'category': 'material', 'period': '2026-13', 'amount': '1'}]}, format='json').status_code in (400, 422)
    act(c, r, 'submit')
    r = act(fin, r, 'approve', 'ok').data
    assert r['isCurrent'] and not r['isBaseline']
    base = Budget.objects.get(project=sky, is_baseline=True)
    assert base.total == original and base.status == 'superseded'
    ctl = c.get(f'/api/v1/project-budgets/{sky.pk}/controls').data
    row = next(x for x in ctl['rows'] if x['wbs'] == '1')
    assert Decimal(row['baseline']) == original and Decimal(row['budget']) == original + 20000
    # Named forecast with a manual ETC above budget flags the overrun and is frozen.
    f = pm.post(f'/api/v1/project-budgets/{sky.pk}/forecasts', {'name': 'FY27 Q1', 'assumptions': 'Cement at 500/bag, no further variation', 'etc': {root: '999999'}}, format='json', **key())
    assert f.status_code == 201, f.data
    fv = ForecastVersion.objects.get(pk=f.data['id'])
    assert any(x['overrun'] for x in fv.rows) and fv.method == 'manual' and len(fv.fingerprint) == 64
    assert pm.post(f'/api/v1/project-budgets/{sky.pk}/forecasts', {'name': 'fy27 q1', 'assumptions': 'x'}, format='json', **key()).data['code'] == 'DUPLICATE_FORECAST'
    assert pm.post(f'/api/v1/project-budgets/{sky.pk}/forecasts', {'name': 'Future', 'assumptions': 'x', 'asOf': '2099-01-01'}, format='json', **key()).data['code'] == 'INVALID_DATES'
    assert client_for('eng.sky').post(f'/api/v1/project-budgets/{sky.pk}/forecasts', {'name': 'E', 'assumptions': 'x'}, format='json', **key()).status_code in (403, 404)
    assert client_for('eng.met').get(f'/api/v1/project-budgets/{sky.pk}').status_code == 404
