"""Work-task flow: a manager assigns with just a title + person (due defaults to tomorrow 6 pm), the assignee is notified,
starts and completes it, the assigner is told and closes or reopens it; outsiders cannot see it, staff without a lead role
cannot assign, and overdue work produces a reminder."""
from datetime import timedelta

import pytest
from django.utils import timezone

from iam.models import User
from notify.models import Notification
from worktasks.models import WorkTask

pytestmark = pytest.mark.django_db


def _act(c, tid, action, **kw):
    v = c.get(f"/api/v1/work-tasks/{tid}").data["version"]
    return c.post(f"/api/v1/work-tasks/{tid}/act", {"action": action, "expectedVersion": v, **kw}, format="json")


def test_assign_do_check_close_flow(seeded, client_for):
    pm, eng = client_for("pm.sky"), client_for("eng.sky")
    eng_u = User.objects.get(username="eng.sky")
    people = pm.get("/api/v1/work-tasks/people?q=").data["items"]
    assert any(p["id"] == str(eng_u.pk) for p in people)
    r = pm.post("/api/v1/work-tasks", {"title": "Collect cube test reports for P3", "assigneeId": str(eng_u.pk)}, format="json")
    assert r.status_code == 201 and r.data["status"] == "open" and r.data["documentNo"].startswith("TSK/")
    tid = r.data["id"]
    assert WorkTask.objects.get(pk=tid).due_at > timezone.now()  # default due: tomorrow
    assert Notification.objects.filter(user=eng_u, source_key=f"wtask:{tid}:assigned", category="task").exists()
    mine = eng.get("/api/v1/work-tasks?box=mine").data
    assert [t["id"] for t in mine["items"]] == [tid] and mine["items"][0]["can"] == ["start", "progress", "done", "extend", "subtask", "comment"]
    assert _act(pm, tid, "start").status_code == 403  # only the assignee starts
    assert _act(eng, tid, "start").data["status"] == "in_progress"
    done = _act(eng, tid, "done", note="Reports uploaded to QC folder")
    assert done.data["status"] == "done"
    assert Notification.objects.filter(user__username="pm.sky", source_key__startswith=f"wtask:{tid}:done").exists()
    assert _act(pm, tid, "reopen").status_code == 422  # reopening needs a note
    again = _act(pm, tid, "reopen", note="Lot 2 report missing")
    assert again.data["status"] == "in_progress"
    _act(eng, tid, "done", note="Lot 2 added")
    closed = _act(pm, tid, "close")
    assert closed.data["status"] == "closed" and [u["kind"] for u in closed.data["updates"]] == ["assigned", "started", "done", "reopened", "done", "closed"]


def test_visibility_and_who_can_assign(seeded, client_for):
    pm = client_for("pm.sky")
    eng_u = User.objects.get(username="eng.sky")
    tid = pm.post("/api/v1/work-tasks", {"title": "Check shuttering at P4", "assigneeId": str(eng_u.pk), "priority": "high"}, format="json").data["id"]
    assert client_for("buyer").get(f"/api/v1/work-tasks/{tid}").status_code == 404  # not involved
    assert client_for("superadmin").get(f"/api/v1/work-tasks/{tid}").status_code == 200  # admin sees all
    emp = client_for("emp.sky")
    assert emp.post("/api/v1/work-tasks", {"title": "x", "assigneeId": str(eng_u.pk)}, format="json").status_code == 403
    assert emp.get("/api/v1/work-tasks/people").status_code == 403
    vendor = User.objects.get(username="vendor.ganesh")
    assert pm.post("/api/v1/work-tasks", {"title": "x", "assigneeId": str(vendor.pk)}, format="json").status_code == 422  # external party
    # levels: a manager cannot push work upward to management / admins; admins can assign anyone
    boss = User.objects.get(username="mgmt")
    up = pm.post("/api/v1/work-tasks", {"title": "x", "assigneeId": str(boss.pk)}, format="json")
    assert up.status_code == 422 and "level" in str(up.data)
    assert str(boss.pk) not in {p["id"] for p in pm.get("/api/v1/work-tasks/people").data["items"]}
    assert client_for("superadmin").post("/api/v1/work-tasks", {"title": "Review cash plan", "assigneeId": str(boss.pk)}, format="json").status_code == 201
    peer = User.objects.get(username="qa.lead")  # same level is allowed
    assert pm.post("/api/v1/work-tasks", {"title": "Witness pile test", "assigneeId": str(peer.pk)}, format="json").status_code == 201


