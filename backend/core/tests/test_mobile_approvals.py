"""MB-02 Approvals on phone: the app decides through the record's own transitions API advertised as `decideApi`.
A stale version returns a conflict and leaves the approval unapplied; the decision is visible in the ERP record."""
import pytest

from procurement.tests.test_material_request import _create, _t

pytestmark = pytest.mark.django_db


def _pending(client_for):
    eng = client_for('eng.sky')
    mr = _create(eng, key='mb02').data
    assert _t(eng, mr['id'], 'submit', mr['version']).status_code == 200
    pm = client_for('pm.sky')
    task = next(i for i in pm.get('/api/v1/me/approvals').data['items'] if i['recordId'] == mr['id'])
    return pm, task, mr


def test_decide_api_is_the_records_own_transitions_endpoint(client_for):
    pm, task, mr = _pending(client_for)
    assert task['decideApi'] == f"material-requests/{mr['id']}/transitions" and 'reject' in task['noteRequired']
    from django.urls import resolve
    from core.api.views import DECIDE_API
    import uuid
    for res, path in DECIDE_API.items():  # every advertised path routes to a real endpoint
        resolve(f'/api/v1/{path}/{uuid.uuid4()}/transitions')


def test_stale_phone_decision_conflicts_then_current_one_applies(client_for):
    pm, task, mr = _pending(client_for)
    stale = pm.post(f"/api/v1/{task['decideApi']}", {'action': 'approve', 'expectedVersion': task['version'] - 1, 'note': ''}, format='json')
    assert stale.status_code == 409
    assert any(i['recordId'] == mr['id'] for i in pm.get('/api/v1/me/approvals').data['items'])  # still pending
    r = pm.post(f"/api/v1/{task['decideApi']}", {'action': 'reject', 'expectedVersion': task['version'], 'note': 'Duplicate request'}, format='json')
    assert r.status_code == 200 and r.data['status'] == 'rejected'
    assert all(i['recordId'] != mr['id'] for i in pm.get('/api/v1/me/approvals').data['items'])
    assert client_for('eng.sky').get(f"/api/v1/material-requests/{mr['id']}").data['status'] == 'rejected'  # same record in ERP
