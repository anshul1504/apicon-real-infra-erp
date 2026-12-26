"""Work tasks API.

GET  /work-tasks?box=mine|assigned|all&status=active|done|closed|all&q=   list + counts
POST /work-tasks                                                       assign (title, assigneeId; dueAt/priority/… optional)
GET  /work-tasks/{id}                                                  detail + update log
POST /work-tasks/{id}/act  {action, expectedVersion, note?, assigneeId?}
GET  /work-tasks/people?q=                                             people who can be assigned (recent first)
POST /work-tasks/{id}/items {texts:[…]}; PATCH|DELETE /work-tasks/{id}/items/{itemId} {done?, text?}   checklist
GET|POST /todos; PATCH|DELETE /todos/{id}; POST /todos/clear-done; POST /todos/{id}/assign {assigneeId, dueAt?}   personal to-do
"""
from datetime import timedelta

from django.db.models import Count, Q
from django.http import Http404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.api.paging import window
from core.models import LegalEntity, Project, Site
from core.services import DomainError, Forbidden
from iam.models import User

from . import services as svc
from .models import ACTIVE, CATEGORIES, FREQS, PRIORITIES, TaskExtension, TaskRecurrence, TaskTemplate, TodoItem, WorkTask, WorkTaskItem


def _person(u):
    return {"id": str(u.pk), "name": svc.name(u), "jobTitle": getattr(u, "job_title", "") or ""} if u else None


def _progress(tasks):
    ids = [t.pk for t in tasks]
    agg = WorkTaskItem.objects.filter(task_id__in=ids).values("task_id").annotate(n=Count("pk"), d=Count("pk", filter=Q(done=True)))
    m = {a["task_id"]: (a["d"], a["n"]) for a in agg}
    for t in tasks:
        t._progress = m.get(t.pk, (0, 0))
    return tasks


def row(t, user):
    now = timezone.now()
    done_n, all_n = getattr(t, "_progress", None) or _progress([t])[0]._progress
    return {"id": str(t.pk), "documentNo": t.document_no, "title": t.title, "description": t.description, "status": t.status,
            "priority": t.priority, "dueAt": t.due_at, "overdue": t.status in ACTIVE and t.due_at < now,
            "assignee": _person(t.assignee), "assignedBy": _person(t.created_by), "createdAt": t.created_at, "doneAt": t.done_at,
            "project": t.project.code if t.project_id else "", "link": t.link, "linkLabel": t.link_label, "version": t.version,
            "mine": t.assignee_id == user.pk, "can": svc.permitted(user, t), "checklist": {"done": done_n, "total": all_n},
            "startedAt": t.started_at, "closedAt": t.closed_at, "category": t.category, "department": t.department, "progress": t.progress,
            "originalDueAt": t.original_due_at, "parentId": str(t.parent_id) if t.parent_id else None, "proofRequired": t.proof_required,
            "source": t.source, "escalated": t.escalated_level, "grouped": bool(t.group_key), "entityId": str(t.entity_id),
            "lastUpdateAt": t.last_update_at, "subtaskCount": getattr(t, "_subs", None)}


class CreateIn(serializers.Serializer):
    title = serializers.CharField(max_length=200, required=False, allow_blank=True)
    assigneeId = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), source="assignee", required=False)
    assigneeIds = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), many=True, required=False, source="assignees")
    category = serializers.ChoiceField(choices=CATEGORIES, required=False)
    parentId = serializers.PrimaryKeyRelatedField(queryset=WorkTask.objects.all(), required=False, allow_null=True, source="parent")
    proofRequired = serializers.BooleanField(required=False, source="proof_required")
    watcherIds = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), many=True, required=False, source="watchers")
    templateId = serializers.UUIDField(required=False, allow_null=True)
    meetingId = serializers.UUIDField(required=False, allow_null=True)
    dueAt = serializers.DateTimeField(required=False, source="due_at")
    priority = serializers.ChoiceField(choices=PRIORITIES, required=False)
    description = serializers.CharField(required=False, allow_blank=True, max_length=4000)
    projectId = serializers.PrimaryKeyRelatedField(queryset=Project.objects.all(), required=False, allow_null=True, source="project")
    siteId = serializers.PrimaryKeyRelatedField(queryset=Site.objects.all(), required=False, allow_null=True, source="site")
    link = serializers.CharField(required=False, allow_blank=True, max_length=300)
    linkLabel = serializers.CharField(required=False, allow_blank=True, max_length=120, source="link_label")
    checklist = serializers.ListField(child=serializers.CharField(max_length=200, allow_blank=True), required=False, max_length=50)


class ActIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=list(svc.KINDS))
    expectedVersion = serializers.IntegerField()
    note = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    assigneeId = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), required=False)
    progress = serializers.IntegerField(required=False, min_value=0, max_value=100)
    dueAt = serializers.DateTimeField(required=False)
    watcherIds = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), many=True, required=False)


def _qs(user):
    return WorkTask.objects.filter(pk__in=WorkTask.objects.filter(svc.visible_q(user)).values("pk")).select_related("assignee", "created_by", "project")


def _create(u, d):
    """Fills from a template / meeting, then one task per assignee (shared group when many)."""
    tpl_id, meeting_id = d.pop("templateId", None), d.pop("meetingId", None)
    steps = [x for x in d.pop("checklist", []) if x.strip()]
    if tpl_id:
        tpl = TaskTemplate.objects.filter(pk=tpl_id, org_id=u.org_id).first()
        if not tpl:
            raise Http404
        d.setdefault("title", tpl.name)
        d["title"] = d.get("title") or tpl.name
        d.setdefault("category", tpl.category)
        d.setdefault("priority", tpl.priority)
        d["description"] = d.get("description") or tpl.description
        d.setdefault("proof_required", tpl.proof_required)
        if not d.get("due_at"):
            d["due_at"] = svc.default_due() + timedelta(days=max(tpl.days - 1, 0))
        steps = steps or list(tpl.checklist or [])
        d["source"], d["source_ref"] = "template", str(tpl.pk)
    if meeting_id:
        from meetings.models import Event
        from meetings.services import visible as meetings_visible
        ev = meetings_visible(u).filter(pk=meeting_id).first()
        if not ev:
            raise Http404
        d["source"], d["source_ref"] = "meeting", str(ev.pk)
        d["link"], d["link_label"] = d.get("link") or "/calendar", d.get("link_label") or f"Meeting: {ev.title}"[:120]
    for k in ("project", "parent"):
        if d.get(k) is not None and d[k].org_id != u.org_id:
            raise Http404
    if d.get("parent") is not None and not _qs(u).filter(pk=d["parent"].pk).exists():
        raise Http404
    people = d.pop("assignees", None) or ([d.pop("assignee")] if d.get("assignee") else [])
    d.pop("assignee", None)
    if not people:
        raise DomainError("Choose who will do it", field_errors={"assigneeId": ["required"]})
    return svc.create_many(u, people, checklist=steps, **d)


