"""Work-task rules. Assigners: admins and people-leading roles (…_ADMIN, …_MANAGER, …_LEAD, …_APPROVER, …_CHECKER,
PMO planner, labour supervisor). Visibility: the assignee, the assigner and company admins."""
import datetime as dt

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.models import LegalEntity
from core.services import DomainError, Forbidden, audit, bump, check_version, next_document_no

from .models import ACTIVE, CATEGORIES, PRIORITIES, TaskExtension, WorkTask, WorkTaskUpdate

ADMINS = {"SUPER_ADMIN", "ORG_ADMIN"}
EXTRA_ASSIGNERS = {"PMO_PLANNER", "LABOUR_SUPERVISOR", "PLANT_DISPATCHER", "MANAGEMENT_VIEWER"}
LEAD_SUFFIX = ("_ADMIN", "_MANAGER", "_LEAD", "_APPROVER", "_CHECKER")


def roles(user):
    from iam.authz import Authz
    return Authz(user).roles()


TOP = ADMINS | {"MANAGEMENT_VIEWER"}


def level(user):
    """1 = admin / management, 2 = managers & leads (can assign), 3 = everyone else (receives work)."""
    r = roles(user)
    if r & TOP:
        return 1
    if r & EXTRA_ASSIGNERS or any(x.endswith(LEAD_SUFFIX) for x in r):
        return 2
    return 3


def can_assign_to(user, target):
    """Same level or below; never upward (a PM cannot hand work to the management)."""
    return target.pk == user.pk or level(target) >= level(user)


def is_admin(user):
    return bool(roles(user) & ADMINS)


def can_assign(user):
    if getattr(user, "party_id", None):
        return False
    r = roles(user)
    return bool(r & (ADMINS | EXTRA_ASSIGNERS)) or any(x.endswith(LEAD_SUFFIX) for x in r)


def sees_all(user):
    """Admins and the management see every task of the company (read); only admins / assigners act on them."""
    return bool(roles(user) & TOP)


def employee_of(user):
    from hr.models import Employee
    return Employee.objects.filter(user=user).exclude(status__in=["cancelled", "rejected", "separated"]).order_by("-created_at").first() if user else None


def manager_of(user):
    """Reporting manager's login (HR supervisor chain)."""
    e = employee_of(user)
    s = e.supervisor if e and e.supervisor_id else None
    return s.user if s and s.user_id and s.user.is_active else None


def team_ids(user, depth=6):
    """Logins of everyone reporting to this person (directly or down the chain, up to 6 levels)."""
    from hr.models import Employee
    me = employee_of(user)
    if not me:
        return set()
    seen, frontier, out = {me.pk}, [me.pk], set()
    for _ in range(depth):
        rows = list(Employee.objects.filter(supervisor_id__in=frontier).exclude(pk__in=seen).values_list("pk", "user_id"))
        if not rows:
            break
        frontier = [pk for pk, _ in rows]
        seen.update(frontier)
        out.update(uid for _, uid in rows if uid)
    return out


def visible_q(user):
    q = Q(org_id=user.org_id)
    if is_admin(user) or sees_all(user):
        return q
    mine = Q(assignee=user) | Q(created_by=user) | Q(watchers=user)
    team = team_ids(user)
    if team:
        mine |= Q(assignee_id__in=team)
    return q & mine


def name(u):
    return (u.get_full_name() or u.username) if u else ""


def default_due():
    """Tomorrow 6 pm (IST) — one less field for the assigner."""
    from notify.services import ist
    t = ist() + dt.timedelta(days=1)
    return t.replace(hour=18, minute=0, second=0, microsecond=0)


def _notify(user, key, title, body, task, severity="info"):
    from notify.services import _add
    _add(user, key, "task", title, body, f"/tasks?id={task.pk}", severity)


def _log(task, user, kind, note=""):
    WorkTaskUpdate.objects.create(task=task, by=user, kind=kind, note=(note or "")[:2000])


def _assignee_ok(user, assignee):
    if not assignee or not assignee.is_active or assignee.org_id != user.org_id or getattr(assignee, "party_id", None):
        raise DomainError("Choose an active team member", field_errors={"assigneeId": ["invalid"]})
    if not can_assign_to(user, assignee):
        raise DomainError("You can assign work only to your level or below", field_errors={"assigneeId": ["level"]})