def test_overdue_reminder_and_reassign(seeded, client_for):
    from notify.services import sync
    pm = client_for("pm.sky")
    eng_u, met = User.objects.get(username="eng.sky"), User.objects.get(username="eng.met")
    tid = pm.post("/api/v1/work-tasks", {"title": "Submit pour card", "assigneeId": str(eng_u.pk),
                                         "dueAt": (timezone.now() - timedelta(hours=3)).isoformat()}, format="json").data["id"]
    sync(eng_u)
    assert Notification.objects.filter(user=eng_u, source_key=f"wtask:{tid}:overdue:0", category="reminder").exists()
    assert pm.get("/api/v1/work-tasks?box=assigned").data["counts"]["overdue"] == 1
    moved = _act(pm, tid, "reassign", assigneeId=str(met.pk), note="Rahul on leave")
    assert moved.data["assignee"]["id"] == str(met.pk) and moved.data["status"] == "open"
    assert client_for("eng.sky").get(f"/api/v1/work-tasks/{tid}").status_code == 404  # no longer involved


def test_checklist_progress_and_board(seeded, client_for):
    pm, eng = client_for("pm.sky"), client_for("eng.sky")
    eng_u = User.objects.get(username="eng.sky")
    r = pm.post("/api/v1/work-tasks", {"title": "Pier P3 pour readiness", "assigneeId": str(eng_u.pk),
                                       "checklist": ["Shuttering checked", " ", "Rebar inspected", "Cube moulds ready"]}, format="json")
    tid = r.data["id"]
    assert r.data["checklist"] == {"done": 0, "total": 3}
    d = eng.get(f"/api/v1/work-tasks/{tid}").data
    assert [i["text"] for i in d["items"]] == ["Shuttering checked", "Rebar inspected", "Cube moulds ready"] and d["canEditItems"]
    first = d["items"][0]["id"]
    d = eng.patch(f"/api/v1/work-tasks/{tid}/items/{first}", {"done": True}, format="json").data
    assert d["items"][0]["done"] and d["items"][0]["doneBy"] and d["checklist"] == {"done": 1, "total": 3}
    d = eng.post(f"/api/v1/work-tasks/{tid}/items", {"texts": ["Pump booked"]}, format="json").data
    assert d["checklist"] == {"done": 1, "total": 4}
    assert eng.delete(f"/api/v1/work-tasks/{tid}/items/{d['items'][-1]['id']}").data["checklist"]["total"] == 3
    assert client_for("vendor.ganesh").patch(f"/api/v1/work-tasks/{tid}/items/{first}", {"done": False}, format="json").status_code in (403, 404)
    lst = eng.get("/api/v1/work-tasks?box=mine&status=board").data
    assert tid in [t["id"] for t in lst["items"]] and "today" in lst["counts"] and lst["items"][0]["checklist"]["total"] >= 0
    # closed task: checklist frozen
    _act(eng, tid, "done"); _act(pm, tid, "close")
    assert eng.patch(f"/api/v1/work-tasks/{tid}/items/{first}", {"done": False}, format="json").status_code == 403


def test_personal_todo_is_private(seeded, client_for):
    eng, pm = client_for("eng.sky"), client_for("pm.sky")
    today = timezone.localdate()
    a = eng.post("/api/v1/todos", {"text": "  Call  RMC plant  ", "dueDate": str(today), "important": True}, format="json")
    assert a.status_code == 201 and a.data["text"] == "Call RMC plant"
    b = eng.post("/api/v1/todos", {"text": "Update DPR photos"}, format="json").data
    assert eng.post("/api/v1/todos", {"text": "  "}, format="json").status_code == 422
    lst = eng.get("/api/v1/todos").data
    assert [i["text"] for i in lst["items"]] == ["Update DPR photos", "Call RMC plant"]  # newest on top
    assert lst["counts"]["open"] == 2 and lst["counts"]["important"] == 1 and lst["counts"]["today"] >= 1
    assert pm.get("/api/v1/todos").data["items"] == []  # private
    assert pm.patch(f"/api/v1/todos/{b['id']}", {"done": True}, format="json").status_code == 404
    d = eng.patch(f"/api/v1/todos/{b['id']}", {"done": True}, format="json").data
    assert d["done"] and d["doneAt"]
    assert eng.get("/api/v1/todos").data["counts"]["done"] == 1
    assert eng.post("/api/v1/todos/clear-done").data["deleted"] == 1
    assert eng.delete(f"/api/v1/todos/{a.data['id']}").status_code == 204
    assert client_for("vendor.ganesh").get("/api/v1/todos").status_code == 403


def test_todo_handed_over_as_task(seeded, client_for):
    pm = client_for("pm.sky")
    eng_u = User.objects.get(username="eng.sky")
    i = pm.post("/api/v1/todos", {"text": "Get bearing test certificate", "important": True}, format="json").data
    r = pm.post(f"/api/v1/todos/{i['id']}/assign", {"assigneeId": str(eng_u.pk)}, format="json")
    assert r.status_code == 201 and r.data["title"] == "Get bearing test certificate" and r.data["priority"] == "high"
    assert pm.get("/api/v1/todos").data["counts"]["open"] == 0
    eng = client_for("eng.sky")
    j = eng.post("/api/v1/todos", {"text": "x"}, format="json").data
    assert eng.post(f"/api/v1/todos/{j['id']}/assign", {"assigneeId": str(eng_u.pk)}, format="json").status_code == 403  # not an assigner