@api_view(["GET", "POST"])
def tasks(request):
    u = request.user
    if request.method == "POST":
        s = CreateIn(data=request.data)
        s.is_valid(raise_exception=True)
        made = _create(u, dict(s.validated_data))
        out = row(_qs(u).get(pk=made[0].pk), u)
        out["created"] = len(made)
        return Response(out, status=201)
    qs = _qs(u)
    box = request.query_params.get("box") or "mine"
    if box == "mine":
        qs = qs.filter(assignee=u)
    elif box == "assigned":
        qs = qs.filter(created_by=u).exclude(assignee=u)
    elif box == "team":
        qs = qs.filter(assignee_id__in=svc.team_ids(u))
    elif box == "watching":
        qs = qs.filter(watchers=u)
    elif box != "all" or not (svc.is_admin(u) or svc.sees_all(u)):
        qs = qs.filter(Q(assignee=u) | Q(created_by=u))
    for k, f in (("category", "category"), ("assigneeId", "assignee_id"), ("projectId", "project_id"), ("department", "department")):
        if request.query_params.get(k):
            qs = qs.filter(**{f: request.query_params[k]})
    if request.query_params.get("parentId"):
        qs = qs.filter(parent_id=request.query_params["parentId"])
    elif request.query_params.get("subtasks") != "1":
        qs = qs.filter(parent__isnull=True)
    from notify.services import ist
    now = timezone.now()
    end_today = ist().replace(hour=23, minute=59, second=59, microsecond=999999)
    counts = qs.aggregate(active=Count("pk", filter=Q(status__in=ACTIVE)), done=Count("pk", filter=Q(status="done")),
                          overdue=Count("pk", filter=Q(status__in=ACTIVE, due_at__lt=now)),
                          today=Count("pk", filter=Q(status__in=ACTIVE, due_at__gte=now, due_at__lte=end_today)),
                          closedWeek=Count("pk", filter=Q(status="closed", closed_at__gte=now - timedelta(days=7))))
    st = request.query_params.get("status") or "active"
    if st == "active":
        qs = qs.filter(status__in=ACTIVE)
    elif st == "board":  # board view: all live work + what was closed in the last 14 days
        qs = qs.filter(Q(status__in=ACTIVE + ["done"]) | Q(status="closed", closed_at__gte=now - timedelta(days=14)))
    elif st == "overdue":
        qs = qs.filter(status__in=ACTIVE, due_at__lt=now)
    elif st == "today":
        qs = qs.filter(status__in=ACTIVE, due_at__gte=now, due_at__lte=end_today)
    elif st in ("done", "closed", "cancelled"):
        qs = qs.filter(status=st)
    elif st == "extension":
        qs = qs.filter(status__in=ACTIVE, extensions__status="pending")
    elif st == "escalated":
        qs = qs.filter(status__in=ACTIVE, escalated_level__gt=0)
    q = (request.query_params.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(document_no__icontains=q) | Q(assignee__first_name__icontains=q) | Q(assignee__last_name__icontains=q))
    qs = qs.order_by("due_at") if st in ("active", "overdue", "today", "board") else qs.order_by("-updated_at")
    rows, nxt = window(request, qs, default=100 if st == "board" else 50, maximum=200)
    rows = _progress(list(rows))
    subs = dict(WorkTask.objects.filter(parent_id__in=[t.pk for t in rows]).exclude(status="cancelled").values("parent_id").annotate(n=Count("pk")).values_list("parent_id", "n"))
    for t in rows:
        t._subs = subs.get(t.pk, 0)
    return Response({"items": [row(t, u) for t in rows], "nextCursor": nxt, "counts": counts,
                     "canAssign": svc.can_assign(u), "isAdmin": svc.is_admin(u), "seesAll": svc.sees_all(u), "hasTeam": bool(svc.team_ids(u)),
                     "pendingExtensions": TaskExtension.objects.filter(status="pending", task__created_by=u).count()})


def detail(t, user):
    out = row(t, user)
    out["updates"] = [{"kind": x.kind, "note": x.note, "at": x.at, "by": svc.name(x.by)} for x in t.updates.select_related("by")]
    out["items"] = [{"id": str(i.pk), "text": i.text, "done": i.done, "doneBy": svc.name(i.done_by) if i.done_by_id else "", "doneAt": i.done_at}
                    for i in t.items.select_related("done_by")]
    out["canEditItems"] = svc.can_edit_items(user, t)
    out["updates"] = [{"kind": x.kind, "note": x.note, "at": x.at, "by": svc.name(x.by), "progress": x.progress} for x in t.updates.select_related("by")]
    out["watchers"] = [_person(w) for w in t.watchers.all()]
    out["extensions"] = [{"id": x.id, "fromDue": x.from_due, "toDue": x.to_due, "reason": x.reason, "status": x.status, "note": x.note,
                          "by": svc.name(x.requested_by), "decidedBy": svc.name(x.decided_by) if x.decided_by_id else "", "at": x.created_at}
                         for x in t.extensions.select_related("requested_by", "decided_by")]
    subs = _progress(list(t.subtasks.exclude(status="cancelled").select_related("assignee", "created_by", "project")))
    out["subtasks"] = [row(x, user) for x in subs]
    out["parent"] = {"id": str(t.parent_id), "title": t.parent.title, "documentNo": t.parent.document_no} if t.parent_id else None
    out["proofCount"] = svc.proof_count(t)
    out["canAttach"] = t.status in ("open", "in_progress", "done") and (user.pk in (t.assignee_id, t.created_by_id) or svc.is_admin(user))
    out["group"] = WorkTask.objects.filter(group_key=t.group_key).exclude(pk=t.pk).count() if t.group_key else 0
    return out


@api_view(["GET"])
def task(request, pk):
    t = _qs(request.user).filter(pk=pk).first()
    if not t:
        raise Http404
    return Response(detail(t, request.user))


@api_view(["POST"])
def act(request, pk):
    t = _qs(request.user).filter(pk=pk).first()
    if not t:
        raise Http404
    s = ActIn(data=request.data)
    s.is_valid(raise_exception=True)
    d = s.validated_data
    svc.act(request.user, t, d["action"], d["expectedVersion"], note=d.get("note", ""), assignee=d.get("assigneeId"),
            progress=d.get("progress"), due_at=d.get("dueAt"), watchers=d.get("watcherIds"))
    return Response(detail(_qs(request.user).get(pk=pk), request.user))


