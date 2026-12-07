"""PR-21 acceptance: dashboard values reconcile against the equivalent filtered reports; metric period, refresh time and
drill-down filter are shown; export keeps the same basis; dated snapshots are immutable; access follows scope."""
import uuid

import pytest

from core.models import Project
from procurement.models import MisSnapshot
from procurement.tests.test_vendor_report import _trail

pytestmark = pytest.mark.django_db


def _sky():
    return Project.objects.get(code='SKY')


def _mis(c, **q):
    return c.get(f'/api/v1/projects/{_sky().pk}/procurement-mis?' + '&'.join(f'{k}={v}' for k, v in q.items()))


def test_kpis_reconcile_with_filtered_reports(seeded, client_for):
    _trail(client_for)
    mgmt = client_for('mgmt');p = _sky()
    d = _mis(mgmt).data
    k = {x['key']: x for x in d['kpis']}
    assert d['period']['from'] and d['period']['to'] and d['refreshedAt']
    assert all(x['visible'] for x in d['kpis'] if x['key'] != 'overEstimate') and k['spend']['basis'] == 'Period'
    # Spend / PO / QC / in-process equal the vendor report with the same project + period
    vr = mgmt.get(f"/api/v1/vendor-report?entity={p.entity_id}&project={p.pk}&dateFrom={d['period']['from']}&dateTo={d['period']['to']}").data
    assert k['spend']['value'] == vr['totals']['invoiced'] and float(k['spend']['value']) > 0
    assert k['poReleased']['value'] == vr['totals']['ordered'] and k['qcRejects']['value'] == vr['totals']['rejectedLots']
    assert k['invoicesInProcess']['value'] == vr['totals']['invoicePending']
    op = mgmt.get(f'/api/v1/vendor-report?entity={p.entity_id}&project={p.pk}&status=open').data
    assert k['openCommitment']['value'] == op['totals']['openPo'] and k['openCommitment']['basis'] == 'As at now'
    # Ageing KPIs equal the pending-transactions report at the same cutoff
    pend = mgmt.get(f"/api/v1/projects/{p.pk}/pending-transactions?asOf={d['period']['to']}").data
    stage = {s['stage']: s for s in pend['summary']['stages']}
    assert k['receiptAgeing']['value'] == stage['receipt']['count']
    assert k['invoiceAgeing']['count'] == stage['invoice']['count'] and k['invoiceAgeing']['value'] == stage['invoice']['value']
    assert sum(b['count'] for b in k['invoiceAgeing']['detail']) == stage['invoice']['count']
    late = mgmt.get(f"/api/v1/projects/{p.pk}/pending-transactions?asOf={d['period']['to']}&stage=demand&overdue=true").data
    assert k['shortages']['value'] == len(late['items'])
    # drill link carries the exact filter
    assert f"project={p.pk}" in k['spend']['link'] and 'metric=invoiced' in k['spend']['link'] and f"dateTo={d['period']['to']}" in k['spend']['link']
    # a period with no activity is zero, not "all time"
    empty = {x['key']: x for x in _mis(mgmt, dateFrom='2020-04-01', dateTo='2020-04-30').data['kpis']}
    assert empty['spend']['value'] == '0.00' and empty['poReleased']['value'] == '0.00'


def test_export_same_basis_and_snapshot_immutable(seeded, client_for):
    _trail(client_for)
    mgmt = client_for('mgmt');p = _sky()
    live = {x['key']: x for x in _mis(mgmt).data['kpis']}
    resp = mgmt.get(f'/api/v1/projects/{p.pk}/procurement-mis/export')
    text = b''.join(resp.streaming_content).decode('utf-8-sig')
    assert resp.status_code == 200 and 'Spend (posted invoices)' in text and live['spend']['value'] in text and 'Period' in text
    key = str(uuid.uuid4())
    body = {'note': 'Monthly review — Dec'}
    s = mgmt.post(f'/api/v1/projects/{p.pk}/procurement-mis/snapshots', body, format='json', HTTP_IDEMPOTENCY_KEY=key)
    assert s.status_code == 201, s.data
    again = mgmt.post(f'/api/v1/projects/{p.pk}/procurement-mis/snapshots', body, format='json', HTTP_IDEMPOTENCY_KEY=key)
    assert again.data['id'] == s.data['id'] and MisSnapshot.objects.count() == 1
    snap = {x['key']: x for x in s.data['kpis']}
    assert snap['spend']['value'] == live['spend']['value'] and s.data['fingerprint']
    obj = MisSnapshot.objects.get()
    with pytest.raises(Exception):
        obj.note = 'edit';obj.save()
    got = client_for('auditor').get(f"/api/v1/procurement-mis/snapshots/{s.data['id']}")
    assert got.status_code == 200 and got.data['kpis'] == s.data['kpis']
    exp = client_for('auditor').get(f"/api/v1/procurement-mis/snapshots/{s.data['id']}/export")
    assert obj.document_no in b''.join(exp.streaming_content).decode('utf-8-sig')


def test_scope(seeded, client_for):
    p = _sky()
    assert _mis(client_for('store.sky')).status_code == 404
    assert _mis(client_for('vendor.ganesh')).status_code == 404
    assert _mis(client_for('pm.met')).status_code == 404
    assert _mis(client_for('pm.sky')).status_code == 200
    # auditors read and export but do not publish
    assert client_for('auditor').post(f'/api/v1/projects/{p.pk}/procurement-mis/snapshots', {}, format='json').status_code == 404
    assert _mis(client_for('mgmt'), dateFrom='2026-12-02', dateTo='2026-12-01').status_code == 422
