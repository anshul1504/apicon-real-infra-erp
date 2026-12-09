from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from iam import modules
from iam.authz import Authz
from workflow import engine


@extend_schema(responses=serializers.DictField())
@api_view(["GET"])
def me(request):
    u = request.user
    a = Authz(u)
    roles = sorted(a.roles())
    return Response({"id": str(u.pk), "username": u.username, "name": u.get_full_name() or u.username,
                     "email": u.email, "has_avatar": bool(u.avatar), "version": u.version, "roles": roles, "modules": modules.for_roles(roles), "language": u.preferred_language,
                     "displayTimeZone": settings.DISPLAY_TIME_ZONE})


@extend_schema(responses=serializers.ListField())
@api_view(["GET"])
def contexts(request):
    """GET /contexts — authorised entity → project → site tree (ORG-01, AI-03 list_contexts)."""
    return Response({"items": Authz(request.user).contexts()})


@extend_schema(responses=serializers.ListField())
@api_view(["GET"])
def my_approvals(request):
    items = []
    for task, doc in engine.inbox(request.user):
        items.append({
            "taskId": str(task.pk), "stage": task.stage_name, "dueAt": task.due_at,
            "resource": task.instance.resource, "recordId": str(doc.pk), "documentNo": doc.document_no,
            "link": engine.record_link(task.instance.resource, doc.pk),
            "title": getattr(doc, "legal_name", "") or getattr(doc, "purpose", ""),
            "status": doc.status, "version": doc.version, "projectId": str(doc.project_id or ""),
            "projectIds": sorted({str(p) for p in (doc.project_id, getattr(doc, 'destination_project_id', None), getattr(doc, 'origin_project_id', None)) if p}),
            "submittedBy": task.instance.submitted_by.get_full_name() or task.instance.submitted_by.username,
            "submittedAt": task.instance.submitted_at,
        })
    return Response({"items": items, "nextCursor": None})


@extend_schema(responses=serializers.DictField())
@api_view(["GET"])
def letterhead(request):
    """GET /letterhead?entity=|project= — company block for printed documents (name, address, GSTIN, PAN) of an entity in the user's org."""
    from core.models import LegalEntity as Entity, Project
    q = request.query_params
    e = None
    try:
        if q.get("entity"):
            e = Entity.objects.filter(pk=q["entity"], org=request.user.org).first()
        elif q.get("project"):
            p = Project.objects.filter(pk=q["project"], org=request.user.org).select_related("entity").first()
            e = p.entity if p else None
    except Exception:
        e = None
    if not e:
        from django.http import Http404
        raise Http404
    return Response({"name": e.name, "address": e.address, "city": e.city, "state": e.state, "pincode": e.pincode, "gstin": e.gstin, "pan": e.pan})
