"""Work tasks API.

GET  /work-tasks?box=mine|assigned|all&status=active|done|closed|all&q=   list + counts
POST /work-tasks                                                       assign (title, assigneeId; dueAt/priority/… optional)
GET  /work-tasks/{id}                                                  detail + update log
POST /work-tasks/{id}/act  {action, expectedVersion, note?, assigneeId?}
GET  /work-tasks/people?q=                                             people who can be assigned (recent first)
"""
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
from .models import ACTIVE, PRIORITIES, WorkTask


def _person(u):
    return {"id": str(u.pk), "name": svc.name(u), "jobTitle": getattr(u, "job_title", "") or ""} if u else None


def row(t, user):
    now = timezone.now()
    return {"id": str(t.pk), "documentNo": t.document_no, "title": t.title, "description": t.description, "status": t.status,
            "priority": t.priority, "dueAt": t.due_at, "overdue": t.status in ACTIVE and t.due_at < now,
            "assignee": _person(t.assignee), "assignedBy": _person(t.created_by), "createdAt": t.created_at, "doneAt": t.done_at,
            "project": t.project.code if t.project_id else "", "link": t.link, "linkLabel": t.link_label, "version": t.version,
            "mine": t.assignee_id == user.pk, "can": svc.permitted(user, t)}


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
        t = svc.create(u, **d)
        return Response(row(_qs(u).get(pk=t.pk), u), status=201)
    qs = _qs(u)
    box = request.query_params.get("box") or "mine"
    if box == "mine":
        qs = qs.filter(assignee=u)
    elif box == "assigned":
        qs = qs.filter(created_by=u).exclude(assignee=u)
    elif box != "all" or not svc.is_admin(u):
        qs = qs.filter(Q(assignee=u) | Q(created_by=u))
    counts = qs.aggregate(active=Count("pk", filter=Q(status__in=ACTIVE)), done=Count("pk", filter=Q(status="done")),
                          overdue=Count("pk", filter=Q(status__in=ACTIVE, due_at__lt=timezone.now())))
    st = request.query_params.get("status") or "active"
    if st == "active":
        qs = qs.filter(status__in=ACTIVE)
    elif st in ("done", "closed", "cancelled"):
        qs = qs.filter(status=st)
    q = (request.query_params.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(document_no__icontains=q) | Q(assignee__first_name__icontains=q) | Q(assignee__last_name__icontains=q))
    qs = qs.order_by("due_at") if st == "active" else qs.order_by("-updated_at")
    rows, nxt = window(request, qs, default=50, maximum=200)
    return Response({"items": [row(t, u) for t in rows], "nextCursor": nxt, "counts": counts,
                     "canAssign": svc.can_assign(u), "isAdmin": svc.is_admin(u)})


def detail(t, user):
    out = row(t, user)
    out["updates"] = [{"kind": x.kind, "note": x.note, "at": x.at, "by": svc.name(x.by)} for x in t.updates.select_related("by")]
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
