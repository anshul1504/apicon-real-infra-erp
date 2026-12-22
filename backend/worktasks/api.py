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
from core.models import Project, Site
from core.services import Forbidden
from iam.models import User

from . import services as svc
from .models import ACTIVE, PRIORITIES, TodoItem, WorkTask, WorkTaskItem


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
            "startedAt": t.started_at, "closedAt": t.closed_at}


class CreateIn(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    assigneeId = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), source="assignee")
    dueAt = serializers.DateTimeField(required=False, source="due_at")
    priority = serializers.ChoiceField(choices=PRIORITIES, required=False)
    description = serializers.CharField(required=False, allow_blank=True, max_length=4000)
    projectId = serializers.PrimaryKeyRelatedField(queryset=Project.objects.all(), required=False, allow_null=True, source="project")
    siteId = serializers.PrimaryKeyRelatedField(queryset=Site.objects.all(), required=False, allow_null=True, source="site")
    link = serializers.CharField(required=False, allow_blank=True, max_length=300)
    linkLabel = serializers.CharField(required=False, allow_blank=True, max_length=120, source="link_label")
    checklist = serializers.ListField(child=serializers.CharField(max_length=200, allow_blank=True), required=False, max_length=50)


class ActIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=["start", "done", "reopen", "close", "cancel", "reassign", "comment"])
    expectedVersion = serializers.IntegerField()
    note = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    assigneeId = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), required=False)


def _qs(user):
    return WorkTask.objects.filter(svc.visible_q(user)).select_related("assignee", "created_by", "project")


@api_view(["GET", "POST"])
def tasks(request):
    u = request.user
    if request.method == "POST":
        s = CreateIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        if d.get("project") and d["project"].org_id != u.org_id:
            raise Http404
        steps = [x for x in d.pop("checklist", []) if x.strip()]
        t = svc.create(u, **d)
        if steps:
            svc.add_items(u, t, steps)
        return Response(row(_qs(u).get(pk=t.pk), u), status=201)
    qs = _qs(u)
    box = request.query_params.get("box") or "mine"
    if box == "mine":
        qs = qs.filter(assignee=u)
    elif box == "assigned":
        qs = qs.filter(created_by=u).exclude(assignee=u)
    elif box != "all" or not svc.is_admin(u):
        qs = qs.filter(Q(assignee=u) | Q(created_by=u))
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
    q = (request.query_params.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(document_no__icontains=q) | Q(assignee__first_name__icontains=q) | Q(assignee__last_name__icontains=q))
    qs = qs.order_by("due_at") if st in ("active", "overdue", "today", "board") else qs.order_by("-updated_at")
    rows, nxt = window(request, qs, default=100 if st == "board" else 50, maximum=200)
    rows = _progress(list(rows))
    return Response({"items": [row(t, u) for t in rows], "nextCursor": nxt, "counts": counts,
                     "canAssign": svc.can_assign(u), "isAdmin": svc.is_admin(u)})


def detail(t, user):
    out = row(t, user)
    out["updates"] = [{"kind": x.kind, "note": x.note, "at": x.at, "by": svc.name(x.by)} for x in t.updates.select_related("by")]
    out["items"] = [{"id": str(i.pk), "text": i.text, "done": i.done, "doneBy": svc.name(i.done_by) if i.done_by_id else "", "doneAt": i.done_at}
                    for i in t.items.select_related("done_by")]
    out["canEditItems"] = svc.can_edit_items(user, t)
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
    svc.act(request.user, t, d["action"], d["expectedVersion"], note=d.get("note", ""), assignee=d.get("assigneeId"))
    return Response(detail(_qs(request.user).get(pk=pk), request.user))


@api_view(["GET"])
def people(request):
    u = request.user
    if not svc.can_assign(u):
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
    for p in [p for p in people if svc.can_assign_to(u, p)][:60]:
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
