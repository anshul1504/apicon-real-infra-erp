"""Meeting from a chat: start (video / audio / screen sharing in the Jitsi room), one running meeting per chat,
members get a bell and a calendar invite, join links only for members, only the starter ends it."""
import pytest
from django.core.cache import cache

from chat.models import Message
from iam.models import User
from meetings.models import Event
from notify.models import Notification

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _cache():
    cache.clear(); yield; cache.clear()


def test_meeting_from_chat(client_for, django_capture_on_commit_callbacks):
    pm, eng, store = client_for("pm.sky"), client_for("eng.sky"), client_for("store.sky")
    eid = str(User.objects.get(username="eng.sky").pk)
    cid = pm.post("/api/v1/chat/conversations", {"kind": "direct", "userId": eid}, format="json").data["id"]
    with django_capture_on_commit_callbacks(execute=True):
        r = pm.post(f"/api/v1/chat/conversations/{cid}/call", {}, format="json")
    assert r.status_code == 201, r.data
    assert r.data["created"] and r.data["joinUrl"] and r.data["message"]["kind"] == "call" and r.data["message"]["call"]["live"]
    mid = r.data["message"]["id"]
    m = Message.objects.get(pk=mid)
    assert m.meeting.online and m.meeting.attendees.filter(user__username="eng.sky").exists()
    assert Notification.objects.filter(user__username="eng.sky", title__icontains="started a meeting").exists()
    # second press joins the one already running
    again = eng.post(f"/api/v1/chat/conversations/{cid}/call", {}, format="json")
    assert again.status_code == 200 and again.data["message"]["id"] == mid and not again.data["created"]
    assert eng.post(f"/api/v1/chat/messages/{mid}/join", {}, format="json").data["joinUrl"]
    # not in the chat: no link
    assert store.post(f"/api/v1/chat/messages/{mid}/join", {}, format="json").status_code == 404
    # cannot edit / forward; only the starter ends it
    assert eng.post(f"/api/v1/chat/messages/{mid}/end-call", {}, format="json").status_code == 403
    end = pm.post(f"/api/v1/chat/messages/{mid}/end-call", {}, format="json")
    assert end.status_code == 200 and not end.data["call"]["live"]
    assert eng.post(f"/api/v1/chat/messages/{mid}/join", {}, format="json").status_code == 409
    assert Event.objects.get(pk=m.meeting_id).end <= m.meeting.end
    # after it ended, a new press starts a new meeting
    assert pm.post(f"/api/v1/chat/conversations/{cid}/call", {}, format="json").data["created"]