def _dept(user):
    e = employee_of(user)
    return e.department if e else ""


@transaction.atomic
def create(user, *, title, assignee, due_at=None, priority="normal", description="", project=None, site=None, entity=None, link="", link_label="",
           category="general", parent=None, proof_required=False, watchers=(), source="manual", source_ref="", group_key=None, recurrence=None,
           checklist=(), system=False):
    if parent is not None:
        if parent.org_id != user.org_id or parent.status not in ACTIVE:
            raise DomainError("Sub-tasks can be added only under an open task", field_errors={"parentId": ["closed"]})
        if parent.parent_id:
            raise DomainError("A sub-task cannot have its own sub-tasks — add checklist steps instead", field_errors={"parentId": ["depth"]})
        if user.pk not in (parent.assignee_id, parent.created_by_id) and not is_admin(user):
            raise Forbidden("Only the assignee or the assigner can split this task")
        project = project or parent.project
    if not system and not (can_assign(user) or (parent is not None and assignee.pk == user.pk)):
        raise Forbidden("Only admins and managers can assign work")
    if not system:
        _assignee_ok(user, assignee)
    title = (title or "").strip()
    if not title:
        raise DomainError("Write what needs to be done", field_errors={"title": ["required"]})
    if priority not in PRIORITIES:
        priority = "normal"
    if category not in CATEGORIES:
        category = "general"
    due_at = due_at or default_due()
    if parent is not None and due_at > parent.due_at:
        due_at = parent.due_at  # a part of the work cannot finish after the whole
    entity = entity or (project.entity if project else (parent.entity if parent else LegalEntity.objects.filter(org_id=user.org_id).order_by("code").first()))
    t = WorkTask(org_id=user.org_id, entity=entity, project=project, site=site, title=title[:200], description=description or "",
                 assignee=assignee, priority=priority, due_at=due_at, original_due_at=due_at, status="open", created_by=user, updated_by=user,
                 link=(link or "")[:300] if (link or "").startswith("/") else "", link_label=(link_label or "")[:120],
                 category=category, department=_dept(assignee)[:30], parent=parent, proof_required=bool(proof_required), source=source,
                 source_ref=(source_ref or "")[:80], group_key=group_key, recurrence=recurrence)
    t.document_no = next_document_no(entity, WorkTask.DOC_TYPE)
    t.save()
    w = [x for x in watchers if x and x.org_id == user.org_id and x.pk not in (assignee.pk,)]
    if w:
        t.watchers.add(*w)
    steps = [x for x in checklist if str(x or "").strip()]
    if steps:
        add_items(user, t, steps, check=False)
    _log(t, user, "assigned")
    audit("work_task.assigned", t, actor=user, data={"assignee": str(assignee.pk), "source": source})
    if assignee != user:
        _notify(assignee, f"wtask:{t.pk}:assigned", f"New task from {name(user)}: {t.title}",
                f"{t.document_no} · due {_due(t)} · {t.priority}" + (" · proof needed" if t.proof_required else ""), t,
                "warning" if priority in ("high", "urgent") else "info")
    if parent is not None:
        rollup(parent)
    return t


def create_many(user, assignees, **kw):
    """Same work to several people at once (e.g. all site engineers: submit DPR photos) — one task each, linked by group_key."""
    import uuid as _uuid
    people = list(dict.fromkeys(assignees))
    if not people:
        raise DomainError("Choose who will do it", field_errors={"assigneeId": ["required"]})
    if len(people) > 50:
        raise DomainError("Up to 50 people at a time", field_errors={"assigneeIds": ["max"]})
    with transaction.atomic():
        g = _uuid.uuid4() if len(people) > 1 else None
        return [create(user, assignee=a, group_key=g, **kw) for a in people]


def rollup(parent):
    """Parent progress = average of its live sub-tasks (done / closed count as 100)."""
    subs = list(parent.subtasks.exclude(status="cancelled").values_list("status", "progress"))
    if not subs:
        return
    pct = round(sum(100 if st in ("done", "closed") else p for st, p in subs) / len(subs))
    if pct != parent.progress:
        WorkTask.objects.filter(pk=parent.pk).update(progress=pct)
        parent.progress = pct


def proof_count(t):
    from files.models import FileObject
    return FileObject.objects.filter(owner_type="worktasks.worktask", owner_id=t.pk, status="complete", is_removed=False).count()


