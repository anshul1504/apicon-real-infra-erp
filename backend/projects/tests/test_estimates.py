"""PL-03/04 acceptance: 10 units × norm 2 = 20 before wastage, frozen approved estimate, missing rate block, variance, import."""
import uuid
from decimal import Decimal

import pytest

from core.models import LegalEntity, Project
from masters.models import Uom
from projects.models import EstimateResource, ProjectEstimate

pytestmark = pytest.mark.django_db


def key():
    return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}


def rate(c, code, name, uom, value, frm, t='material'):
    ent = LegalEntity.objects.get(code='APC')
    r = c.post('/api/v1/resource-rates', {'entityId': str(ent.pk), 'resourceType': t, 'code': code, 'name': name, 'uomId': str(Uom.objects.get(code=uom).pk),
               'rate': value, 'effectiveFrom': frm, 'source': 'PO average Q3'}, format='json', **key())
    return r


def build(client_for):
    c, sky = client_for('planner.sky'), Project.objects.get(code='SKY')
    Uom.objects.get_or_create(org=sky.org, code='DAY', defaults={'name': 'Man-day'})
    assert rate(c, 'CEM53', 'Cement OPC 53', 'BAG', '450', '2026-01-01').status_code == 201
    assert rate(c, 'MASON', 'Mason', 'DAY', '900', '2026-01-01', 'labour').status_code == 201
    assert rate(c, 'CEM53', 'dup', 'BAG', '460', '2026-01-01').data['code'] == 'DUPLICATE_RATE'
    assert rate(c, 'CEM53', 'Cement', 'KG', '9', '2026-02-01').data['code'] == 'RATE_BASIS_CHANGED'
    e = c.post(f'/api/v1/project-estimates/{sky.pk}/revisions', {'title': 'Tender-stage estimate', 'rateDate': '2026-06-01', 'overheadPct': '10'}, format='json', **key())
    assert e.status_code == 201, e.data
    e = e.data
    e = c.post(f"/api/v1/estimates/{e['id']}/lines", {'key': 'b2.1', 'description': 'RCC M35 pile cap', 'uom': 'CUM', 'quantity': '10', 'qtySource': 'Client BOQ item 2.1'}, format='json').data
    lid = e['lines'][0]['id']
    e = c.post(f"/api/v1/estimates/{e['id']}/lines/{lid}/resources", {'resourceType': 'material', 'code': 'cem53', 'norm': '2', 'wastagePct': '5'}, format='json').data
    e = c.post(f"/api/v1/estimates/{e['id']}/lines/{lid}/resources", {'resourceType': 'labour', 'code': 'MASON', 'productivity': '4'}, format='json').data
    return c, sky, e, lid


