"""PL-09/10/11 acceptance: calendar-aware CPM, cycle rejection, baseline vs revision, untouchable actuals, WBS-filtered Gantt."""
import uuid
from datetime import date

import pytest

from core.models import Project
from projects.models import Schedule, WbsNode

pytestmark = pytest.mark.django_db
START = date(2026, 1, 5)  # Monday


def key():
    return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}


def setup(client_for):
    c, sky = client_for('planner.sky'), Project.objects.get(code='SKY')
    r = c.post(f'/api/v1/project-master/{sky.pk}/calendar', {'weeklyOff': [7], 'holidays': [{'date': '2026-01-26', 'name': 'Republic Day'}],
               'hoursPerDay': '9', 'effectiveFrom': '2026-01-01'}, format='json', **key())
    assert r.status_code == 201, r.data
    s = c.post(f'/api/v1/project-schedules/{sky.pk}/revisions', {'reason': 'Original programme', 'startDate': str(START)}, format='json', **key())
    assert s.status_code == 201, s.data
    return c, sky, s.data


def add(c, s, **d):
    r = c.post(f"/api/v1/schedules/{s['id']}/activities", d, format='json')
    assert r.status_code == 201, r.data
    return r.data


def link(c, s, p, q, **d):
    return c.post(f"/api/v1/schedules/{s['id']}/links", {'predecessorId': p, 'successorId': q, **d}, format='json')


def act(c, s, k):
    return next(a for a in s['activities'] if a['key'] == k)


def build(c, s):
    w11, w12 = WbsNode.objects.get(project__code='SKY', code='1.1'), WbsNode.objects.get(project__code='SKY', code='1.2')
    s = add(c, s, key='a10', name='Piling P1–P3', duration=5, wbsId=str(w11.pk), crew='Piling rig', crewSize=6)
    s = add(c, s, key='A20', name='Pile caps', duration=3, wbsId=str(w12.pk), crew='Shuttering', crewSize=8)
    s = add(c, s, key='M1', name='Foundations complete', isMilestone=True, wbsId=str(w12.pk))
    s = add(c, s, key='A30', name='Pier shaft', duration=2, constraintStart='2026-01-25', wbsId=str(w12.pk))
    s = link(c, s, act(c, s, 'A10')['id'], act(c, s, 'A20')['id']).data
    s = link(c, s, act(c, s, 'A20')['id'], act(c, s, 'M1')['id']).data
    return s


def test_calendar_cpm_cycles_and_predecessor_roll(seeded, client_for):
    c, sky, s = setup(client_for)
    s = build(c, s)
    a10, a20, m1, a30 = (act(c, s, k) for k in ('A10', 'A20', 'M1', 'A30'))
    assert (a10['start'], a10['finish']) == (date(2026, 1, 5), date(2026, 1, 9))
    assert (a20['start'], a20['finish']) == (date(2026, 1, 10), date(2026, 1, 13))  # Sunday 11th skipped
    assert m1['start'] == m1['finish'] == date(2026, 1, 14)
    assert a30['start'] == date(2026, 1, 27) and any('non-working' in x for x in a30['adjustments'])  # Sun 25 + holiday 26
    assert a30['critical'] and a10['totalFloat'] > 0  # the constraint on A30 drives the finish
    bad = link(c, s, a20['id'], a10['id'])
    assert bad.status_code == 409 and bad.data['code'] == 'SCHEDULE_CYCLE'
    assert len(c.get(f"/api/v1/schedules/{s['id']}").data['links']) == 2
    # Moving the predecessor rolls the successor by its link and the calendar.
    s = c.patch(f"/api/v1/schedules/{s['id']}/activities/{a10['id']}", {'duration': 6}, format='json').data
    assert act(c, s, 'A10')['finish'] == date(2026, 1, 10) and act(c, s, 'A20')['start'] == date(2026, 1, 12)
    s = link(c, s, act(c, s, 'A10')['id'], act(c, s, 'A30')['id'], type='SS', lag=2).data
    assert act(c, s, 'A30')['start'] == date(2026, 1, 27)  # constraint still drives
    assert c.post(f"/api/v1/schedules/{s['id']}/activities", {'key': 'A10', 'name': 'dup'}, format='json').data['code'] == 'DUPLICATE_ACTIVITY'
    assert client_for('eng.sky').post(f"/api/v1/schedules/{s['id']}/activities", {'key': 'X', 'name': 'x'}, format='json').status_code == 403
    assert client_for('eng.met').get(f"/api/v1/schedules/{s['id']}").status_code == 404


