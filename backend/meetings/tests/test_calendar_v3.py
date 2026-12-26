"""CAL-03: minutes of meeting + action items, drag-move fields, holidays and team leave on the calendar, private subscription feed."""
import datetime as dt

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from hr.time_models import Holiday
from notify.models import Notification
from meetings.tests.test_meetings import at, make, rng, uid

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _cache():
    cache.clear(); yield; cache.clear()


def test_minutes_actions_move_and_feed(client_for):
    pm, eng, store = client_for("pm.sky"), client_for("eng.sky"), client_for("store.sky")
    e = make(pm)
    item = next(x for x in rng(pm, at(0, 0), at(3, 0)) if x["kind"] == "event")
    assert item["canMove"] is True and item["version"] == 1
    assert next(x for x in rng(eng, at(0, 0), at(3, 0)) if x["kind"] == "event")["canMove"] is False
    # minutes: people in the meeting write; outsiders cannot see the event at all
    r = eng.post(f"/api/v1/calendar/events/{e['id']}/minutes", {"minutes": "1. Shuttering ok\n2. Pour on Monday", "send": True}, format="json")
    assert r.status_code == 200 and r.data["minutes"].startswith("1. Shuttering") and r.data["minutesBy"]
    assert Notification.objects.filter(user__username="pm.sky", title__startswith="Minutes:").exists()
    assert store.post(f"/api/v1/calendar/events/{e['id']}/minutes", {"minutes": "x"}, format="json").status_code in (403, 404)
    # action item = work task from the meeting
    t = pm.post("/api/v1/work-tasks", {"title": "Arrange pump for Monday pour", "assigneeIds": [uid("eng.sky")], "meetingId": e["id"]}, format="json")
    assert t.status_code == 201, t.data
    d = pm.get(f"/api/v1/calendar/events/{e['id']}").data
    assert [a["title"] for a in d["actions"]] == ["Arrange pump for Monday pour"]
    # private feed
    assert pm.get("/api/v1/calendar/feed").data["active"] is False
    f = pm.post("/api/v1/calendar/feed").data
    tok = f["url"].rsplit("/", 1)[1][:-4]
    anon = APIClient()
    r = anon.get(f"/api/v1/calendar/feed/{tok}.ics")
    assert r.status_code == 200 and b"Pier P3 pour review" in r.content
    assert anon.get("/api/v1/calendar/feed/wrong-token.ics").status_code == 404
    pm.post("/api/v1/calendar/feed")  # new link: the old one stops
    assert anon.get(f"/api/v1/calendar/feed/{tok}.ics").status_code == 404
    pm.delete("/api/v1/calendar/feed")
    assert pm.get("/api/v1/calendar/feed").data["active"] is False


def test_holidays_and_team_leave_on_calendar(client_for):
    pm = client_for("pm.sky")
    from iam.models import RoleAssignment, User
    u = User.objects.get(username="pm.sky")
    ent = RoleAssignment.objects.filter(user=u, is_revoked=False).values_list("entity_id", flat=True).first()
    Holiday.objects.create(org_id=u.org_id, entity_id=ent, date=at(2, 0).date(), name="Republic Day")
    hol = [x for x in rng(pm, at(0, 0), at(5, 0)) if x["kind"] == "holiday"]
    assert [h["title"] for h in hol] == ["Republic Day"]
    assert client_for("eng.sky").get("/api/v1/calendar/events", {"start": at(0, 0).isoformat(), "end": at(5, 0).isoformat()}).status_code == 200
    assert all(x["kind"] != "holiday" for x in rng(pm, at(0, 0), at(5, 0), holidays="0"))
