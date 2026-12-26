"""CH-2: forward, pin, star, message info, files list, project team group, announcement-only group."""
import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile

from chat.models import Conversation, Message
from core.models import Project
from iam.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _cache():
    cache.clear(); yield; cache.clear()


def uid(u): return str(User.objects.get(username=u).pk)


def send(c, cid, body, **kw):
    r = c.post(f"/api/v1/chat/conversations/{cid}/messages", {"body": body, **kw}, format="json" if "file" not in kw else "multipart")
    assert r.status_code == 201, r.data
    return r.data


def test_forward_pin_star_info_files_announce(client_for):
    pm, eng, store = client_for("pm.sky"), client_for("eng.sky"), client_for("store.sky")
    d = pm.post("/api/v1/chat/conversations", {"kind": "direct", "userId": uid("eng.sky")}, format="json").data["id"]
    g = pm.post("/api/v1/chat/conversations", {"kind": "group", "title": "P3 pier", "memberIds": [uid("eng.sky"), uid("store.sky")]}, format="json").data["id"]
    m = send(pm, d, "Cube test result 32 MPa ok")
    f = send(pm, d, "", file=SimpleUploadedFile("mb.pdf", b"%PDF-1.4 test", content_type="application/pdf"))
    # forward into the group: copy is marked forwarded and the file is copied
    r = pm.post(f"/api/v1/chat/messages/{f['id']}/forward", {"conversationIds": [g]}, format="json")
    assert r.status_code == 201 and r.data["items"][0]["forwarded"] and r.data["items"][0]["file"]["name"] == "mb.pdf"
    assert store.get(f"/api/v1/chat/files/{r.data['items'][0]['id']}").status_code == 200
    # someone not in the source chat cannot forward it
    assert store.post(f"/api/v1/chat/messages/{m['id']}/forward", {"conversationIds": [g]}, format="json").status_code == 404
    # message info: who read
    eng.post(f"/api/v1/chat/conversations/{d}/read", {"upto": m["id"]}, format="json")
    info = pm.get(f"/api/v1/chat/messages/{m['id']}/info").data
    assert info["read"] and not info["notRead"]
    assert eng.get(f"/api/v1/chat/messages/{m['id']}/info").status_code == 403
    # star
    assert eng.post(f"/api/v1/chat/messages/{m['id']}/star", {"on": True}, format="json").data["starred"]
    assert [x["id"] for x in eng.get("/api/v1/chat/starred").data["items"]] == [m["id"]]
    assert pm.get("/api/v1/chat/starred").data["items"] == []
    # pin: in a group only admins
    gm = send(eng, g, "Shuttering at 4 pm")
    assert eng.post(f"/api/v1/chat/conversations/{g}/pin", {"messageId": gm["id"]}, format="json").status_code == 403
    p = pm.post(f"/api/v1/chat/conversations/{g}/pin", {"messageId": gm["id"]}, format="json").data
    assert p["pinnedMessage"]["id"] == gm["id"]
    # files list
    assert [x["name"] for x in eng.get(f"/api/v1/chat/conversations/{d}/files").data["items"]] == ["mb.pdf"]
    # announcement group: only admins post
    assert pm.patch(f"/api/v1/chat/conversations/{g}", {"announce": True}, format="json").data["announce"] is True
    r = eng.post(f"/api/v1/chat/conversations/{g}/messages", {"body": "hi"}, format="json")
    assert r.status_code == 403
    send(pm, g, "Holiday on 26 Jan")
    assert eng.patch(f"/api/v1/chat/conversations/{g}", {"announce": False}, format="json").status_code == 403


def test_project_group_adds_people_with_project_access(client_for):
    pm = client_for("pm.sky")
    u = User.objects.get(username="pm.sky")
    from chat.services import project_people
    p = next(x for x in Project.objects.filter(org_id=u.org_id) if project_people(x).filter(pk=u.pk).exists())
    r = pm.post("/api/v1/chat/project-group", {"projectId": str(p.pk)}, format="json")
    assert r.status_code == 201, r.data
    conv = Conversation.objects.get(pk=r.data["id"])
    assert conv.project_id == p.pk and conv.members.filter(user=u).exists()
    again = pm.post("/api/v1/chat/project-group", {"projectId": str(p.pk)}, format="json").data
    assert again["id"] == r.data["id"] and again["added"] == 0
