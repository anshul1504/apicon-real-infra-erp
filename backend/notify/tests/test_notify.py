"""Notification centre, email reminders / digest preferences, global record search and approval history."""
import datetime as dt

import pytest
from django.core import mail
from django.utils import timezone

from iam.models import User
from notify import services
from notify.models import Notification, Preference
from workflow import engine

pytestmark = pytest.mark.django_db


@pytest.fixture
def pending(client_for):
    """eng.sky raises + submits a material request, so pm.sky has a real pending approval task."""
    from procurement.tests.test_material_request import _create, _t
    eng = client_for('eng.sky')
    mr = _create(eng, key='notify-mr').data
    assert _t(eng, mr['id'], 'submit', mr['version']).status_code == 200
    return User.objects.get(username='pm.sky')


def _approver_with_task(u):
    assert engine.inbox(u), 'pm.sky should have the submitted MR waiting'
    return u


def test_sync_creates_approval_once_and_resolves_when_decided(client_for, pending):
    u = _approver_with_task(pending)
    first = services.sync(u)
    assert first >= 1 and services.sync(u) == 0  # idempotent per (user, source)
    task, _doc = next((t, d) for t, d in engine.inbox(u) if t.instance.resource == 'material_request')
    n = Notification.objects.get(user=u, source_key=f'task:{task.pk}')
    assert n.category == 'approval' and n.link.startswith('/') and not n.resolved_at
    r = client_for(u.username).get('/api/v1/notifications?tab=approval').data
    assert any(i['id'] == str(n.id) for i in r['items']) and r['unread'] >= 1
    # decided elsewhere -> resolved (kept for history, gone from the approval tab)
    task.status = 'approved'; task.save(update_fields=['status'])
    services.sync(u)
    n.refresh_from_db(); assert n.resolved_at
    assert all(i['id'] != str(n.id) for i in client_for(u.username).get('/api/v1/notifications?tab=approval').data['items'])


def test_reminders_follow_the_users_interval(pending):
    u = _approver_with_task(pending)
    task, _ = next((t, d) for t, d in engine.inbox(u) if t.instance.resource == 'material_request')
    inst = task.instance
    inst.submitted_at = timezone.now() - dt.timedelta(hours=9); inst.save(update_fields=['submitted_at'])
    p = services.prefs(u); p.reminder_every_hours = 4; p.save()
    services.sync(u)
    assert Notification.objects.filter(user=u, source_key=f'remind:{task.pk}:2', category='reminder').exists()  # 9 h / 4 h -> 2nd reminder
    p.reminder_every_hours = 12; p.save()
    services.sync(u)
    assert not Notification.objects.filter(user=u, source_key__startswith=f'remind:{task.pk}:0').exists()


def test_email_respects_preferences_quiet_hours_and_demo_domains(pending):
    u = _approver_with_task(pending)
    u.email = 'approver@apicon-real.in'; u.save(update_fields=['email'])
    services.sync(u)
    p = services.prefs(u); p.quiet_start = p.quiet_end = None; p.save()
    mail.outbox = []
    assert services.deliver(u) == 1 and len(mail.outbox) == 1
    assert '[BridgeLink]' in mail.outbox[0].subject and mail.outbox[0].alternatives
    assert services.deliver(u) == 0  # already emailed
    # quiet hours: nothing is sent
    Notification.objects.filter(user=u).update(emailed_at=None)
    now = timezone.localtime()
    p.quiet_start = (now - dt.timedelta(hours=1)).time(); p.quiet_end = (now + dt.timedelta(hours=1)).time(); p.save()
    assert services.deliver(u) == 0
    # approvals switched off: approval items are not mailed
    p.quiet_start = p.quiet_end = None; p.email_approvals = p.email_reminders = p.email_alerts = False; p.save()
    assert services.deliver(u) == 0
    # demo / reserved domains are never mailed
    p.email_approvals = True; p.save(); u.email = 'someone@apicon.demo'; u.save(update_fields=['email'])
    assert not services.mailable(u) and services.deliver(u) == 0


