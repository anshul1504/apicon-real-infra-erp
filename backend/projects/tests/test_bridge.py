"""⭐ Bridge registers acceptance: piling checks, stage order, QA verification, stressing tolerance, launch gate, BBS weights."""
from datetime import date

import pytest

from core.models import Project

pytestmark = pytest.mark.django_db


def el(c, sky, **d):
    r = c.post(f'/api/v1/project-bridge/{sky.pk}/elements', d, format='json')
    assert r.status_code == 201, r.data
    return r.data


def stage(c, e, s, on, **extra):
    return c.post(f"/api/v1/structure-elements/{e['id']}/stages", {'stage': s, 'completedOn': on, **extra}, format='json')


def test_pile_register_checks_and_verification(seeded, client_for):
    sky = Project.objects.get(code='SKY')
    pl, eng, qa = client_for('planner.sky'), client_for('eng.sky'), client_for('qa.lead')
    p3 = el(pl, sky, elementType='foundation', code='P3-F', name='Pier P3 pile group', chainage='120+540')
    pile = el(pl, sky, elementType='pile', code='p3-p1', parentId=p3['id'], design={'dia_mm': 1200, 'founding_level': -18.5, 'design_length_m': 22})
    assert pile['stages'] == ['boring', 'reinforcement_cage', 'concreting', 'integrity_test'] and pile['code'] == 'P3-P1'
    assert client_for('eng.sky').post(f'/api/v1/project-bridge/{sky.pk}/elements', {'elementType': 'pile', 'code': 'X'}, format='json').status_code == 403
    assert stage(eng, pile, 'concreting', '2026-11-03').data['code'] == 'STAGE_ORDER'
    log = [{'from_m': 0, 'to_m': 6, 'soil': 'Silty sand'}, {'from_m': 6, 'to_m': 20, 'soil': 'Weathered rock'}]
    bad = stage(eng, pile, 'boring', '2026-11-01', data={'actual_founding_level': -17.0, 'strata': log})
    assert bad.status_code == 409 and bad.data['code'] == 'IE_APPROVAL_REQUIRED'
    assert stage(eng, pile, 'boring', '2026-11-01', data={'actual_founding_level': -19, 'strata': [{'from_m': 1, 'to_m': 5, 'soil': 'x'}]}).data['code'] == 'BORE_LOG_INVALID'
    r = stage(eng, pile, 'boring', '2026-11-01', ieApprovalRef='IE/SKY/2026/31', data={'actual_founding_level': -17.0, 'strata': log}).data
    assert r['records'][0]['flags'] and r['progress']['next'] == 'reinforcement_cage'
    stage(eng, pile, 'reinforcement_cage', '2026-11-02', reference='Cage C-14')
    assert stage(eng, pile, 'concreting', '2026-11-03', data={'grade': 'M35', 'theoretical_m3': 25, 'actual_m3': 24}).data['code'] == 'IE_APPROVAL_REQUIRED'
    r = stage(eng, pile, 'concreting', '2026-11-03', reference='Pour card 88', data={'grade': 'M35', 'theoretical_m3': 25, 'actual_m3': 28.5}).data
    rec = next(x for x in r['records'] if x['stage'] == 'concreting')
    assert rec['data']['overconsumption_pct'] == '14.0' and 'Over-consumption' in rec['flags'][0]
    assert stage(eng, pile, 'concreting', '2026-11-04', data={}).data['code'] == 'STAGE_RECORDED'
    assert stage(eng, pile, 'integrity_test', '2026-11-02', data={'method': 'PIT', 'result': 'ok'}).data['code'] == 'INVALID_DATES'
    assert eng.post(f"/api/v1/structure-elements/{pile['id']}/records/{rec['id']}/verify", {}, format='json').status_code == 403
    v = qa.post(f"/api/v1/structure-elements/{pile['id']}/records/{rec['id']}/verify", {}, format='json').data
    assert next(x for x in v['records'] if x['stage'] == 'concreting')['verifiedBy']
    r = stage(eng, pile, 'integrity_test', '2026-11-10', data={'method': 'PIT', 'result': 'ok'}).data
    assert r['progress']['percent'] == 100