@api_view(["GET"])
def people(request):
    u = request.user
    watch = request.query_params.get("for") == "watch"  # anyone can be kept informed (director, PM, client-facing person)
    if getattr(u, "party_id", None) or (not watch and not svc.can_assign(u)):
        raise Forbidden("Only admins and managers can assign work")
    qs = User.objects.filter(org_id=u.org_id, is_active=True, party_id__isnull=True)
    q = (request.query_params.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(username__icontains=q) | Q(job_title__icontains=q))
    recent = list(WorkTask.objects.filter(created_by=u).order_by("-created_at").values_list("assignee_id", flat=True)[:30])
    order = {pk: i for i, pk in enumerate(dict.fromkeys(recent))}
    from iam.authz import Authz
    people = sorted(qs[:200], key=lambda p: (order.get(p.pk, 999), svc.name(p).lower()))
    out = []
    for p in [p for p in people if watch or svc.can_assign_to(u, p)][:60]:
        r = sorted(Authz(p).roles())
        out.append({**_person(p), "role": r[0].replace("_", " ").title() if r else "", "recent": p.pk in order, "self": p.pk == u.pk, "level": svc.level(p)})
    return Response({"items": out})


class ItemsIn(serializers.Serializer):
    texts = serializers.ListField(child=serializers.CharField(max_length=200, allow_blank=True), min_length=1, max_length=50)


class ItemIn(serializers.Serializer):
    done = serializers.BooleanField(required=False)
    text = serializers.CharField(required=False, max_length=200, allow_blank=True)


def _task_or_404(user, pk):
    t = _qs(user).filter(pk=pk).first()
    if not t:
        raise Http404
    return t


@api_view(["POST"])
def items(request, pk):
    t = _task_or_404(request.user, pk)
    s = ItemsIn(data=request.data)
    s.is_valid(raise_exception=True)
    svc.add_items(request.user, t, s.validated_data["texts"])
    return Response(detail(_qs(request.user).get(pk=pk), request.user), status=201)


@api_view(["PATCH", "DELETE"])
def item(request, pk, item_id):
    t = _task_or_404(request.user, pk)
    it = WorkTaskItem.objects.filter(task=t, pk=item_id).first()
    if not it:
        raise Http404
    if request.method == "DELETE":
        svc.delete_item(request.user, t, it)
    else:
        s = ItemIn(data=request.data)
        s.is_valid(raise_exception=True)
        svc.set_item(request.user, t, it, **s.validated_data)
    return Response(detail(_qs(request.user).get(pk=pk), request.user))


# ---- WT-2: dashboard, templates, repeating duties -----------------------------------------------------------------
def _period(request):
    from notify.services import ist
    import datetime as _dt
    today = ist().date()
    try:
        d1 = _dt.date.fromisoformat(request.query_params.get("to") or today.isoformat())
        d0 = _dt.date.fromisoformat(request.query_params.get("from") or (d1 - _dt.timedelta(days=30)).isoformat())
    except ValueError:
        raise DomainError("Dates must be YYYY-MM-DD")
    if d0 > d1 or (d1 - d0).days > 400:
        raise DomainError("Choose a period up to 13 months")
    return d0, d1


@api_view(["GET"])
def dashboard(request):
    u = request.user
    if getattr(u, "party_id", None):
        raise Forbidden("Tasks are for Apicon staff")
    from .automation import dashboard as build
    d0, d1 = _period(request)
    return Response(build(u, d0, d1))


def tpl_row(x):
    return {"id": str(x.pk), "name": x.name, "category": x.category, "description": x.description, "priority": x.priority, "days": x.days,
            "checklist": x.checklist, "proofRequired": x.proof_required, "createdBy": svc.name(x.created_by), "mine": None}


