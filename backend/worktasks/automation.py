"""WT-2 automation: repeating duties, overdue escalation up the reporting line, the 9 am digest, and the numbers
management and HR read (team dashboard, appraisal summary)."""
import calendar
import datetime as dt
from collections import defaultdict

from django.db.models import Q
from django.utils import timezone

from . import services as svc
from .models import ACTIVE, FREQS, TaskExtension, TaskRecurrence, WorkTask, WorkTaskUpdate


# ---- repeating duties --------------------------------------------------------------------------------------------
def _clamp(y, m, d):
    return dt.date(y, m, min(d, calendar.monthrange(y, m)[1]))


def first_due(rec, today):
    """First due date on or after today for the recurrence rule."""
    d = today
    if rec.freq == "daily":
        return d
    if rec.freq == "weekly":
        wd = rec.weekday if rec.weekday is not None else 0
        return d + dt.timedelta(days=(wd - d.weekday()) % 7)
    dom = rec.day_of_month or 1
    if rec.freq == "monthly":
        x = _clamp(d.year, d.month, dom)
        return x if x >= d else _clamp(d.year + (d.month == 12), d.month % 12 + 1, dom)
    if rec.freq == "quarterly":  # quarter-end month style: Jan/Apr/Jul/Oct (TDS returns, GSTR-? etc.) → months of rec.month or 1
        start = (rec.month or 1) - 1
        for k in range(0, 15):
            mm = (d.month - 1 + k) % 12
            yy = d.year + (d.month - 1 + k) // 12
            if (mm - start) % 3 == 0:
                x = _clamp(yy, mm + 1, dom)
                if x >= d:
                    return x
    mon = rec.month or 4
    x = _clamp(d.year, mon, dom)
    return x if x >= d else _clamp(d.year + 1, mon, dom)