def test_girder_stressing_launch_gate_and_bbs(seeded, client_for):
    sky = Project.objects.get(code='SKY')
    pl, eng, pm = client_for('planner.sky'), client_for('eng.sky'), client_for('pm.sky')
    g = el(pl, sky, elementType='girder', code='S2-G1', spanLengthM='40', design={'required_strength_mpa': 45})
    stage(eng, g, 'casting', '2026-10-01', data={'bed': 'Bed-2', 'grade': 'M45'})
    cables = [{'cable': 'C1', 'strands': 19, 'theoretical_mm': 250, 'measured_mm': 268}, {'cable': 'C2', 'strands': 19, 'theoretical_mm': 250, 'measured_mm': 252}]
    nojack = stage(eng, g, 'stressing', '2026-10-20', data={'cables': cables})
    assert nojack.status_code == 422 and 'jack_calibration_ref' in nojack.data['fieldErrors']
    assert stage(eng, g, 'stressing', '2026-10-20', data={'jack_calibration_ref': 'JC-2026-07', 'cables': cables}).data['code'] == 'IE_APPROVAL_REQUIRED'
    cables[0]['measured_mm'] = 260
    r = stage(eng, g, 'stressing', '2026-10-20', data={'jack_calibration_ref': 'JC-2026-07', 'cables': cables}).data
    assert next(x for x in r['records'] if x['stage'] == 'stressing')['data']['cables'][0]['difference_pct'] == '4.0'
    stage(eng, g, 'grouting', '2026-10-22', data={'flow_cone_s': 18, 'cube_strength_mpa': 32})
    assert stage(eng, g, 'launching', '2026-11-05', data={'span': 'S2', 'method': 'Launching girder'}).data['code'] == 'STRENGTH_NOT_MET'
    cast = next(x for x in r['records'] if x['stage'] == 'casting')
    eng.post(f"/api/v1/structure-elements/{g['id']}/records/{cast['id']}/update", {'data': {'cube_28d_mpa': 47.5}}, format='json')
    r = stage(eng, g, 'launching', '2026-11-05', data={'span': 'S2', 'method': 'Launching girder', 'bearing': 'POT-PTFE placed'}).data
    assert r['progress']['percent'] == 100
    # BBS: weight = members × bars × cut length × d²/162
    pc = el(pl, sky, elementType='pile_cap', code='P3-PC')
    b = eng.post(f"/api/v1/structure-elements/{pc['id']}/bbs", {'lines': [{'bar_mark': 'a1', 'dia_mm': 25, 'shape_code': '21', 'members': 1, 'bars_per_member': 40, 'cut_length_mm': 9000},
                                                                         {'bar_mark': 'B1', 'dia_mm': 12, 'shape_code': '51', 'members': 1, 'bars_per_member': 100, 'cut_length_mm': 3000}]}, format='json')
    assert b.status_code == 201, b.data
    b = b.data
    a1 = next(l for l in b['lines'] if l['barMark'] == 'A1')
    assert a1['totalLengthM'] == '360' and a1['unitWeight'] == '3.858' and a1['weightKg'] == '1388.88'
    assert eng.post(f"/api/v1/structure-elements/{pc['id']}/bbs", {'lines': [{'bar_mark': 'X', 'dia_mm': 13, 'members': 1, 'bars_per_member': 1, 'cut_length_mm': 1000}]}, format='json').status_code in (409, 422)
    b = eng.post(f"/api/v1/bbs/{b['id']}/transitions", {'action': 'submit', 'expectedVersion': b['version']}, format='json').data
    b = pm.post(f"/api/v1/bbs/{b['id']}/transitions", {'action': 'approve', 'expectedVersion': b['version'], 'note': 'ok'}, format='json').data
    assert b['status'] == 'approved'
    steel = pl.get(f'/api/v1/project-bridge/{sky.pk}').data['steel']
    assert {s['diaMm'] for s in steel} == {12, 25}
