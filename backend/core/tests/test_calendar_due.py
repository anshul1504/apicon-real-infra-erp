"""⭐ CAL-02 due / expiry dates on the calendar, scoped by role: accounts see filings, management sees all, employees and vendors see none."""
from datetime import timedelta

import pytest
from django.utils import timezone

pytestmark = pytest.mark.django_db


def _due(client):
    s, e = (timezone.now() - timedelta(days=5)).isoformat(), (timezone.now() + timedelta(days=55)).isoformat()
    r = client.get('/api/v1/calendar/events', {'start': s, 'end': e})
    return [i for i in r.data['items'] if i['kind'] == 'due'] if r.status_code == 200 else []


def test_due_dates_follow_role_scope(seeded, client_for):
    from iam.models import User
    from core.calendar_due import items
    today = timezone.localdate()
    acc = _due(client_for('accounts'))
    assert any(i['label'] == 'Statutory filing' for i in acc) and all(i['link'].startswith('/') for i in acc)
    mg = {i['label'] for i in items(User.objects.get(username='mgmt'), today - timedelta(days=5), today + timedelta(days=55))}
    assert {'Statutory filing'} <= mg
    assert _due(client_for('emp.sky')) == []
    assert items(User.objects.get(username='vendor.western'), today, today + timedelta(days=60)) == []
    store = {i['label'] for i in items(User.objects.get(username='store.sky'), today - timedelta(days=5), today + timedelta(days=55))}
    assert 'Statutory filing' not in store and 'BG / EMD expiry' not in store and 'Licence / document expiry' not in store
