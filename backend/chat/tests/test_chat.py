"""Team chat: direct and group chats between staff, the change feed the browser polls, read ticks, replies, reactions, edit and
delete for everyone, files, mentions and bell notifications, and who can (not) see a chat."""
import io

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from chat.models import Message
from iam.models import User
from notify.models import Notification

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _cache():
    cache.clear()
    yield
    cache.clear()


def uid(username):
    return str(User.objects.get(username=username).pk)


def send(c, cid, body, **kw):
    r = c.post(f"/api/v1/chat/conversations/{cid}/messages", {"body": body, **kw}, format="json")
    assert r.status_code == 201, r.data
    return r.data


def test_direct_chat_feed_reads_and_unread(client_for):
    pm, eng = client_for("pm.sky"), client_for("eng.sky")
    r = pm.post("/api/v1/chat/conversations", {"kind": "direct", "userId": uid("eng.sky")}, format="json")
    assert r.status_code == 201 and r.data["kind"] == "direct" and r.data["title"]
    cid = r.data["id"]
    again = eng.post("/api/v1/chat/conversations", {"kind": "direct", "userId": uid("pm.sky")}, format="json").data
    assert again["id"] == cid  # one chat per pair, whoever opens it
    start = eng.get("/api/v1/chat/updates").data["cursor"]
    m = send(pm, cid, "Pier P3 shuttering check at 4 pm?", clientId="11111111-1111-1111-1111-111111111111")
    dup = send(pm, cid, "Pier P3 shuttering check at 4 pm?", clientId="11111111-1111-1111-1111-111111111111")
    assert dup["id"] == m["id"] and Message.objects.filter(conversation_id=cid, kind="text").count() == 1  # retried send posts once
    feed = eng.get("/api/v1/chat/updates", {"since": start, "open": cid}).data
    assert [x["id"] for x in feed["messages"]] == [m["id"]] and feed["unread"] == 1
    assert feed["conversations"][0]["unread"] == 1 and feed["conversations"][0]["lastMessage"]["text"].startswith("Pier P3")
    assert eng.get("/api/v1/chat/unread").data["total"] == 1
    assert eng.post(f"/api/v1/chat/conversations/{cid}/read", {"upto": m["id"]}, format="json").status_code == 200
    assert eng.get("/api/v1/chat/unread").data["total"] == 0
    pm_feed = pm.get("/api/v1/chat/updates", {"since": feed["cursor"]}).data
    assert pm_feed["reads"][cid][uid("eng.sky")] == int(m["id"])  # blue ticks for the sender
    reply = send(eng, cid, "Haan, 4 baje", replyTo=m["id"])
    assert reply["replyTo"]["id"] == m["id"] and reply["replyTo"]["text"].startswith("Pier P3")
    hist = pm.get(f"/api/v1/chat/conversations/{cid}/messages").data
    assert [x["body"] for x in hist["items"]] == ["Pier P3 shuttering check at 4 pm?", "Haan, 4 baje"] and hist["hasMore"] is False
    eng.post(f"/api/v1/chat/conversations/{cid}/typing")
    assert pm.get("/api/v1/chat/updates", {"since": 0, "open": cid}).data["typing"]


