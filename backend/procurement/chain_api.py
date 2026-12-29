from django.http import Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from iam.authz import Authz

from .chain import MODEL, chain


@extend_schema(parameters=[OpenApiParameter("type", str), OpenApiParameter("id", str)], responses=serializers.DictField())
@api_view(["GET"])
def document_chain(request):
    """GET /procurement/chain?type=<resource>&id=<uuid> — linked purchase documents and the next step buttons."""
    kind, pk = request.query_params.get("type", ""), request.query_params.get("id", "")
    model = MODEL.get(kind)
    if not model:
        raise Http404
    try:
        obj = model.objects.filter(pk=pk, org_id=request.user.org_id).first()
    except Exception:
        obj = None
    authz = Authz(request.user)
    if not obj or not authz.can(model.RESOURCE, "view", obj).allowed:
        raise Http404
    return Response(chain(authz, kind, obj))
