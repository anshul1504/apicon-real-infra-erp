"""WT-2: Indian-office task flow — many assignees at once, daily % update, extension asked & approved (target moves,
first date kept), sub-tasks roll up and block Done, proof needed before Done, watchers hear, team box for the
reporting manager, repeating duty skips Sunday, escalation after 2 / 5 days, dashboard and appraisal numbers."""
import datetime as dt
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from iam.models import User
from notify.models import Notification
from worktasks.models import TaskExtension, TaskRecurrence, WorkTask

pytestmark = pytest.mark.django_db


def _act(c, tid, action, **kw):
    v = c.get(f"/api/v1/work-tasks/{tid}").data["version"]
    return c.post(f"/api/v1/work-tasks/{tid}/act", {"action": action, "expectedVersion": v, **kw}, format="json")


def _png():
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(b, "PNG")
    return SimpleUploadedFile("proof.png", b.getvalue(), content_type="image/png")


def test_progress_extension_subtasks_proof_watchers(seeded, client_for):
    pm, eng = client_for("pm.sky"), client_for("eng.sky")
    eng_u, met, boss = User.objects.get(username="eng.sky"), User.objects.get(username="eng.met"), User.objects.get(username="mgmt")
    # one go, two people, one watcher (management can watch even though PM cannot assign upward)
    watch = pm.get("/api/v1/work-tasks/people?for=watch").data["items"]
    assert str(boss.pk) in {p["id"] for p in watch}
    r = pm.post("/api/v1/work-tasks", {"title": "Submit RA bill 7 to NHAI PIU", "assigneeIds": [str(eng_u.pk), str(met.pk)], "category": "billing",
                                       "proofRequired": True, "watcherIds": [str(boss.pk)], "checklist": ["MB signed", "Covering letter"]}, format="json")
    assert r.status_code == 201 and r.data["created"] == 2 and r.data["grouped"] and r.data["category"] == "billing"
    tid = WorkTask.objects.get(assignee=eng_u, title__startswith="Submit RA").pk
    assert Notification.objects.filter(user=boss, source_key=f"wtask:{tid}:watch:{boss.pk}").exists() is False  # watchers added at create are quiet
    assert client_for("mgmt").get(f"/api/v1/work-tasks/{tid}").status_code == 200
    # daily update: needs a note, moves status, tells assigner + watcher
    assert _act(eng, tid, "progress", progress=40).status_code == 422
    p = _act(eng, tid, "progress", progress=40, note="MB checked by AE")
    assert p.data["status"] == "in_progress" and p.data["progress"] == 40
    assert Notification.objects.filter(user=boss, source_key__startswith=f"wtask:{tid}:p:").exists()
    # more time: reason + later date; assigner approves → due moves, first date kept
    first = WorkTask.objects.get(pk=tid).due_at
    new = (first + timedelta(days=3)).isoformat()
    assert _act(eng, tid, "extend", dueAt=new).status_code == 422
    assert _act(eng, tid, "extend", dueAt=new, note="AE on tour till Friday").status_code == 200
    assert "extend" not in eng.get(f"/api/v1/work-tasks/{tid}").data["can"]  # one pending ask at a time
    assert pm.get("/api/v1/work-tasks?box=assigned&status=extension").data["items"][0]["id"] == str(tid)
    ok = _act(pm, tid, "approve_extension")
    assert ok.data["extensions"][0]["status"] == "approved" and ok.data["dueAt"] > first and ok.data["originalDueAt"] == first
    # sub-task to self; parent cannot be done while it is open; parent progress rolls up
    sub = eng.post("/api/v1/work-tasks", {"title": "Get covering letter signed", "assigneeId": str(eng_u.pk), "parentId": str(tid)}, format="json")
    assert sub.status_code == 201 and sub.data["parentId"] == str(tid)
    assert eng.post("/api/v1/work-tasks", {"title": "x", "assigneeId": str(eng_u.pk), "parentId": sub.data["id"]}, format="json").status_code == 422
    blocked = _act(eng, tid, "done")
    assert blocked.status_code == 422 and blocked.data["code"] == "SUBTASKS_OPEN"
    _act(eng, sub.data["id"], "done")
    assert WorkTask.objects.get(pk=tid).progress == 100
    # proof required before Done; assignee uploads a photo on the task
    nop = _act(eng, tid, "done")
    assert nop.status_code == 422 and nop.data["code"] == "PROOF_REQUIRED"
    t = WorkTask.objects.get(pk=tid)
    import uuid
    up = eng.post("/api/v1/files/uploads", {"file": _png(), "operationId": str(uuid.uuid4()), "entityId": str(t.entity_id), "ownerType": "worktasks.worktask",
                                            "ownerId": str(tid), "docType": "photo"}, format="multipart")
    assert up.status_code == 201, up.data
    assert eng.post(f"/api/v1/files/{up.data['id']}/complete", {"checksum": up.data["checksum"], "expectedVersion": up.data["version"]}, format="json").status_code == 200
    assert client_for("buyer").get(f"/api/v1/files?ownerType=worktasks.worktask&ownerId={tid}").status_code == 404
    done = _act(eng, tid, "done", note="Submitted, receipt attached")
    assert done.data["status"] == "done" and done.data["proofCount"] == 1
    assert Notification.objects.filter(user=boss, source_key__startswith=f"wtask:{tid}:done").exists()