def test_group_members_admin_rules_and_history(client_for):
    pm, eng, store = client_for("pm.sky"), client_for("eng.sky"), client_for("store.sky")
    g = pm.post("/api/v1/chat/conversations", {"kind": "group", "title": "  SKY  site team ", "memberIds": [uid("eng.sky")]}, format="json").data
    gid = g["id"]
    assert g["title"] == "SKY site team" and g["canManage"] and g["memberCount"] == 2
    send(pm, gid, "Concrete pour tomorrow 7 am")
    assert eng.post(f"/api/v1/chat/conversations/{gid}/members", {"userIds": [uid("store.sky")]}, format="json").status_code == 403  # not admin
    pm.post(f"/api/v1/chat/conversations/{gid}/members", {"userIds": [uid("store.sky")]}, format="json")
    seen = [x["body"] for x in store.get(f"/api/v1/chat/conversations/{gid}/messages").data["items"]]
    assert "Concrete pour tomorrow 7 am" not in seen and any("added" in b for b in seen)  # no history from before joining
    assert store.get("/api/v1/chat/search", {"q": "concrete pour"}).data["items"] == []
    assert pm.get("/api/v1/chat/search", {"q": "concrete pour"}).data["items"][0]["conversationTitle"] == "SKY site team"
    r = pm.patch(f"/api/v1/chat/conversations/{gid}", {"title": "SKY bridge team"}, format="json")
    assert r.data["title"] == "SKY bridge team"
    assert eng.patch(f"/api/v1/chat/conversations/{gid}", {"title": "x"}, format="json").status_code == 403
    assert eng.patch(f"/api/v1/chat/conversations/{gid}", {"pinned": True, "muted": True}, format="json").data["pinned"] is True
    pm.post(f"/api/v1/chat/conversations/{gid}/members/{uid('store.sky')}", {"action": "remove"}, format="json")
    assert store.get(f"/api/v1/chat/conversations/{gid}/messages").status_code == 404
    feed = store.get("/api/v1/chat/updates", {"since": 0}).data
    assert gid in feed["removed"]
    pm.post(f"/api/v1/chat/conversations/{gid}/leave")  # the only admin leaves: the longest-standing member takes over
    assert eng.get(f"/api/v1/chat/conversations/{gid}").data["canManage"] is True


def test_edit_delete_react_and_mentions(client_for, django_capture_on_commit_callbacks):
    pm, eng = client_for("pm.sky"), client_for("eng.sky")
    gid = pm.post("/api/v1/chat/conversations", {"kind": "group", "title": "QC", "memberIds": [uid("eng.sky")]}, format="json").data["id"]
    eng_name = User.objects.get(username="eng.sky").get_full_name()
    with django_capture_on_commit_callbacks(execute=True):
        m = send(pm, gid, f"@{eng_name} please upload cube results")
    assert m["mentions"] == [uid("eng.sky")]
    assert Notification.objects.filter(user__username="eng.sky", category="chat").exists()  # mentioned and not in chat right now
    assert eng.patch(f"/api/v1/chat/messages/{m['id']}", {"body": "hack"}, format="json").status_code == 404  # only the sender edits
    e = pm.patch(f"/api/v1/chat/messages/{m['id']}", {"body": "Please upload cube results"}, format="json").data
    assert e["editedAt"] and e["body"] == "Please upload cube results" and e["mentions"] == []
    r = eng.post(f"/api/v1/chat/messages/{m['id']}/react", {"emoji": "👍"}, format="json").data
    assert r["reactions"] == [{"emoji": "👍", "count": 1, "mine": True, "names": [eng_name]}]
    assert eng.post(f"/api/v1/chat/messages/{m['id']}/react", {"emoji": "👍"}, format="json").data["reactions"] == []  # tap again = remove
    assert eng.post(f"/api/v1/chat/messages/{m['id']}/react", {"emoji": "🔥"}, format="json").status_code == 422
    d = pm.delete(f"/api/v1/chat/messages/{m['id']}").data
    assert d["deleted"] and d["body"] == "" and d["file"] is None
    assert eng.get(f"/api/v1/chat/conversations/{gid}/messages").data["items"][-1]["deleted"] is True


def test_files_photo_inline_and_unsafe_refused(client_for):
    pm, eng, outsider = client_for("pm.sky"), client_for("eng.sky"), client_for("store.sky")
    cid = pm.post("/api/v1/chat/conversations", {"kind": "direct", "userId": uid("eng.sky")}, format="json").data["id"]
    buf = io.BytesIO(); Image.new("RGB", (40, 30), "#465AA3").save(buf, "PNG")
    up = SimpleUploadedFile("pier-p3.png", buf.getvalue(), content_type="image/png")
    m = pm.post(f"/api/v1/chat/conversations/{cid}/messages", {"file": up, "body": "Rebar photo"}, format="multipart").data
    assert m["kind"] == "file" and m["file"]["image"] and m["file"]["name"] == "pier-p3.png"
    r = eng.get(f"/api/v1/chat/files/{m['id']}", {"inline": "1"})
    assert r.status_code == 200 and r["Content-Type"] == "image/png" and "inline" in r["Content-Disposition"]
    assert outsider.get(f"/api/v1/chat/files/{m['id']}").status_code == 404
    csv = SimpleUploadedFile("bbs.csv", b"bar,dia,len\nB1,16,6000\n", content_type="text/csv")
    assert pm.post(f"/api/v1/chat/conversations/{cid}/messages", {"file": csv}, format="multipart").status_code == 201
    exe = SimpleUploadedFile("setup.exe", b"MZ\x90\x00binary", content_type="application/octet-stream")
    assert pm.post(f"/api/v1/chat/conversations/{cid}/messages", {"file": exe}, format="multipart").status_code == 422
    fake = SimpleUploadedFile("report.docx", b"not a zip", content_type="application/octet-stream")
    assert pm.post(f"/api/v1/chat/conversations/{cid}/messages", {"file": fake}, format="multipart").status_code == 422


