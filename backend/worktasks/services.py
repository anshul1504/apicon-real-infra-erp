"""Work-task rules. Assigners: admins and people-leading roles (…_ADMIN, …_MANAGER, …_LEAD, …_APPROVER, …_CHECKER,
PMO planner, labour supervisor). Visibility: the assignee, the assigner and company admins."""
import datetime as dt

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.models import LegalEntity
from core.services import DomainError, Forbidden, audit, bump, check_version, next_document_no

from .models import ACTIVE, PRIORITIES, WorkTask, WorkTaskUpdate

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


def visible_q(user):
    q = Q(org_id=user.org_id)
    return q if is_admin(user) else q & (Q(assignee=user) | Q(created_by=user))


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


@transaction.atomic
def create(user, *, title, assignee, due_at=None, priority="normal", description="", project=None, site=None, entity=None, link="", link_label=""):
    if not can_assign(user):
        raise Forbidden("Only admins and managers can assign work")
    _assignee_ok(user, assignee)
    title = (title or "").strip()
    if not title:
        raise DomainError("Write what needs to be done", field_errors={"title": ["required"]})
    if priority not in PRIORITIES:
        priority = "normal"
    due_at = due_at or default_due()
    entity = entity or (project.entity if project else LegalEntity.objects.filter(org_id=user.org_id).order_by("code").first())
    t = WorkTask(org_id=user.org_id, entity=entity, project=project, site=site, title=title[:200], description=description or "",
                 assignee=assignee, priority=priority, due_at=due_at, status="open", created_by=user, updated_by=user,
                 link=(link or "")[:300] if (link or "").startswith("/") else "", link_label=(link_label or "")[:120])
    t.document_no = next_document_no(entity, WorkTask.DOC_TYPE)
    t.save()
    _log(t, user, "assigned")
    audit("work_task.assigned", t, actor=user, data={"assignee": str(assignee.pk)})
    if assignee != user:
        _notify(assignee, f"wtask:{t.pk}:assigned", f"New task from {name(user)}: {t.title}",
                f"{t.document_no} · due {_due(t)} · {t.priority}", t, "warning" if priority in ("high", "urgent") else "info")
    return t


def _due(t):
    from notify.services import ist
    return f"{ist(t.due_at):%d %b %H:%M}"


def permitted(user, t):
    mine, owner, admin = t.assignee_id == user.pk, t.created_by_id == user.pk, is_admin(user)
    boss = owner or admin
    s = t.status
    out = []
    if mine and s == "open": out.append("start")
    if mine and s in ACTIVE: out.append("done")
    if boss and s == "done": out += ["close", "reopen"]
    if boss and s in ACTIVE: out += ["reassign", "cancel"]
    if (mine or boss) and s not in ("closed", "cancelled"): out.append("comment")
    return out


@transaction.atomic
def act(user, task, action, expected_version, *, note="", assignee=None):
    t = WorkTask.objects.select_for_update().get(pk=task.pk)
    check_version(t, expected_version)
    if action not in permitted(user, t):
        raise Forbidden("You can't do this on this task", code="INVALID_TRANSITION")
    note = (note or "").strip()
    now = timezone.now()
    boss_users = {t.created_by} if t.created_by_id != user.pk else set()
    if action == "start":
        t.status, t.started_at = "in_progress", now
    elif action == "done":
        t.status, t.done_at = "done", now
        for b in boss_users:
            _notify(b, f"wtask:{t.pk}:done:{t.version}", f"Done: {t.title}", f"{t.document_no} · by {name(user)}" + (f" — {note[:120]}" if note else "") + " · please check and close", t)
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
        other = t.created_by if user.pk == t.assignee_id else t.assignee
        if other.pk != user.pk:
            _notify(other, f"wtask:{t.pk}:c:{WorkTaskUpdate.objects.filter(task=t).count()}", f"Comment on: {t.title}", f"{name(user)}: {note[:150]}", t)
    t.updated_by = user
    t.save()
    bump(t, user)
    _log(t, user, {"start": "started", "done": "done", "reopen": "reopened", "close": "closed", "cancel": "cancelled", "reassign": "reassigned", "comment": "comment"}[action], note)
    audit(f"work_task.{action}", t, actor=user, reason=note[:300])
    return t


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


def add_items(user, t, texts):
    from .models import WorkTaskItem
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
                   priority="high" if item.important else "normal")
        item.done, item.done_at = True, timezone.now()
        item.save()
    return t