def test_team_box_escalation_recurring_dashboard_appraisal(seeded, client_for):
    from hr.models import Employee
    from worktasks.automation import dashboard, escalate_overdue, person_summary, spawn_recurring
    pm, pm_u = client_for("pm.sky"), User.objects.get(username="pm.sky")
    eng_u = User.objects.get(username="eng.sky")
    qa = User.objects.get(username="qa.lead")
    ent = WorkTask._meta.get_field("entity").related_model.objects.filter(org_id=pm_u.org_id).order_by("code").first()
    mk = lambda u, code, sup=None: Employee.objects.update_or_create(user=u, defaults=dict(org_id=u.org_id, entity=ent, code=code, first_name=u.username,
                                                                    designation="Engineer", date_of_joining=dt.date(2024, 1, 1), status="active", supervisor=sup, created_by=pm_u, updated_by=pm_u))[0]
    boss_e = mk(qa, "WT-QA")
    mk(eng_u, "WT-ENG", boss_e)
    # pm gives work to eng; eng's reporting manager (qa.lead) sees it in Team
    tid = pm.post("/api/v1/work-tasks", {"title": "Bearing replacement plan", "assigneeId": str(eng_u.pk),
                                         "dueAt": (timezone.now() - timedelta(days=6)).isoformat()}, format="json").data["id"]
    team = client_for("qa.lead").get("/api/v1/work-tasks?box=team").data
    assert [t["id"] for t in team["items"]] == [tid] and team["hasTeam"]
    # 6 days late → level 2 straight to the reporting manager; re-run makes nothing new
    assert escalate_overdue() == 1 and escalate_overdue() == 0
    assert Notification.objects.filter(user=qa, source_key=f"wtask:{tid}:esc:2").exists()
    assert WorkTask.objects.get(pk=tid).escalated_level == 2
    # repeating duty: weekly on Sunday → moved to Saturday; spawned once per due date
    r = pm.post("/api/v1/work-tasks/recurring", {"title": "Weekly site safety walk", "assigneeIds": [str(eng_u.pk)], "freq": "weekly", "weekday": 6,
                                                 "leadDays": 6, "category": "safety", "checklist": ["Barricading", "PPE"]}, format="json")
    assert r.status_code == 201, r.data
    rec = TaskRecurrence.objects.get(pk=r.data["id"])
    assert rec.next_due.weekday() == 6
    assert spawn_recurring() >= 1 and spawn_recurring() == 0
    made = WorkTask.objects.filter(recurrence=rec).first()
    from notify.services import ist
    assert ist(made.due_at).weekday() == 5 and made.items.count() == 2 and made.category == "safety"
    # template fills title / checklist
    tpl = pm.post("/api/v1/work-tasks/templates", {"name": "Forest NOC follow-up", "category": "govt_liaison", "days": 3, "checklist": ["Visit DFO office", "Collect letter"]}, format="json")
    assert tpl.status_code == 201
    via = pm.post("/api/v1/work-tasks", {"templateId": tpl.data["id"], "assigneeId": str(eng_u.pk)}, format="json")
    assert via.status_code == 201 and via.data["title"] == "Forest NOC follow-up" and via.data["checklist"]["total"] == 2 and via.data["source"] == "template"
    # dashboard + appraisal record
    today = timezone.now().date()
    d = dashboard(pm_u, today - timedelta(days=30), today)
    row = next(p for p in d["people"] if p["id"] == str(eng_u.pk))
    assert row["overdue"] >= 1 and row["escalated"] >= 1 and d["ageing"]["4-7"] >= 1
    assert pm.get("/api/v1/work-tasks/dashboard").status_code == 200
    s = person_summary(eng_u, today - timedelta(days=30), today)
    assert s["assigned"] >= 3 and s["openLate"] >= 1
    assert client_for("qa.lead").get(f"/api/v1/work-tasks/person/{eng_u.pk}").status_code == 200  # reporting manager
    assert client_for("buyer").get(f"/api/v1/work-tasks/person/{eng_u.pk}").status_code == 404
