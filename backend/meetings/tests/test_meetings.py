"""Calendar and meetings: create with invitees and a Jitsi room, answers, change of time asks again, cancel (all / one day),
repeats, busy times, reminders, work tasks / to-dos on the calendar, .ics, and who can (not) see an event."""
import datetime as dt
from zoneinfo import ZoneInfo

import pytest
from django.core.cache import cache
from django.utils import timezone

from iam.models import User
from meetings import services as svc
from meetings.models import Event
from notify.models import Notification

pytestmark = pytest.mark.django_db
IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture(autouse=True)
def _cache():
    cache.clear(); yield; cache.clear()


def uid(username):
    return str(User.objects.get(username=username).pk)


def at(days, hour, minute=0):
    d = (timezone.now().astimezone(IST) + dt.timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return d


def rng(c, start, end, **kw):
    r = c.get("/api/v1/calendar/events", {"start": start.isoformat(), "end": end.isoformat(), **kw})
    assert r.status_code == 200, r.data
    return r.data["items"]


def make(c, **kw):
    body = {"title": "Pier P3 pour review", "start": at(1, 11).isoformat(), "end": at(1, 12).isoformat(), "attendeeIds": [uid("eng.sky")], "online": True, **kw}
    r = c.post("/api/v1/calendar/events", body, format="json")
    assert r.status_code == 201, r.data
    return r.data


def test_meeting_invite_answer_and_join_link(client_for):
    pm, eng = client_for("pm.sky"), client_for("eng.sky")
    e = make(pm, location="Site office", description="Bring the pour card")
    assert e["isOrganizer"] and e["joinUrl"].startswith("https://meet.jit.si/BridgeLink-") and len(e["attendees"]) == 1
    n = Notification.objects.get(user__username="eng.sky", category="meeting")
    assert "Pier P3 pour review" in n.title and n.link == f"/calendar?e={e['id']}"
    mine = rng(eng, at(0, 0), at(3, 0))
    assert [x["title"] for x in mine if x["kind"] == "event"] == ["Pier P3 pour review"] and mine[0]["mine"] == "pending"
    d = eng.get(f"/api/v1/calendar/events/{e['id']}").data
    assert d["joinUrl"] and "Amit" in d["joinUrl"] and not d["isOrganizer"]  # the joiner's own name is filled in the meeting
    assert eng.post(f"/api/v1/calendar/events/{e['id']}/respond", {"response": "no", "note": "On site at P5"}, format="json").status_code == 200
    assert Notification.objects.filter(user__username="pm.sky", category="meeting", title__contains="can't attend").exists()
    assert rng(eng, at(0, 0), at(3, 0)) == [] or all(x["kind"] != "event" for x in rng(eng, at(0, 0), at(3, 0)))  # declined: hidden
    d = pm.get(f"/api/v1/calendar/events/{e['id']}").data
    assert d["counts"]["no"] == 1 and d["attendees"][0]["note"] == "On site at P5"
    assert pm.post(f"/api/v1/calendar/events/{e['id']}/respond", {"response": "yes"}, format="json").status_code == 422  # organiser
    ics = pm.get(f"/api/v1/calendar/events/{e['id']}/ics")
    assert ics.status_code == 200 and b"BEGIN:VEVENT" in ics.content and b"meet.jit.si" in ics.content


def test_change_time_asks_again_and_only_organiser_edits(client_for):
    pm, eng = client_for("pm.sky"), client_for("eng.sky")
    e = make(pm)
    eng.post(f"/api/v1/calendar/events/{e['id']}/respond", {"response": "yes"}, format="json")
    assert eng.patch(f"/api/v1/calendar/events/{e['id']}", {"title": "x"}, format="json").status_code == 403
    stale = pm.patch(f"/api/v1/calendar/events/{e['id']}", {"title": "x", "expectedVersion": 99}, format="json")
    assert stale.status_code == 409
    r = pm.patch(f"/api/v1/calendar/events/{e['id']}", {"start": at(1, 15).isoformat(), "end": at(1, 16).isoformat(), "expectedVersion": e["version"]}, format="json")
    assert r.status_code == 200 and r.data["attendees"][0]["response"] == "pending"
    assert Notification.objects.filter(user__username="eng.sky", title__startswith="Time changed").exists()
    bad = pm.patch(f"/api/v1/calendar/events/{e['id']}", {"end": at(1, 14).isoformat()}, format="json")
    assert bad.status_code == 422 and "end" in bad.data["fieldErrors"]
    r = pm.patch(f"/api/v1/calendar/events/{e['id']}", {"attendeeIds": []}, format="json")
    assert r.status_code == 200 and r.data["attendees"] == []
    assert Notification.objects.filter(user__username="eng.sky", title__startswith="Removed from").exists()
    assert eng.get(f"/api/v1/calendar/events/{e['id']}").status_code == 404
    assert pm.post(f"/api/v1/calendar/events/{e['id']}/cancel", {}, format="json").status_code == 200
    assert Event.objects.get(pk=e["id"]).cancelled_at and all(x["kind"] != "event" for x in rng(pm, at(0, 0), at(3, 0)))


def test_repeats_and_cancel_one_day(client_for):
    pm, eng = client_for("pm.sky"), client_for("eng.sky")
    monday = at(0, 9) - dt.timedelta(days=at(0, 9).weekday()) + dt.timedelta(days=7)
    e = make(pm, title="Daily progress call", start=monday.isoformat(), end=(monday + dt.timedelta(minutes=30)).isoformat(), repeat="weekdays",
             repeatUntil=(monday + dt.timedelta(days=13)).date().isoformat())
    days = [x for x in rng(pm, monday, monday + dt.timedelta(days=21)) if x["kind"] == "event"]
    assert len(days) == 10 and all(dt.datetime.fromisoformat(str(x["start"]).replace("Z", "+00:00")).astimezone(IST).weekday() < 5 for x in days)
    wed = (monday + dt.timedelta(days=2)).date().isoformat()
    assert pm.post(f"/api/v1/calendar/events/{e['id']}/cancel", {"occurrence": wed}, format="json").status_code == 200
    days = [x for x in rng(eng, monday, monday + dt.timedelta(days=21)) if x["kind"] == "event"]
    assert len(days) == 9 and wed not in [x["occurrence"] for x in days]
    assert Notification.objects.filter(user__username="eng.sky", title__startswith="Cancelled on").exists()
    monthly = Event(start=dt.datetime(2027, 1, 31, 10, tzinfo=IST), end=dt.datetime(2027, 1, 31, 11, tzinfo=IST), repeat="monthly", skip_dates=[])
    starts = [s.date() for s, _ in svc.occurrences(monthly, dt.datetime(2027, 1, 1, tzinfo=IST), dt.datetime(2027, 5, 1, tzinfo=IST))]
    assert starts == [dt.date(2027, 1, 31), dt.date(2027, 2, 28), dt.date(2027, 3, 31), dt.date(2027, 4, 30)]
    bad = pm.post("/api/v1/calendar/events", {"title": "x", "start": at(1, 9).isoformat(), "end": at(3, 9).isoformat(), "repeat": "daily"}, format="json")
    assert bad.status_code == 422


def test_busy_times_reminders_and_tasks_on_calendar(client_for):
    pm, eng = client_for("pm.sky"), client_for("eng.sky")
    e = make(pm, title="Private review", reminder=15)
    b = pm.get("/api/v1/calendar/busy", {"userIds": uid("eng.sky"), "start": at(1, 0).isoformat(), "end": at(2, 0).isoformat()}).data["busy"]
    assert len(b[uid("eng.sky")]) == 1 and "title" not in b[uid("eng.sky")][0]
    assert svc.send_reminders(now=at(1, 10, 30)) == 0  # 30 min before: too early for a 15-min reminder
    assert svc.send_reminders(now=at(1, 10, 50)) == 2  # organiser + invitee, 10 min before
    assert svc.send_reminders(now=at(1, 10, 51)) == 0  # once per occurrence
    n = Notification.objects.get(user__username="eng.sky", title__startswith="Starts")
    assert "Private review" in n.title and n.severity == "warning"
    # my work tasks and dated to-dos show on my calendar
    r = pm.post("/api/v1/work-tasks", {"title": "Submit BBS for P4", "assigneeId": uid("eng.sky"), "dueAt": at(2, 17).isoformat()}, format="json")
    assert r.status_code == 201, r.data
    eng.post("/api/v1/todos", {"text": "Call cement supplier", "dueDate": at(2, 0).date().isoformat()}, format="json")
    items = rng(eng, at(0, 0), at(4, 0))
    kinds = {x["kind"]: x["title"] for x in items}
    assert kinds["task"] == "Submit BBS for P4" and kinds["todo"] == "Call cement supplier" and kinds["event"] == "Private review"
    assert all(x["kind"] == "event" for x in rng(eng, at(0, 0), at(4, 0), tasks="0"))
    assert pm.get("/api/v1/calendar/events", {"start": at(0, 0).isoformat(), "end": at(90, 0).isoformat()}).status_code == 422


def test_meet_now_privacy_and_staff_only(client_for):
    pm, eng, vendor = client_for("pm.sky"), client_for("eng.sky"), client_for("vendor.ganesh")
    r = pm.post("/api/v1/calendar/meet-now", {"attendeeIds": [uid("eng.sky")]}, format="json")
    assert r.status_code == 201 and r.data["joinUrl"] and r.data["online"]
    own = make(eng, attendeeIds=[], title="Dentist", online=False)
    assert pm.get(f"/api/v1/calendar/events/{own['id']}").status_code == 404  # someone else's private event
    assert all(x["title"] != "Dentist" for x in rng(pm, at(0, 0), at(3, 0)))
    assert vendor.get("/api/v1/calendar/events", {"start": at(0, 0).isoformat(), "end": at(3, 0).isoformat()}).status_code == 403
    vid = uid("vendor.ganesh")
    bad = pm.post("/api/v1/calendar/events", {"title": "x", "start": at(1, 9).isoformat(), "attendeeIds": [vid]}, format="json")
    assert bad.status_code == 422 and "attendeeIds" in bad.data["fieldErrors"]
    allday = pm.post("/api/v1/calendar/events", {"title": "Site inspection by NHAI", "start": at(3, 0).date().isoformat(), "end": at(4, 0).date().isoformat(), "allDay": True}, format="json")
    assert allday.status_code == 201
    s = dt.datetime.fromisoformat(str(allday.data["start"]).replace("Z", "+00:00")).astimezone(IST)
    t = dt.datetime.fromisoformat(str(allday.data["end"]).replace("Z", "+00:00")).astimezone(IST)
    assert s.hour == 0 and (t - s).days == 2
    assert {p["name"] for p in pm.get("/api/v1/calendar/people").data["items"]} >= {"Amit Patil"}