def _others(t, user):
    """Everyone who should hear about a change: assigner, assignee and watchers, except the person acting."""
    people = {t.created_by, t.assignee, *t.watchers.filter(is_active=True)}
    return [p for p in people if p and p.pk != user.pk]


def _due(t):
    from notify.services import ist
    return f"{ist(t.due_at):%d %b %H:%M}"


def permitted(user, t):
    mine, owner, admin = t.assignee_id == user.pk, t.created_by_id == user.pk, is_admin(user)
    boss = owner or admin
    s = t.status
    out = []
    pending = s in ACTIVE and TaskExtension.objects.filter(task=t, status="pending").exists()
    if mine and s == "open": out.append("start")
    if mine and s in ACTIVE: out += ["progress", "done"]
    if mine and s in ACTIVE and not pending and not boss: out.append("extend")
    if boss and s == "done": out += ["close", "reopen"]
    if boss and s in ACTIVE: out += ["reassign", "cancel", "redate"]
    if boss and pending: out += ["approve_extension", "reject_extension"]
    if boss and s not in ("closed", "cancelled"): out.append("watchers")
    if (mine or boss) and s in ACTIVE and not t.parent_id: out.append("subtask")
    if (mine or boss or t.watchers.filter(pk=user.pk).exists()) and s not in ("closed", "cancelled"): out.append("comment")
    return out