def test_rate_analysis_bases_missing_rate_and_frozen_baseline(seeded, client_for):
    c, sky, e, lid = build(client_for)
    pm = client_for('pm.sky')
    cem = next(r for r in e['lines'][0]['resources'] if r['code'] == 'CEM53')
    assert cem['qtyBeforeWastage'] == '20' and cem['qty'] == '21' and cem['rate'] == '450' and cem['cost'] == '9450' and cem['rateDate']
    mason = next(r for r in e['lines'][0]['resources'] if r['code'] == 'MASON')
    assert mason['norm'] == '0.25' and mason['qty'] == '2.5' and mason['cost'] == '2250'
    line = e['lines'][0]
    assert line['directCost'] == '11700' and line['amount'] == '12870' and line['unitRate'] == '1287'
    e = c.post(f"/api/v1/estimates/{e['id']}/lines/{lid}/resources", {'resourceType': 'equipment', 'code': 'VIB60', 'name': 'Needle vibrator', 'uom': 'DAY', 'norm': '0.1'}, format='json').data
    r = c.post(f"/api/v1/estimates/{e['id']}/transitions", {'expectedVersion': e['version'], 'action': 'submit'}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'MISSING_RATE'
    vib = next(x for x in e['lines'][0]['resources'] if x['code'] == 'VIB60')
    assert c.patch(f"/api/v1/estimates/{e['id']}/resources/{vib['id']}", {'rate': '300'}, format='json').status_code == 422  # basis required
    e = c.patch(f"/api/v1/estimates/{e['id']}/resources/{vib['id']}", {'rate': '300', 'rateSource': 'Hire quote HQ-17'}, format='json').data
    e = c.post(f"/api/v1/estimates/{e['id']}/transitions", {'expectedVersion': e['version'], 'action': 'submit'}, format='json').data
    assert e['status'] == 'in_review'
    assert c.post(f"/api/v1/estimates/{e['id']}/transitions", {'expectedVersion': e['version'], 'action': 'approve'}, format='json').status_code in (403, 409, 422)
    e = pm.post(f"/api/v1/estimates/{e['id']}/transitions", {'expectedVersion': e['version'], 'action': 'approve', 'note': 'Baseline'}, format='json').data
    assert e['status'] == 'approved'
    base_total = e['total']
    # A later master rate never recosts the approved estimate.
    assert rate(c, 'CEM53', 'Cement OPC 53', 'BAG', '500', '2026-09-01').status_code == 201
    assert client_for('planner.sky').get(f"/api/v1/estimates/{e['id']}").data['total'] == base_total
    assert EstimateResource.objects.get(line__estimate_id=e['id'], code='CEM53').rate == Decimal('450')
    # Revision: clone → refresh at a later rate date → variance must be explained.
    r = c.post(f'/api/v1/project-estimates/{sky.pk}/revisions', {'title': 'Rev 1 — cement escalation', 'rateDate': '2026-10-01', 'overheadPct': '10'}, format='json', **key())
    assert r.status_code == 201, r.data
    rev = c.post(f"/api/v1/estimates/{r.data['id']}/refresh-rates", {}, format='json').data
    assert next(x for x in rev['lines'][0]['resources'] if x['code'] == 'CEM53')['cost'] == '10500'
    assert next(x for x in rev['lines'][0]['resources'] if x['code'] == 'VIB60')['rate'] == '300'  # manual basis kept
    s = c.post(f"/api/v1/estimates/{rev['id']}/transitions", {'expectedVersion': rev['version'], 'action': 'submit'}, format='json')
    assert s.data['code'] == 'VARIANCE_NOTE_REQUIRED'
    var = c.get(f"/api/v1/estimates/{rev['id']}/variance").data
    assert next(t for t in var['byType'] if t['type'] == 'material')['diff'] == '1050.00' and var['lines'][0]['change'] == 'changed'
    rev = c.patch(f"/api/v1/estimates/{rev['id']}", {'expectedVersion': rev['version'], 'varianceNote': 'Cement rate revised from 450 to 500 per bag'}, format='json').data
    rev = c.post(f"/api/v1/estimates/{rev['id']}/transitions", {'expectedVersion': rev['version'], 'action': 'submit'}, format='json').data
    rev = pm.post(f"/api/v1/estimates/{rev['id']}/transitions", {'expectedVersion': rev['version'], 'action': 'approve', 'note': 'ok'}, format='json').data
    assert rev['status'] == 'approved' and ProjectEstimate.objects.get(pk=e['id']).status == 'superseded'
    req = c.get(f"/api/v1/estimates/{rev['id']}/requirements").data['items']
    assert {x['code'] for x in req} == {'CEM53', 'MASON', 'VIB60'}
    out = c.get(f"/api/v1/estimates/{rev['id']}/export")
    assert out.status_code == 200 and b'CEM53 Cement OPC 53' in out.content and b'Hire quote HQ-17' in out.content
    assert client_for('eng.met').get(f"/api/v1/estimates/{rev['id']}").status_code == 404


def test_spreadsheet_import_is_validated_all_or_nothing(seeded, client_for):
    c, sky, e, lid = build(client_for)
    bad = 'item_code,description,uom,quantity,qty_source,wbs_code,resource_type,resource_code,resource_name,resource_uom,norm,productivity,wastage_pct\n' \
          'B3.1,Pier shaft,CUM,abc,BOQ 3.1,1.2,material,CEM53,,,2,,3\n' \
          'B3.2,Pier cap,CUM,5,BOQ 3.2,9.9,steel,X,,,,,\n'
    r = c.post(f"/api/v1/estimates/{e['id']}/import", {'csv': bad}, format='json')
    assert r.status_code == 422 and r.data['code'] == 'IMPORT_INVALID' and len(r.data['fieldErrors']['file']) >= 3
    assert len(c.get(f"/api/v1/estimates/{e['id']}").data['lines']) == 1
    good = 'item_code,description,uom,quantity,qty_source,wbs_code,resource_type,resource_code,resource_name,resource_uom,norm,productivity,wastage_pct\n' \
           'B3.1,Pier shaft,CUM,8,BOQ 3.1,1.2,material,CEM53,,,2,,3\n' \
           'B3.1,Pier shaft,CUM,8,BOQ 3.1,1.2,labour,MASON,,,,5,\n'
    r = c.post(f"/api/v1/estimates/{e['id']}/import", {'csv': good}, format='json')
    assert r.status_code == 200 and r.data['lines'] == 1 and r.data['resources'] == 2
    line = next(l for l in r.data['estimate']['lines'] if l['key'] == 'B3.1')
    assert line['wbs'] == '1.2' and next(x for x in line['resources'] if x['code'] == 'CEM53')['qtyBeforeWastage'] == '16'
    by_wbs = c.get(f"/api/v1/estimates/{e['id']}/requirements?group=wbs").data['items']
    assert any(x['group'] == '1.2' and x['code'] == 'CEM53' for x in by_wbs)
