"""PR-16 acceptance: a closed item disappears from the open report and remains in historical snapshots; ageing basis
is explicit; exports apply identical filters; every stage and saved row respects the reader's scope."""
import csv
import io
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

from core.models import Project
from core.services import business_date
from iam.models import User
from masters.models import Item
from projects.models import WbsNode
from procurement.models import MaterialRequest, MaterialRequestLine, PendingSnapshot

pytestmark = pytest.mark.django_db


def _approved_mr(need_by, qty='25'):
    p = Project.objects.get(code='SKY');u = User.objects.get(username='eng.sky')
    item = Item.objects.filter(org=p.org).first()
    mr = MaterialRequest.objects.create(org=p.org, entity=p.entity, project=p, created_by=u, updated_by=u, status='approved', need_by=need_by,
                                        effective_date=business_date(), document_no=f'MR/TEST/{uuid.uuid4().hex[:6]}')
    MaterialRequestLine.objects.create(request=mr, line_no=1, item=item, uom=item.base_uom, wbs=WbsNode.objects.filter(project=p).first(),
                                       qty=Decimal(qty), approved_qty=Decimal(qty))
    return p, mr


def _url(p, **q):
    return f'/api/v1/projects/{p.pk}/pending-transactions' + ('?' + '&'.join(f'{k}={v}' for k, v in q.items()) if q else '')


def test_closed_item_leaves_open_report_but_stays_in_snapshot(seeded, client_for):
    today = business_date()
    p, mr = _approved_mr(today - timedelta(days=10))
    buyer = client_for('buyer')
    live = buyer.get(_url(p, stage='demand'))
    assert live.status_code == 200, live.data
    row = next(r for r in live.data['items'] if r['recordId'] == str(mr.pk))
    assert row['basis'] == 'due' and row['basisDate'] == (today - timedelta(days=10)).isoformat() and row['ageDays'] == 10
    assert row['band'] == '8_15' and row['action'] == 'Raise indent' and row['ownerRoles'] == ['Procurement buyer'] and row['qty'] == '25'
    assert row['link'] == f'/procurement/material-requests/{mr.pk}'
    # The cutoff moves the ageing reference explicitly.
    later = buyer.get(_url(p, stage='demand', asOf=(today + timedelta(days=30)).isoformat())).data['items']
    assert next(r for r in later if r['recordId'] == str(mr.pk))['band'] == '31_60'

    key = str(uuid.uuid4())
    snap = buyer.post(f'/api/v1/projects/{p.pk}/pending-snapshots', {'stage': 'demand', 'note': 'Weekly review'}, format='json', HTTP_IDEMPOTENCY_KEY=key)
    assert snap.status_code == 201, snap.data
    again = buyer.post(f'/api/v1/projects/{p.pk}/pending-snapshots', {'stage': 'demand', 'note': 'Weekly review'}, format='json', HTTP_IDEMPOTENCY_KEY=key)
    assert again.data['id'] == snap.data['id'] and PendingSnapshot.objects.filter(project=p).count() == 1

    mr.status = 'closed';mr.save(update_fields=['status'])
    assert all(r['recordId'] != str(mr.pk) for r in buyer.get(_url(p)).data['items'])
    saved = buyer.get(f"/api/v1/pending-snapshots/{snap.data['id']}").data
    assert any(r['recordId'] == str(mr.pk) and r['ageDays'] == 10 for r in saved['items']) and saved['filters']['stage'] == 'demand'
    s = PendingSnapshot.objects.get(pk=snap.data['id']);s.note = 'tampered'
    with pytest.raises(Exception):s.save()


def test_export_uses_identical_filters_and_is_formula_safe(seeded, client_for):
    today = business_date()
    p, overdue = _approved_mr(today - timedelta(days=40))
    _, future = _approved_mr(today + timedelta(days=5))
    overdue.purpose = '=HYPERLINK("x")';overdue.save(update_fields=['purpose'])
    buyer = client_for('buyer')
    q = {'stage': 'demand', 'overdue': 'true'}
    rows = buyer.get(_url(p, **q)).data['items']
    ids = {r['recordId'] for r in rows}
    assert str(overdue.pk) in ids and str(future.pk) not in ids
    resp = buyer.get(f'/api/v1/projects/{p.pk}/pending-transactions/export?stage=demand&overdue=true')
    assert resp.status_code == 200
    text = b''.join(resp.streaming_content).decode('utf-8-sig')
    body = text.split('Stage,Document,')[1]
    data = list(csv.reader(io.StringIO('Stage,Document,' + body)))[1:]
    assert len(data) == len(rows) and {d[1] for d in data} == {r['documentNo'] for r in rows}
    assert all(not cell.startswith('=') for line in csv.reader(io.StringIO(text)) for cell in line)
    assert buyer.get(_url(p, stage='bogus')).status_code == 422


def test_scope_hides_stages_projects_and_saved_rows(seeded, client_for):
    p, mr = _approved_mr(business_date())
    buyer = client_for('buyer')
    snap = buyer.post(f'/api/v1/projects/{p.pk}/pending-snapshots', {}, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4())).data
    # AP clerk may use the report but cannot view material requests: no demand rows, live or saved.
    ap = client_for('accounts')
    assert ap.get(_url(p)).status_code == 200
    assert all(r['stage'] != 'demand' for r in ap.get(_url(p)).data['items'])
    saved = ap.get(f"/api/v1/pending-snapshots/{snap['id']}").data
    assert saved['rowCount'] >= saved['visibleCount'] and all(r['resource'] != 'material_request' for r in saved['items'])
    # Users without report authority, or outside the project, get 404 (existence not disclosed).
    for outsider in ['vendor.ganesh', 'eng.sky']:
        assert client_for(outsider).get(_url(p)).status_code == 404
        assert client_for(outsider).get(f"/api/v1/pending-snapshots/{snap['id']}").status_code == 404
    other = Project.objects.exclude(pk=p.pk).filter(entity=p.entity).first()
    assert client_for('store.sky').get(_url(other)).status_code == 404
    assert client_for('auditor').post(f'/api/v1/projects/{p.pk}/pending-snapshots', {}, format='json').status_code == 404