class TemplateIn(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    category = serializers.ChoiceField(choices=CATEGORIES, required=False)
    description = serializers.CharField(max_length=4000, required=False, allow_blank=True)
    priority = serializers.ChoiceField(choices=PRIORITIES, required=False)
    days = serializers.IntegerField(min_value=1, max_value=365, required=False)
    checklist = serializers.ListField(child=serializers.CharField(max_length=200, allow_blank=True), required=False, max_length=50)
    proofRequired = serializers.BooleanField(required=False, source="proof_required")


def _assigner(u):
    if not svc.can_assign(u):
        raise Forbidden("Only admins and managers can do this")


@api_view(["GET", "POST"])
def templates(request):
    u = request.user
    if request.method == "POST":
        _assigner(u)
        s = TemplateIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        d["checklist"] = [x.strip() for x in d.get("checklist", []) if x.strip()]
        x = TaskTemplate.objects.create(org_id=u.org_id, created_by=u, **d)
        return Response(tpl_row(x), status=201)
    return Response({"items": [tpl_row(x) for x in TaskTemplate.objects.filter(org_id=u.org_id).select_related("created_by")]})


@api_view(["PATCH", "DELETE"])
def template(request, pk):
    u = request.user
    x = TaskTemplate.objects.filter(pk=pk, org_id=u.org_id).first()
    if not x:
        raise Http404
    if x.created_by_id != u.pk and not svc.is_admin(u):
        raise Forbidden("Only who made it (or an admin) can change it")
    if request.method == "DELETE":
        x.delete()
        return Response(status=204)
    s = TemplateIn(data=request.data, partial=True)
    s.is_valid(raise_exception=True)
    for k, v in s.validated_data.items():
        setattr(x, k, [c.strip() for c in v if c.strip()] if k == "checklist" else v)
    x.save()
    return Response(tpl_row(x))


def rec_row(x):
    return {"id": str(x.pk), "title": x.title, "description": x.description, "category": x.category, "priority": x.priority, "freq": x.freq,
            "weekday": x.weekday, "dayOfMonth": x.day_of_month, "month": x.month, "dueTime": x.due_time, "leadDays": x.lead_days,
            "checklist": x.checklist, "proofRequired": x.proof_required, "active": x.active, "nextDue": x.next_due, "lastSpawned": x.last_spawned,
            "assignees": [_person(a) for a in x.assignees.all()], "project": x.project.code if x.project_id else "", "createdBy": svc.name(x.created_by),
            "projectId": str(x.project_id) if x.project_id else None}


class RecurrenceIn(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    description = serializers.CharField(max_length=4000, required=False, allow_blank=True)
    category = serializers.ChoiceField(choices=CATEGORIES, required=False)
    priority = serializers.ChoiceField(choices=PRIORITIES, required=False)
    assigneeIds = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), many=True)
    freq = serializers.ChoiceField(choices=FREQS)
    weekday = serializers.IntegerField(min_value=0, max_value=6, required=False, allow_null=True)
    dayOfMonth = serializers.IntegerField(min_value=1, max_value=31, required=False, allow_null=True, source="day_of_month")
    month = serializers.IntegerField(min_value=1, max_value=12, required=False, allow_null=True)
    dueTime = serializers.TimeField(required=False, source="due_time")
    leadDays = serializers.IntegerField(min_value=0, max_value=30, required=False, source="lead_days")
    checklist = serializers.ListField(child=serializers.CharField(max_length=200, allow_blank=True), required=False, max_length=50)
    proofRequired = serializers.BooleanField(required=False, source="proof_required")
    projectId = serializers.PrimaryKeyRelatedField(queryset=Project.objects.all(), required=False, allow_null=True, source="project")
    active = serializers.BooleanField(required=False)


def _rec_save(u, x, d, people):
    from notify.services import ist
    from .automation import first_due
    if d.get("project") is not None and d["project"].org_id != u.org_id:
        raise Http404
    for p in people:
        svc._assignee_ok(u, p)
    if "checklist" in d:
        d["checklist"] = [c.strip() for c in d["checklist"] if c.strip()]
    for k, v in d.items():
        setattr(x, k, v)
    if not x.entity_id:
        x.entity = x.project.entity if x.project_id else LegalEntity.objects.filter(org_id=u.org_id).order_by("code").first()
    x.next_due = first_due(x, ist().date())
    x.save()
    if people:
        x.assignees.set(people)
    return x


@api_view(["GET", "POST"])
def recurring(request):
    u = request.user
    if request.method == "POST":
        _assigner(u)
        s = RecurrenceIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        people = d.pop("assigneeIds")
        if not people:
            raise DomainError("Choose who will do it", field_errors={"assigneeIds": ["required"]})
        x = _rec_save(u, TaskRecurrence(org_id=u.org_id, created_by=u), d, people)
        return Response(rec_row(x), status=201)
    qs = TaskRecurrence.objects.filter(org_id=u.org_id).select_related("created_by", "project").prefetch_related("assignees")
    if not (svc.is_admin(u) or svc.sees_all(u)):
        qs = qs.filter(Q(created_by=u) | Q(assignees=u)).distinct()
    return Response({"items": [rec_row(x) for x in qs]})


