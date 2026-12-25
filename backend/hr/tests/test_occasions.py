"""HR-19 birthdays & work anniversaries on the calendar + greeting mail from HR; meetings start without sign-in on JaaS."""
import datetime as dt
from zoneinfo import ZoneInfo

import jwt
import pytest
from django.core import mail
from django.core.cache import cache
from django.utils import timezone

from hr import occasions
from hr.tests.test_hr import employee

pytestmark = pytest.mark.django_db
IST = ZoneInfo('Asia/Kolkata')


@pytest.fixture(autouse=True)
def _cache():
    cache.clear(); yield; cache.clear()


def test_birthday_and_anniversary_on_calendar_and_greeted_once(client_for, monkeypatch):
    monkeypatch.setattr('notify.services.mailable_address', lambda a: bool(a) and '@' in a)  # test domains are normally never mailed
    today = timezone.now().astimezone(IST).date()
    doj = occasions._on(today, today.year - 3)
    e = employee(client_for, first='Meena', dateOfBirth=str(occasions._on(today, 1992)), dateOfJoining=str(doj), personalEmail='meena.k@example.com')
    start = dt.datetime.combine(today, dt.time(0), IST)
    items = client_for('pm.sky').get('/api/v1/calendar/events', {'start': start.isoformat(), 'end': (start + dt.timedelta(days=1)).isoformat()}).data['items']
    occ = {i['occasion']: i for i in items if i['kind'] == 'occasion' and 'Meena' in i['title']}
    assert set(occ) == {'birthday', 'anniversary'} and occ['birthday']['allDay'] and '3 years' in occ['anniversary']['title']
    assert '1992' not in str(occ)  # birth year / age never shown
    mail.outbox.clear()
    early = dt.datetime.combine(today, dt.time(7), IST)
    assert occasions.send_due(early) == 0  # before 9 am nothing goes
    ten = dt.datetime.combine(today, dt.time(10), IST)
    assert occasions.send_due(ten) >= 2
    mine = [m for m in mail.outbox if m.to == ['meena.k@example.com']]
    assert {m.subject.split(',')[0] for m in mine} == {'Happy Birthday', 'Happy 3rd work anniversary'} and all('HR' in m.from_email for m in mine)
    assert occasions.send_due(ten) == 0  # once a day
    assert e['status'] == 'active'


def test_jaas_staff_moderator_and_guest_share_link(settings, client_for):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    settings.JAAS_APP_ID, settings.JAAS_KEY_ID = 'vpaas-magic-cookie-test', 'vpaas-magic-cookie-test/k1'
    settings.JAAS_PRIVATE_KEY = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode().replace('\n', '\\n')
    pm = client_for('pm.sky')
    start = timezone.now() + dt.timedelta(hours=1)
    e = pm.post('/api/v1/calendar/events', {'title': 'Girder launch review', 'start': start.isoformat(), 'end': (start + dt.timedelta(hours=1)).isoformat(),
                                            'attendeeIds': [], 'online': True}, format='json').data
    assert e['joinUrl'].startswith('https://8x8.vc/vpaas-magic-cookie-test/BridgeLink-')
    pub = k.public_key()
    tok = lambda url: jwt.decode(url.split('jwt=')[1].split('#')[0], pub, algorithms=['RS256'], audience='jitsi')
    assert tok(e['joinUrl'])['context']['user']['moderator'] == 'true'
    assert tok(e['shareUrl'])['context']['user']['moderator'] == 'false' and e['shareUrl'] != e['joinUrl'].split('#')[0]