@transaction.atomic
def act(user, task, action, expected_version, *, note="", assignee=None, progress=None, due_at=None, watchers=None):
    t = WorkTask.objects.select_for_update().get(pk=task.pk)
    check_version(t, expected_version)
    if action not in permitted(user, t):
        raise Forbidden("You can't do this on this task", code="INVALID_TRANSITION")
    note = (note or "").strip()
    now = timezone.now()
    boss_users = {t.created_by} if t.created_by_id != user.pk else set()
    log_progress = None
    if action == "start":
        t.status, t.started_at = "in_progress", now
    elif action == "progress":
        if progress is None or not 0 <= progress <= 100:
            raise DomainError("Give progress between 0 and 100 %", field_errors={"progress": ["range"]})
        if not note:
            raise DomainError("Write what was done today", field_errors={"note": ["required"]})
        t.progress = min(progress, 99) if progress == 100 else progress  # 100 % only through Done (proof check)
        log_progress = t.progress
        if t.status == "open":
            t.status, t.started_at = "in_progress", now
        for p in _others(t, user):
            _notify(p, f"wtask:{t.pk}:p:{t.version}", f"Update {t.progress}%: {t.title}", f"{name(user)}: {note[:150]}", t)
    elif action == "done":
        if t.subtasks.filter(status__in=ACTIVE).exists():
            raise DomainError("Finish or cancel the sub-tasks first", code="SUBTASKS_OPEN")
        if t.proof_required and not proof_count(t):
            raise DomainError("Attach proof (photo / document) before marking done", code="PROOF_REQUIRED", field_errors={"file": ["required"]})
        t.status, t.done_at, t.progress = "done", now, 100
        for b in boss_users | {w for w in t.watchers.all() if w.pk != user.pk}:
            _notify(b, f"wtask:{t.pk}:done:{t.version}", f"Done: {t.title}", f"{t.document_no} · by {name(user)}" + (f" — {note[:120]}" if note else "") + (" · please check and close" if b in boss_users else ""), t)
    elif action == "extend":
        if not note:
            raise DomainError("Give the reason for more time", field_errors={"note": ["required"]})
        if not due_at or due_at <= max(now, t.due_at):
            raise DomainError("Choose a new date after the current target", field_errors={"dueAt": ["after"]})
        TaskExtension.objects.create(task=t, requested_by=user, from_due=t.due_at, to_due=due_at, reason=note[:2000])
        note = f"{_fmt(t.due_at)} → {_fmt(due_at)} — {note}"
        for b in boss_users:
            _notify(b, f"wtask:{t.pk}:ext:{t.version}", f"More time asked: {t.title}", f"{name(user)}: {note[:180]}", t, "warning")
    elif action in ("approve_extension", "reject_extension"):
        x = TaskExtension.objects.select_for_update().filter(task=t, status="pending").first()
        ok = action == "approve_extension"
        if not ok and not note:
            raise DomainError("Add a short note", field_errors={"note": ["required"]})
        x.status, x.decided_by, x.decided_at, x.note = ("approved" if ok else "rejected"), user, now, note[:2000]
        x.save()
        if ok:
            t.due_at, t.escalated_level = x.to_due, 0
        note = f"{_fmt(x.from_due)} → {_fmt(x.to_due)}" + (f" — {note}" if note else "")
        _notify(t.assignee, f"wtask:{t.pk}:extd:{t.version}", f"Extension {'approved' if ok else 'not approved'}: {t.title}", f"{t.document_no} · {note[:180]}", t, "info" if ok else "warning")
    elif action == "redate":
        if not due_at or due_at <= now:
            raise DomainError("Choose a future date", field_errors={"dueAt": ["future"]})
        if not note:
            raise DomainError("Add a short note", field_errors={"note": ["required"]})
        note = f"{_fmt(t.due_at)} → {_fmt(due_at)} — {note}"
        t.due_at, t.escalated_level = due_at, 0
        if t.assignee_id != user.pk:
            _notify(t.assignee, f"wtask:{t.pk}:redate:{t.version}", f"New target date: {t.title}", f"{t.document_no} · {note[:180]}", t)
    elif action == "watchers":
        ids = [w for w in (watchers or []) if w.org_id == user.org_id and w.is_active and w.pk != t.assignee_id]
        old = set(t.watchers.values_list("pk", flat=True))
        t.watchers.set(ids)
        added = [w for w in ids if w.pk not in old]
        for w in added:
            _notify(w, f"wtask:{t.pk}:watch:{w.pk}", f"Keep an eye on: {t.title}", f"{t.document_no} · {name(t.assignee)} · due {_due(t)}", t)
        note = ", ".join(name(w) for w in ids) or "none"
    elif action in ("reopen", "cancel"):
        if not note:
            raise DomainError("Add a short note", field_errors={"note": ["required"]})
        t.status = "in_progress" if action == "reopen" else "cancelled"
        if action == "reopen":
            t.done_at = None
        _notify(t.assignee, f"wtask:{t.pk}:{action}:{t.version}", f"{'Reopened' if action == 'reopen' else 'Cancelled'}: {t.title}", f"{t.document_no} · {name(user)}: {note[:150]}", t, "warning")
    elif action == "close":
        t.status, t.closed_at = "closed", now
        if t.assignee_id != user.pk:
            _notify(t.assignee, f"wtask:{t.pk}:closed", f"Checked & closed: {t.title}", f"{t.document_no} · by {name(user)}", t)
    elif action == "reassign":
        _assignee_ok(user, assignee)
        if assignee.pk == t.assignee_id:
            raise DomainError("Already assigned to this person", field_errors={"assigneeId": ["same"]})
        old = t.assignee
        t.assignee, t.status, t.started_at = assignee, "open", None
        note = f"{name(old)} → {name(assignee)}" + (f" — {note}" if note else "")
        _notify(assignee, f"wtask:{t.pk}:assigned:{t.version}", f"New task from {name(user)}: {t.title}", f"{t.document_no} · due {_due(t)}", t)
    elif action == "comment":
        if not note:
            raise DomainError("Write a comment", field_errors={"note": ["required"]})
        n = WorkTaskUpdate.objects.filter(task=t).count()
        for p in _others(t, user):
            _notify(p, f"wtask:{t.pk}:c:{n}", f"Comment on: {t.title}", f"{name(user)}: {note[:150]}", t)
    elif action == "subtask":
        raise DomainError("Use the sub-task form")
    if action == "reopen":
        t.progress = min(t.progress, 90)
    t.updated_by = user
    t.last_update_at = now
    t.save()
    bump(t, user)
    WorkTaskUpdate.objects.create(task=t, by=user, kind=KINDS[action], note=(note or "")[:2000], progress=log_progress)
    audit(f"work_task.{action}", t, actor=user, reason=note[:300])
    if t.parent_id and action in ("progress", "done", "close", "reopen", "cancel"):
        rollup(t.parent)
    return t


KINDS = {"start": "started", "progress": "progress", "done": "done", "reopen": "reopened", "close": "closed", "cancel": "cancelled",
         "reassign": "reassigned", "comment": "comment", "extend": "extension_asked", "approve_extension": "extension_approved",
         "reject_extension": "extension_rejected", "redate": "redated", "watchers": "watchers"}