def test_privacy_and_external_users(client_for):
    pm, store, vendor = client_for("pm.sky"), client_for("store.sky"), client_for("vendor.ganesh")
    cid = pm.post("/api/v1/chat/conversations", {"kind": "direct", "userId": uid("eng.sky")}, format="json").data["id"]
    send(pm, cid, "private")
    assert store.get(f"/api/v1/chat/conversations/{cid}").status_code == 404
    assert store.get(f"/api/v1/chat/conversations/{cid}/messages").status_code == 404
    assert store.post(f"/api/v1/chat/conversations/{cid}/messages", {"body": "x"}, format="json").status_code == 404
    assert all(i["id"] != cid for i in store.get("/api/v1/chat/conversations").data["items"])
    assert vendor.get("/api/v1/chat/conversations").status_code == 403
    assert pm.post("/api/v1/chat/conversations", {"kind": "direct", "userId": uid("vendor.ganesh")}, format="json").status_code == 422
    people = pm.get("/api/v1/chat/people", {"q": ""}).data["items"]
    assert all(p["id"] != uid("vendor.ganesh") for p in people) and all(p["id"] != uid("pm.sky") for p in people)


def test_voice_message(client_for):
    pm, eng = client_for("pm.sky"), client_for("eng.sky")
    cid = pm.post("/api/v1/chat/conversations", {"kind": "direct", "userId": uid("eng.sky")}, format="json").data["id"]
    webm = SimpleUploadedFile("voice.webm", b"\x1aE\xdf\xa3" + b"\x00" * 400, content_type="audio/webm")
    m = pm.post(f"/api/v1/chat/conversations/{cid}/messages", {"file": webm, "voice": "1", "duration": "12.4"}, format="multipart").data
    assert m["kind"] == "voice" and m["file"]["voice"] and m["file"]["duration"] == 12 and m["file"]["type"] == "audio/webm"
    r = eng.get(f"/api/v1/chat/files/{m['id']}", {"inline": "1"})
    assert r.status_code == 200 and r["Content-Type"] == "audio/webm" and "inline" in r["Content-Disposition"]
    conv = [c for c in eng.get("/api/v1/chat/conversations").data["items"] if c["id"] == cid][0]
    assert conv["lastMessage"]["text"].startswith("🎤 Voice message (0:12)")
    m4a = SimpleUploadedFile("v.m4a", b"\x00\x00\x00\x20ftypM4A " + b"\x00" * 300, content_type="audio/mp4")
    assert pm.post(f"/api/v1/chat/conversations/{cid}/messages", {"file": m4a, "voice": "1", "duration": "3"}, format="multipart").data["file"]["type"] == "audio/mp4"
    junk = SimpleUploadedFile("v.webm", b"MZ\x90\x00 not audio", content_type="audio/webm")
    assert pm.post(f"/api/v1/chat/conversations/{cid}/messages", {"file": junk, "voice": "1", "duration": "3"}, format="multipart").status_code == 422
    long = SimpleUploadedFile("v.webm", b"\x1aE\xdf\xa3" + b"\x00" * 40, content_type="audio/webm")
    assert pm.post(f"/api/v1/chat/conversations/{cid}/messages", {"file": long, "voice": "1", "duration": "301"}, format="multipart").status_code == 422