def test_baseline_revision_impact_actuals_and_gantt(seeded, client_for):
    c, sky, s = setup(client_for)
    pm = client_for('pm.sky')
    s = build(c, s)
    s = c.post(f"/api/v1/schedules/{s['id']}/transitions", {'expectedVersion': s['version'], 'action': 'submit'}, format='json').data
    assert s['status'] == 'in_review'
    assert c.post(f"/api/v1/schedules/{s['id']}/transitions", {'expectedVersion': s['version'], 'action': 'approve'}, format='json').status_code in (403, 409, 422)
    s = pm.post(f"/api/v1/schedules/{s['id']}/transitions", {'expectedVersion': s['version'], 'action': 'approve', 'note': 'Baseline'}, format='json').data
    assert s['status'] == 'approved' and s['isBaseline'] and s['isCurrent']
    base_id = s['id']
    # Actual progress is append-only and never moves backwards.
    p = f'/api/v1/project-schedules/{sky.pk}/progress'
    assert pm.post(p, {'activityKey': 'A10', 'actualStart': '2026-01-05', 'percent': '40'}, format='json').status_code == 201
    assert pm.post(p, {'activityKey': 'A10', 'percent': '20'}, format='json').data['code'] == 'PROGRESS_BACKWARDS'
    assert pm.post(p, {'activityKey': 'A10', 'actualFinish': '2026-01-12', 'percent': '50'}, format='json').status_code == 201
    assert client_for('eng.sky').post(p, {'activityKey': 'A20', 'actualStart': '2026-01-12', 'percent': '10'}, format='json').status_code == 403
    # Revision: cloned plan, actuals copied (not editable), unstarted work pushed past the data date.
    r = c.post(f'/api/v1/project-schedules/{sky.pk}/revisions', {'reason': 'Monsoon delay on pile caps'}, format='json', **key())
    assert r.status_code == 201, r.data
    rev = r.data
    assert rev['revision'] == 1 and act(c, rev, 'A10')['actualFinish'] == date(2026, 1, 12)
    rev = c.patch(f"/api/v1/schedules/{rev['id']}/activities/{act(c, rev, 'A20')['id']}", {'duration': 10}, format='json').data
    imp = c.get(f"/api/v1/schedules/{rev['id']}/impact").data
    m = next(x for x in imp['milestones'] if x['key'] == 'M1')
    assert m['late'] and m['baselineFinish'] == '2026-01-14' and m['shiftVsCurrent'] > 0
    assert 'Shuttering' in imp['crews']
    rev = c.post(f"/api/v1/schedules/{rev['id']}/transitions", {'expectedVersion': rev['version'], 'action': 'submit'}, format='json').data
    rev = pm.post(f"/api/v1/schedules/{rev['id']}/transitions", {'expectedVersion': rev['version'], 'action': 'approve', 'note': 'Agreed'}, format='json').data
    assert rev['isCurrent'] and not rev['isBaseline']
    b = Schedule.objects.get(pk=base_id)
    assert b.is_baseline and not b.is_current and b.status == 'superseded' and b.approved_snapshot['M1']['finish'] == '2026-01-14'
    # Gantt filtered to WBS 1.1 keeps dates and flags the dependency leaving the filter.
    w11 = WbsNode.objects.get(project=sky, code='1.1')
    g = c.get(f"/api/v1/schedules/{rev['id']}/gantt?wbs={w11.pk}").data
    assert [r['key'] for r in g['rows']] == ['A10']
    row = g['rows'][0]
    assert row['baselineFinish'] == '2026-01-09' and row['actualFinish'] == date(2026, 1, 12) and row['start']
    assert {'key': 'A20', 'type': 'FS', 'direction': 'successor'} in row['externalLinks']
    full = c.get(f"/api/v1/schedules/{rev['id']}/gantt").data
    assert {'from': 'A10', 'to': 'A20', 'type': 'FS', 'lag': 0} in full['dependencies']
    assert c.post(f'/api/v1/project-schedules/{sky.pk}/revisions', {'reason': 'x'}, format='json', **key()).status_code == 201
    assert c.post(f'/api/v1/project-schedules/{sky.pk}/revisions', {'reason': 'y'}, format='json', **key()).data['code'] == 'SCHEDULE_OPEN'
