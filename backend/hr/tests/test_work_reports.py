"""⭐ HR-20 end-of-day work reports: employee writes, reporting manager (supervisor chain) rates, HR sees the year summary; others see nothing."""
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from hr.models import Employee, WorkReport

pytestmark = pytest.mark.django_db
A = '/api/v1/work-reports'


def _setup(client_for):
    from hr.tests.test_hr import aadhaar, employee
    emp = Employee.objects.get(pk=employee(client_for, login='emp.sky')['id'])
    mgr = Employee.objects.get(pk=employee(client_for, first='Manager', login='pm.sky', pan='ABCPM4321G', aadhaar=aadhaar('34567890123'))['id'])
    emp.supervisor = mgr; emp.save(update_fields=['supervisor'])
    return emp


def test_eod_report_submit_review_summary_and_privacy(seeded, client_for):
    emp = _setup(client_for)
    me, mgr, hr, outsider = client_for('emp.sky'), client_for('pm.sky'), client_for('hr.admin'), client_for('store.sky')
    today = timezone.localdate()

    first = me.get(A).data
    assert first['can']['submit'] and not first['todayDone'] and first['me']['manager'] == 'Manager Kumar'
    assert me.post(A, {'workDone': '  '}, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4())).status_code == 422
    assert me.post(A, {'workDone': 'x', 'date': str(today + timedelta(days=1))}, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4())).status_code == 422
    assert me.post(A, {'workDone': 'x', 'date': str(today - timedelta(days=9))}, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4())).status_code == 422
    r = me.post(A, {'workDone': 'Pier P3 shuttering checked; BBS for P4 sent', 'hours': '9'}, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert r.status_code == 201, r.data
    assert r.data['date'] == today and not r.data['late'] and r.data['can']['edit'] and not r.data['can']['review']
    assert me.post(A, {'workDone': 'again'}, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4())).status_code == 409
    late = me.post(A, {'workDone': 'Site visit Karnal', 'date': str(today - timedelta(days=2))}, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert late.status_code == 201 and late.data['late']
    rid = r.data['id']
    e = me.patch(f'{A}/{rid}', {'expectedVersion': r.data['version'], 'blockers': 'Cement short'}, format='json')
    assert e.status_code == 200 and e.data['blockers'] == 'Cement short'

    # manager sees the team report, the outsider does not
    team = mgr.get(A, {'scope': 'team'}).data
    assert {x['id'] for x in team['items']} >= {rid} and team['counts']['pendingReview'] >= 2 and team['can']['team']
    assert outsider.get(f'{A}/{rid}').status_code == 404
    assert not any(x['id'] == rid for x in outsider.get(A, {'scope': 'team'}).data['items'])
    assert me.post(f'{A}/{rid}/review', {'rating': 5, 'expectedVersion': e.data['version']}, format='json').status_code == 403  # not own
    assert mgr.post(f'{A}/{rid}/review', {'rating': 7, 'expectedVersion': e.data['version']}, format='json').status_code == 422
    rv = mgr.post(f'{A}/{rid}/review', {'rating': 4, 'remark': 'Good follow-up', 'expectedVersion': e.data['version']}, format='json')
    assert rv.status_code == 200 and rv.data['status'] == 'reviewed' and rv.data['rating'] == 4
    assert me.patch(f'{A}/{rid}', {'expectedVersion': rv.data['version'], 'hours': '8'}, format='json').status_code == 409  # rated → locked

    # HR summary for appraisal (and CSV); manager sees own team only
    s = hr.get(f'{A}/summary', {'employee': str(emp.pk)}).data['items'][0]
    assert s['submitted'] == 2 and s['onTime'] == 1 and s['rated'] == 1 and s['avgRating'] == 4 and s['remarks'][0]['remark'] == 'Good follow-up'
    assert hr.get(f'{A}/summary', {'export': 'csv'}).status_code == 200
    assert any(x['employee']['id'] == str(emp.pk) for x in mgr.get(f'{A}/summary').data['items'])
    assert outsider.get(f'{A}/summary', {'employee': str(emp.pk)}).status_code == 404
    assert client_for('vendor.western').get(A).status_code == 404
    # management sees everything, read only
    mg = client_for('mgmt')
    assert mg.get(f'{A}/{rid}').status_code == 200 and not mg.get(f'{A}/{rid}').data['can']['review']
    assert mg.post(f'{A}/{rid}/review', {'rating': 3, 'expectedVersion': rv.data['version']}, format='json').status_code == 403
    assert any(x['employee']['id'] == str(emp.pk) for x in mg.get(f'{A}/summary').data['items'])


def test_eod_reminder_once_after_6pm_skips_those_done(seeded, client_for):
    from hr.workreport_api import send_reminders
    from notify.models import Notification
    from notify.services import ist
    emp = _setup(client_for)
    now = timezone.now()
    local = ist(now)
    evening = now + timedelta(hours=(19 - local.hour) % 24)
    if ist(evening).weekday() == 6: evening += timedelta(days=1)
    assert send_reminders(evening) >= 1
    assert Notification.objects.filter(user=emp.user, source_key__startswith=f'eod-remind:{emp.pk}:').count() == 1
    assert send_reminders(evening) == 0
    WorkReport.objects.create(org=emp.org, entity=emp.entity, employee=emp, date=ist(evening + timedelta(days=1)).date(), work_done='done', submitted_by=emp.user)
    nxt = evening + timedelta(days=1)
    if ist(nxt).weekday() != 6:
        send_reminders(nxt)
        assert not Notification.objects.filter(user=emp.user, source_key=f'eod-remind:{emp.pk}:{ist(nxt).date()}').exists()