@api_view(["PATCH", "DELETE"])
def recurrence(request, pk):
    u = request.user
    x = TaskRecurrence.objects.filter(pk=pk, org_id=u.org_id).first()
    if not x:
        raise Http404
    if x.created_by_id != u.pk and not svc.is_admin(u):
        raise Forbidden("Only who set it up (or an admin) can change it")
    if request.method == "DELETE":
        x.active = False  # history stays: tasks already made keep their link
        x.save(update_fields=["active"])
        return Response(status=204)
    s = RecurrenceIn(data=request.data, partial=True)
    s.is_valid(raise_exception=True)
    d = dict(s.validated_data)
    people = d.pop("assigneeIds", None) or []
    return Response(rec_row(_rec_save(u, x, d, people)))


@api_view(["GET"])
def person(request, pk):
    """Appraisal record of one person (self, their managers up the chain, HR and management)."""
    u = request.user
    target = User.objects.filter(pk=pk, org_id=u.org_id).first()
    if not target:
        raise Http404
    from iam.authz import Authz
    hr = bool(Authz(u).roles() & {"HR_ADMIN", "HR_MANAGER"})
    if not (target.pk == u.pk or svc.is_admin(u) or svc.sees_all(u) or hr or target.pk in svc.team_ids(u)):
        raise Http404
    from .automation import person_summary
    d0, d1 = _period(request)
    return Response({"person": _person(target), "from": d0, "to": d1, **person_summary(target, d0, d1)})


# ---- personal to-do ------------------------------------------------------------------------------------------------
def todo_row(i):
    return {"id": str(i.id), "text": i.text, "note": i.note, "dueDate": i.due_date, "important": i.important, "done": i.done,
            "doneAt": i.done_at, "createdAt": i.created_at}


class TodoIn(serializers.Serializer):
    text = serializers.CharField(max_length=300, required=False, allow_blank=True)
    note = serializers.CharField(max_length=4000, required=False, allow_blank=True)
    dueDate = serializers.DateField(required=False, allow_null=True, source="due_date")
    important = serializers.BooleanField(required=False)
    done = serializers.BooleanField(required=False)


def _external(user):
    if getattr(user, "party_id", None):
        raise Forbidden("To-do list is for Apicon staff")


@api_view(["GET", "POST"])
def todos(request):
    u = request.user
    _external(u)
    if request.method == "POST":
        s = TodoIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        i = svc.todo_add(u, text=d.get("text", ""), due_date=d.get("due_date"), important=d.get("important", False), note=d.get("note", ""))
        return Response(todo_row(i), status=201)
    from notify.services import ist
    open_ = list(TodoItem.objects.filter(user=u, done=False)[:svc.TODO_LIMIT])
    done = list(TodoItem.objects.filter(user=u, done=True).order_by("-done_at")[:50])
    today = ist().date()
    return Response({"items": [todo_row(i) for i in open_ + done], "today": today,
                     "counts": {"open": len(open_), "today": sum(1 for i in open_ if i.due_date and i.due_date <= today),
                                "important": sum(1 for i in open_ if i.important), "done": TodoItem.objects.filter(user=u, done=True).count()}})


def _todo(user, pk):
    i = TodoItem.objects.filter(user=user, pk=pk).first()  # only ever the owner's own items
    if not i:
        raise Http404
    return i


@api_view(["PATCH", "DELETE"])
def todo(request, pk):
    _external(request.user)
    i = _todo(request.user, pk)
    if request.method == "DELETE":
        i.delete()
        return Response(status=204)
    s = TodoIn(data=request.data, partial=True)
    s.is_valid(raise_exception=True)
    return Response(todo_row(svc.todo_update(request.user, i, s.validated_data)))


@api_view(["POST"])
def todos_clear_done(request):
    _external(request.user)
    n, _ = TodoItem.objects.filter(user=request.user, done=True).delete()
    return Response({"deleted": n})


class TodoAssignIn(serializers.Serializer):
    assigneeId = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())
    dueAt = serializers.DateTimeField(required=False)


@api_view(["POST"])
def todo_assign(request, pk):
    _external(request.user)
    i = _todo(request.user, pk)
    s = TodoAssignIn(data=request.data)
    s.is_valid(raise_exception=True)
    t = svc.todo_to_task(request.user, i, s.validated_data["assigneeId"], s.validated_data.get("dueAt"))
    return Response(row(_qs(request.user).get(pk=t.pk), request.user), status=201)