def test_daily_digest_once_per_day_at_chosen_time(pending):
    u = _approver_with_task(pending)
    u.email = 'approver@apicon-real.in'; u.save(update_fields=['email'])
    services.sync(u)
    p = services.prefs(u); p.digest_time = dt.time(0, 0); p.digest_days = '0123456'; p.quiet_start = p.quiet_end = None; p.save()
    mail.outbox = []
    assert services.digest(u) == 1 and 'Daily summary' in mail.outbox[0].subject
    assert services.digest(u) == 0  # once a day
    p.refresh_from_db(); assert p.last_digest_on == timezone.localdate()
    p.last_digest_on = None; p.digest_days = ''; p.save()
    assert services.digest(u) == 0  # not a chosen day


def test_preferences_api_validates_and_audits(client_for):
    c = client_for('eng.sky')
    d = c.get('/api/v1/notifications/preferences').data
    assert d['reminderEveryHours'] == 8 and d['digestTime'] == '09:00' and 4 in d['reminderChoices']
    body = {**{k: d[k] for k in ('emailEnabled', 'emailApprovals', 'emailReminders', 'emailAlerts', 'emailDigest')}, 'reminderEveryHours': 4, 'digestTime': '18:30', 'digestDays': '420', 'quietStart': '22:00', 'quietEnd': '06:30'}
    r = c.put('/api/v1/notifications/preferences', body, format='json')
    assert r.status_code == 200 and r.data['digestDays'] == '024' and r.data['quietEnd'] == '06:30'
    assert c.put('/api/v1/notifications/preferences', {**body, 'reminderEveryHours': 5}, format='json').status_code in (400, 422)
    assert c.put('/api/v1/notifications/preferences', {**body, 'digestDays': '99'}, format='json').status_code in (400, 422)
    assert c.put('/api/v1/notifications/preferences', {**body, 'quietEnd': None}, format='json').status_code in (400, 422)
    assert Preference.objects.get(user__username='eng.sky').reminder_every_hours == 4


def test_read_all_and_user_isolation(client_for, pending):
    u = _approver_with_task(pending)
    services.sync(u)
    other = User.objects.exclude(pk=u.pk).filter(is_active=True).first()
    n = Notification.objects.filter(user=u).first()
    assert client_for(other.username).post('/api/v1/notifications/read', {'ids': [str(n.id)]}, format='json').data['updated'] == 0  # never someone else's
    c = client_for(u.username)
    assert c.post('/api/v1/notifications/read', {'all': True}, format='json').data['updated'] >= 1
    assert c.get('/api/v1/notifications?tab=unread').data['unread'] == 0
    assert c.post('/api/v1/notifications/read', {}, format='json').status_code in (400, 422)


def test_global_search_is_scoped(client_for, pending):
    from procurement.models import MaterialRequest
    mr = MaterialRequest.objects.exclude(document_no='').exclude(document_no__isnull=True).latest('updated_at')
    sup = client_for('superadmin').get('/api/v1/search', {'q': mr.document_no}).data
    assert sup['items'][0]['documentNo'] == mr.document_no and sup['items'][0]['link'].endswith(str(mr.pk))
    hits = client_for('hr.admin').get('/api/v1/search', {'q': mr.document_no}).data['items']
    assert all(h['resource'] != 'material_request' for h in hits)  # HR has no material-request view
    assert client_for('eng.sky').get('/api/v1/search', {'q': 'x'}).status_code in (400, 422)


def test_approval_history_submitted_and_decided(client_for):
    for kind in ('submitted', 'decided'):
        r = client_for('superadmin').get('/api/v1/me/approvals/history', {'kind': kind})
        assert r.status_code == 200 and isinstance(r.data['items'], list)
        for row in r.data['items'][:5]:
            assert row['link'].startswith('/') and row['register']
    assert client_for('eng.sky').get('/api/v1/me/approvals/history', {'kind': 'all'}).status_code in (400, 422)
