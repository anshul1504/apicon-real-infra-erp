"""Registers never silently cut a list: offset windows return nextCursor while rows remain."""
import pytest
from rest_framework.test import APIRequestFactory
from rest_framework.request import Request

from core.api.paging import window
from iam.models import User

pytestmark = pytest.mark.django_db


def _req(**params):
    return Request(APIRequestFactory().get('/x', params))


def test_window_pages_through_everything_once(seeded):
    qs = User.objects.order_by('username')
    total = qs.count()
    assert total >= 5
    seen, cursor = [], None
    while True:
        rows, cursor = window(_req(limit=2, **({'cursor': cursor} if cursor else {})), qs)
        seen += [u.pk for u in rows]
        if not cursor: break
    assert seen == list(qs.values_list('pk', flat=True))  # every row, in order, no duplicates


def test_window_clamps_bad_input(seeded):
    qs = User.objects.order_by('username')
    rows, _ = window(_req(limit='abc', cursor='-5'), qs, default=3)
    assert len(rows) == 3
    rows, _ = window(_req(limit=10_000), qs, maximum=4)
    assert len(rows) == 4


def test_customer_payment_register_pages_and_totals_cover_all_rows(client_for):
    c = client_for('accountant')
    full = c.get('/api/v1/customer-payments').data
    one = c.get('/api/v1/customer-payments', {'limit': 1}).data
    assert one['total'] == full['total'] and one['summary'] == full['summary']  # totals never depend on the page
    if full['total'] > 1:
        assert len(one['items']) == 1 and one['nextCursor']
        nxt = c.get('/api/v1/customer-payments', {'limit': 1, 'cursor': one['nextCursor']}).data
        assert nxt['items'][0]['id'] != one['items'][0]['id']
