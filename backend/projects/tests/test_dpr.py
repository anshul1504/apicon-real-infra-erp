"""PL-06 acceptance: prefill from current plan, work-limit validation, PM review feeds progress once, offline retry = one record."""
import uuid
from datetime import date

import pytest

from core.models import Project, Site
from masters.models import Uom
from projects.models import Dpr, ProgressEvent, Schedule

pytestmark = pytest.mark.django_db


def key():
    return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}


def plan(client_for):
    c, pm, sky = client_for('planner.sky'), client_for('pm.sky'), Project.objects.get(code='SKY')
    c.post(f'/api/v1/project-master/{sky.pk}/calendar', {'weeklyOff': [7], 'holidays': [], 'hoursPerDay': '9', 'effectiveFrom': '2026-01-01'}, format='json', **key())
    s = c.post(f'/api/v1/project-schedules/{sky.pk}/revisions', {'reason': 'Programme', 'startDate': '2026-11-02'}, format='json', **key()).data
    cum = Uom.objects.get(code='CUM')
    s = c.post(f"/api/v1/schedules/{s['id']}/activities", {'key': 'A10', 'name': 'Pile concreting', 'duration': 60, 'plannedQty': '100', 'uomId': str(cum.pk)}, format='json').data
    s = c.post(f"/api/v1/schedules/{s['id']}/activities", {'key': 'A20', 'name': 'Pile cap', 'duration': 10, 'constraintStart': '2027-03-01'}, format='json').data
    s = c.post(f"/api/v1/schedules/{s['id']}/transitions", {'expectedVersion': s['version'], 'action': 'submit'}, format='json').data
    s = pm.post(f"/api/v1/schedules/{s['id']}/transitions", {'expectedVersion': s['version'], 'action': 'approve', 'note': 'ok'}, format='json').data
    assert s['isCurrent'], s
    return sky, Site.objects.get(project=sky, code='S1')


def body(site, op, qty='30', on='2026-12-01', **extra):
    return {'operationId': op, 'siteId': str(site.pk), 'reportDate': on, 'shift': 'day', 'weather': 'Clear',
            'lines': [{'activityKey': 'A10', 'qty': qty, 'constraintNote': 'Rig breakdown 2 h', 'drawingRef': 'GAD-P1 R2'}],
            'resources': [{'kind': 'manpower', 'category': 'Skilled — piling', 'contractor': 'Shree Piling', 'count': 12, 'hours': '8'},
                          {'kind': 'equipment', 'category': 'Hydraulic piling rig', 'count': 1, 'hours': '6', 'idleHours': '2', 'idleReason': 'Breakdown'}],
            'delays': [{'activityKey': 'A10', 'category': 'equipment', 'hoursLost': '2', 'description': 'Kelly bar repair'}], **extra}


def test_offline_retry_creates_one_dpr_and_one_progress_contribution(seeded, client_for):
    sky, site = plan(client_for)
    eng, pm = client_for('eng.sky'), client_for('pm.sky')
    pre = eng.get(f'/api/v1/project-dprs/{sky.pk}/prefill?site={site.pk}&date=2026-12-01').data
    assert [a['activityKey'] for a in pre['activities']] == ['A10'] and pre['activities'][0]['previousQty'] == '0'
    url = f'/api/v1/project-dprs/{sky.pk}/reports'
    a = eng.post(url, body(site, 'dev-1:op-1'), format='json')
    b = eng.post(url, body(site, 'dev-1:op-1'), format='json')
    c = eng.post(url, body(site, 'dev-1:op-1'), format='json')
    assert a.status_code == 201 and b.status_code == c.status_code == 200 and a.data['id'] == b.data['id'] == c.data['id']
    assert Dpr.objects.filter(project=sky).count() == 1
    assert eng.post(url, body(site, 'dev-1:op-2'), format='json').data['code'] == 'DUPLICATE_DPR'
    d = a.data
    d = eng.post(f"/api/v1/dprs/{d['id']}/transitions", {'expectedVersion': d['version'], 'action': 'submit'}, format='json').data
    assert eng.post(f"/api/v1/dprs/{d['id']}/transitions", {'expectedVersion': d['version'], 'action': 'approve'}, format='json').status_code in (403, 409, 422)
    d = pm.post(f"/api/v1/dprs/{d['id']}/transitions", {'expectedVersion': d['version'], 'action': 'approve', 'note': 'ok'}, format='json').data
    assert d['status'] == 'approved'
    ev = ProgressEvent.objects.filter(project=sky, activity_key='A10')
    assert ev.count() == 1 and ev.first().percent_complete == 30 and ev.first().actual_start == date(2026, 12, 1)
    # Delay reasons never move the plan.
    sch = Schedule.objects.get(project=sky, is_current=True)
    assert sch.approved_snapshot['A10']['finish'] == str(sch.activities.get(key='A10').finish)
    pre = eng.get(f'/api/v1/project-dprs/{sky.pk}/prefill?site={site.pk}&date=2026-12-02').data
    assert pre['activities'][0]['previousQty'] == '30' and pre['resources'][0]['count'] == 12 and pre['resourcesFrom'] == d['documentNo']


def test_cumulative_work_limit_and_scope(seeded, client_for):
    sky, site = plan(client_for)
    eng = client_for('eng.sky')
    url = f'/api/v1/project-dprs/{sky.pk}/reports'
    assert eng.post(url, body(site, 'x1', qty='60', on='2026-12-01'), format='json').status_code == 201
    over = eng.post(url, body(site, 'x2', qty='45', on='2026-12-02'), format='json')
    assert over.status_code == 409 and over.data['code'] == 'DPR_EXCEEDS_LIMIT'
    assert eng.post(url, body(site, 'x3', qty='40', on='2026-12-02'), format='json').status_code == 201
    assert eng.post(url, body(site, 'x4', on='2099-01-01'), format='json').data['code'] == 'INVALID_DATES'
    assert eng.post(url, {**body(site, 'x5', on='2026-12-03'), 'lines': [{'activityKey': 'ZZ9', 'qty': '1'}]}, format='json').data['code'] == 'UNKNOWN_ACTIVITY'
    assert client_for('eng.met').post(url, body(site, 'x6', on='2026-12-04'), format='json').status_code == 404
    assert client_for('planner.sky').post(url, body(site, 'x7', on='2026-12-04'), format='json').status_code == 403