def next_after(rec, d):
    if rec.freq == "daily":
        return d + dt.timedelta(days=1)
    if rec.freq == "weekly":
        return d + dt.timedelta(days=7)
    step = {"monthly": 1, "quarterly": 3, "yearly": 12}[rec.freq]
    m = d.month - 1 + step
    return _clamp(d.year + m // 12, m % 12 + 1, rec.day_of_month or d.day)


def working_day(entity_id, d):
    """Sunday / company holiday → previous working day (internal targets come before the statutory date, never after)."""
    from hr.time_models import Holiday
    hol = set(Holiday.objects.filter(entity_id=entity_id, project__isnull=True, date__gte=d - dt.timedelta(days=10), date__lte=d).values_list("date", flat=True))
    for _ in range(10):
        if d.weekday() != 6 and d not in hol:
            return d
        d -= dt.timedelta(days=1)
    return d


def spawn_recurring(now=None):
    """Create this period's task for every assignee of each due recurrence (once per due date)."""
    from notify.services import ist
    from zoneinfo import ZoneInfo
    from django.conf import settings
    tz = ZoneInfo(settings.DISPLAY_TIME_ZONE)
    today, made = ist(now).date(), 0
    for rec in TaskRecurrence.objects.filter(active=True).select_related("created_by", "project", "entity"):
        guard = 0
        while rec.next_due - dt.timedelta(days=rec.lead_days) <= today and guard < 3:
            guard += 1
            due_day = rec.next_due
            if due_day >= today or rec.freq != "daily":  # never flood missed daily tasks after downtime
                day = working_day(rec.entity_id, due_day) if rec.freq != "daily" else due_day
                if not (rec.freq == "daily" and day.weekday() == 6):
                    due_at = dt.datetime.combine(max(day, today), rec.due_time, tzinfo=tz)
                    ref = f"rec:{rec.pk}:{due_day.isoformat()}"
                    owner = rec.created_by
                    for a in rec.assignees.filter(is_active=True):
                        if WorkTask.objects.filter(source_ref=ref, assignee=a).exists():
                            continue
                        svc.create(owner, title=rec.title, assignee=a, due_at=due_at, priority=rec.priority, description=rec.description,
                                   project=rec.project, entity=rec.entity, category=rec.category, proof_required=rec.proof_required,
                                   source="recurring", source_ref=ref, recurrence=rec, checklist=rec.checklist or [], system=True)
                        made += 1
            rec.last_spawned = due_day
            rec.next_due = next_after(rec, due_day)
            if rec.next_due < today and rec.freq == "daily":
                rec.next_due = today
        rec.save(update_fields=["next_due", "last_spawned"])
    return made


# ---- escalation --------------------------------------------------------------------------------------------------
ESCALATE_DAYS = (2, 5)


def escalate_overdue(now=None):
    """2 days late → the assigner hears; 5 days late → the assignee's reporting manager (or the assigner's manager)."""
    now = now or timezone.now()
    made = 0
    qs = WorkTask.objects.filter(status__in=ACTIVE, due_at__lt=now - dt.timedelta(days=ESCALATE_DAYS[0]), escalated_level__lt=2).select_related("assignee", "created_by")
    for t in qs:
        late = (now - t.due_at).days
        level = 2 if late >= ESCALATE_DAYS[1] else 1
        if level <= t.escalated_level:
            continue
        if level == 1:
            to = t.created_by if t.created_by_id != t.assignee_id else svc.manager_of(t.assignee)
        else:
            to = svc.manager_of(t.assignee)
            if not to or to.pk in (t.created_by_id, t.assignee_id):
                to = svc.manager_of(t.created_by) or to
        WorkTask.objects.filter(pk=t.pk).update(escalated_level=level)
        if to and to.pk != t.assignee_id:
            svc._notify(to, f"wtask:{t.pk}:esc:{level}", f"Escalation: {t.title} is {late} days late",
                        f"{t.document_no} · {svc.name(t.assignee)} · given by {svc.name(t.created_by)}", t, "danger")
            WorkTaskUpdate.objects.create(task=t, by=t.created_by, kind="escalated", note=f"{late} days late → {svc.name(to)}")
            made += 1
    return made


# ---- 9 am digest -------------------------------------------------------------------------------------------------
def morning_digest(now=None):
    """One reminder per person per working morning: due today, overdue, waiting for my check, extension requests."""
    from notify.services import _add, ist
    local = ist(now)
    if local.hour < 9 or local.weekday() == 6:
        return 0
    day = local.date()
    end = local.replace(hour=23, minute=59, second=59)
    nowu = now or timezone.now()
    per = defaultdict(lambda: [0, 0, 0, 0])
    for uid, due in WorkTask.objects.filter(status__in=ACTIVE, due_at__lte=end).values_list("assignee_id", "due_at"):
        per[uid][1 if due < nowu else 0] += 1
    for uid in WorkTask.objects.filter(status="done").exclude(created_by_id=None).values_list("created_by_id", flat=True):
        per[uid][2] += 1
    for uid in TaskExtension.objects.filter(status="pending").values_list("task__created_by_id", flat=True):
        per[uid][3] += 1
    from iam.models import User
    made = 0
    for u in User.objects.filter(pk__in=list(per), is_active=True, party_id__isnull=True):
        today_n, late, check, ext = per[u.pk]
        bits = [f"{today_n} due today" if today_n else "", f"{late} overdue" if late else "", f"{check} to check" if check else "", f"{ext} extension asks" if ext else ""]
        body = " · ".join(b for b in bits if b)
        if body and _add(u, f"wtask-digest:{u.pk}:{day.isoformat()}", "reminder", "Your tasks today", body, "/tasks", "danger" if late else "info"):
            made += 1
    return made


# ---- numbers -----------------------------------------------------------------------------------------------------
def scope_qs(user):
    """Tasks a person may count on the dashboard: whole company for admin / management, else team + self + given by me."""
    qs = WorkTask.objects.filter(org_id=user.org_id).exclude(status="cancelled")
    if svc.is_admin(user) or svc.sees_all(user):
        return qs
    ids = svc.team_ids(user) | {user.pk}
    return qs.filter(Q(assignee_id__in=ids) | Q(created_by=user))


def _on_time(rows):
    finished = [r for r in rows if r["done_at"]]
    if not finished:
        return None
    return round(100 * sum(1 for r in finished if r["done_at"] <= r["due_at"]) / len(finished))


def dashboard(user, d0, d1):
    now = timezone.now()
    qs = scope_qs(user)
    fields = ("pk", "assignee_id", "category", "department", "status", "due_at", "done_at", "created_at", "original_due_at", "escalated_level")
    live = list(qs.filter(status__in=ACTIVE).values(*fields))
    period = list(qs.filter(created_at__date__gte=d0, created_at__date__lte=d1).values(*fields))
    ext = defaultdict(int)
    for uid in TaskExtension.objects.filter(task__in=qs, created_at__date__gte=d0, created_at__date__lte=d1).values_list("task__assignee_id", flat=True):
        ext[uid] += 1
    people = defaultdict(lambda: {"active": 0, "overdue": 0, "assigned": 0, "done": 0, "onTime": None, "extensions": 0, "oldestDays": 0, "escalated": 0})
    for r in live:
        p = people[r["assignee_id"]]
        p["active"] += 1
        if r["due_at"] < now:
            p["overdue"] += 1
            p["oldestDays"] = max(p["oldestDays"], (now - r["due_at"]).days)
        p["escalated"] += r["escalated_level"] > 0
    by_person = defaultdict(list)
    for r in period:
        by_person[r["assignee_id"]].append(r)
    for uid, rows in by_person.items():
        p = people[uid]
        p["assigned"] = len(rows)
        p["done"] = sum(1 for r in rows if r["status"] in ("done", "closed"))
        p["onTime"] = _on_time(rows)
    for uid, n in ext.items():
        people[uid]["extensions"] = n
    from iam.models import User
    names = {u.pk: (svc.name(u), getattr(u, "job_title", "") or "") for u in User.objects.filter(pk__in=list(people))}
    rows = [{"id": str(uid), "name": names.get(uid, ("", ""))[0], "jobTitle": names.get(uid, ("", ""))[1], **v} for uid, v in people.items()]
    rows.sort(key=lambda x: (-x["overdue"], -x["active"], x["name"]))

    def group(key):
        g = defaultdict(lambda: {"active": 0, "overdue": 0})
        for r in live:
            k = r[key] or "—"
            g[k]["active"] += 1
            g[k]["overdue"] += r["due_at"] < now
        return [{"key": k, **v} for k, v in sorted(g.items(), key=lambda kv: -kv[1]["active"])]

    ageing = {"0-3": 0, "4-7": 0, "8-15": 0, "15+": 0}
    for r in live:
        if r["due_at"] >= now:
            continue
        d = (now - r["due_at"]).days
        ageing["0-3" if d <= 3 else "4-7" if d <= 7 else "8-15" if d <= 15 else "15+"] += 1
    return {"from": d0, "to": d1, "people": rows, "byCategory": group("category"), "byDepartment": group("department"), "ageing": ageing,
            "totals": {"active": len(live), "overdue": sum(1 for r in live if r["due_at"] < now), "assigned": len(period),
                       "done": sum(1 for r in period if r["status"] in ("done", "closed")), "onTime": _on_time(period),
                       "extensions": sum(ext.values()), "escalated": sum(1 for r in live if r["escalated_level"])}}


def person_summary(user, d0, d1):
    """Appraisal record (HR-20 style): tasks given in the period, finished, on time, extensions, late and still open."""
    if not user:
        return None
    now = timezone.now()
    rows = list(WorkTask.objects.filter(assignee=user, created_at__date__gte=d0, created_at__date__lte=d1).exclude(status="cancelled")
                .values("status", "due_at", "done_at", "original_due_at", "category"))
    done = [r for r in rows if r["done_at"]]
    late_days = [max(0, (r["done_at"] - r["due_at"]).days) for r in done]
    cats = defaultdict(int)
    for r in rows:
        cats[r["category"]] += 1
    return {"assigned": len(rows), "done": len(done), "onTime": _on_time(rows),
            "firstDateKept": round(100 * sum(1 for r in done if r["done_at"] <= (r["original_due_at"] or r["due_at"])) / len(done)) if done else None,
            "openLate": sum(1 for r in rows if r["status"] in ACTIVE and r["due_at"] < now),
            "extensions": TaskExtension.objects.filter(task__assignee=user, created_at__date__gte=d0, created_at__date__lte=d1).count(),
            "avgDelayDays": round(sum(late_days) / len(late_days), 1) if late_days else 0,
            "byCategory": dict(cats)}


__all__ = ["spawn_recurring", "escalate_overdue", "morning_digest", "dashboard", "person_summary", "first_due", "FREQS"]