def _fmt(d):
    from notify.services import ist
    return f"{ist(d):%d %b}"


def reminders(user, live):
    """Called from notify.sync: due-soon and overdue reminders for the user's active tasks (keys added to `live`)."""
    from notify.services import _add
    now, made = timezone.now(), 0
    for t in WorkTask.objects.filter(assignee=user, status__in=ACTIVE, due_at__lte=now + dt.timedelta(hours=24)):
        if t.due_at < now:
            days = int((now - t.due_at).total_seconds() // 86400)
            key, title, sev = f"wtask:{t.pk}:overdue:{days}", f"Overdue task: {t.title}", "danger"
        else:
            key, title, sev = f"wtask:{t.pk}:due", f"Due soon: {t.title}", "warning"
        live.add(key)
        made += bool(_add(user, key, "reminder", title, f"{t.document_no} · due {_due(t)} · from {name(t.created_by)}", f"/tasks?id={t.pk}", sev))
    return made


# ---- checklist inside a task -------------------------------------------------------------------------------------
def can_edit_items(user, t):
    return t.status not in ("closed", "cancelled") and (t.assignee_id == user.pk or t.created_by_id == user.pk or is_admin(user))


def _items_guard(user, t):
    if not can_edit_items(user, t):
        raise Forbidden("Only the assignee or the assigner can change the checklist of an open task")


def add_items(user, t, texts, check=True):
    from .models import WorkTaskItem
    if check:
        _items_guard(user, t)
    texts = [" ".join(str(x or "").split())[:200] for x in texts]
    texts = [x for x in texts if x]
    if not texts:
        raise DomainError("Write the step", field_errors={"text": ["required"]})
    if t.items.count() + len(texts) > 50:
        raise DomainError("A task can have up to 50 checklist steps", field_errors={"text": ["max"]})
    start = (t.items.order_by("-position").values_list("position", flat=True).first() or 0) + 1
    out = [WorkTaskItem.objects.create(task=t, text=x, position=start + i) for i, x in enumerate(texts)]
    return out


def set_item(user, t, item, *, done=None, text=None):
    _items_guard(user, t)
    if text is not None:
        text = " ".join(text.split())[:200]
        if not text:
            raise DomainError("Write the step", field_errors={"text": ["required"]})
        item.text = text
    if done is not None and done != item.done:
        item.done, item.done_by, item.done_at = done, (user if done else None), (timezone.now() if done else None)
    item.save()
    return item


def delete_item(user, t, item):
    _items_guard(user, t)
    item.delete()


# ---- personal to-do list -----------------------------------------------------------------------------------------
TODO_LIMIT = 500


def _todo_text(text):
    text = " ".join(str(text or "").split())[:300]
    if not text:
        raise DomainError("Write the to-do", field_errors={"text": ["required"]})
    return text


def todo_add(user, *, text, due_date=None, important=False, note=""):
    from .models import TodoItem
    if TodoItem.objects.filter(user=user, done=False).count() >= TODO_LIMIT:
        raise DomainError(f"Your list is full ({TODO_LIMIT} open items). Tick or delete some first.")
    top = TodoItem.objects.filter(user=user).order_by("position").values_list("position", flat=True).first()
    return TodoItem.objects.create(org_id=user.org_id, user=user, text=_todo_text(text), due_date=due_date, important=bool(important),
                                   note=(note or "")[:4000], position=(top or 0) - 1)


def todo_update(user, item, data):
    if "text" in data: item.text = _todo_text(data["text"])
    if "note" in data: item.note = (data["note"] or "")[:4000]
    if "due_date" in data: item.due_date = data["due_date"]
    if "important" in data: item.important = bool(data["important"])
    if "done" in data and bool(data["done"]) != item.done:
        item.done = bool(data["done"])
        item.done_at = timezone.now() if item.done else None
    item.save()
    return item


def todo_to_task(user, item, assignee, due_at=None):
    """Hand a to-do over as a work task (assigners only); the to-do is ticked off."""
    with transaction.atomic():
        t = create(user, title=item.text[:200], assignee=assignee, due_at=due_at, description=item.note,
                   priority="high" if item.important else "normal", source="todo")
        item.done, item.done_at = True, timezone.now()
        item.save()
    return t
