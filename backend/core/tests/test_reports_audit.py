"""Reports module: NFR-03 audit-trail viewer scope + CSV, export middleware log, print log, exports mine/all."""
import pytest

from core.models import AuditEvent
from iam.models import User

pytestmark = pytest.mark.django_db


def test_audit_trail_is_auditor_admin_only_and_filters(client_for):
    u = User.objects.get(username='eng.sky')
    AuditEvent.objects.create(org_id=u.org_id, actor=u, action='mr.submit', object_type='procurement.materialrequest', object_id='X-1', reason='rt-probe')
    assert client_for('eng.sky').get('/api/v1/audit-events').status_code == 403
    aud = client_for('auditor')
    r = aud.get('/api/v1/audit-events?q=rt-probe')
    assert r.status_code == 200 and [e['objectId'] for e in r.data['items']] == ['X-1']
    assert r.data['items'][0]['actor'] and r.data['items'][0]['action'] == 'mr.submit'
    assert aud.get('/api/v1/audit-events?action=zzz').data['items'] == []
    assert 'actions' in aud.get('/api/v1/audit-events/facets').data
    assert aud.get('/api/v1/audit-events?from=bad').status_code in (400, 422)


def test_csv_download_is_logged_and_shown_in_exports(client_for):
    aud = client_for('auditor')
    r = aud.get('/api/v1/audit-events/export')
    assert r.status_code == 200 and r['Content-Type'].startswith('text/csv')
    ev = AuditEvent.objects.filter(action='data.export', actor__username='auditor').latest('at')
    assert ev.data['format'] == 'CSV' and ev.data['filename'].startswith('audit-trail-')
    mine = aud.get('/api/v1/export-log').data
    assert mine['canSeeAll'] and mine['items'][0]['name'].startswith('audit-trail-')


def test_print_log_mine_vs_everyone(client_for):
    eng = client_for('eng.sky')
    assert eng.post('/api/v1/export-log/printed', {'title': 'MR print', 'path': '/print/material-request/1'}, format='json').status_code == 201
    assert eng.post('/api/v1/export-log/printed', {'title': 'x', 'path': 'http://evil'}, format='json').status_code in (400, 422)
    mine = eng.get('/api/v1/export-log').data
    assert mine['items'][0]['kind'] == 'Print / PDF' and not mine['canSeeAll']
    assert eng.get('/api/v1/export-log?scope=all').status_code == 403
    allx = client_for('auditor').get('/api/v1/export-log?scope=all').data['items']
    assert any(x['actor'] and x['path'] == '/print/material-request/1' for x in allx)
