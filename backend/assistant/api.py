"""POST /api/v1/assistant/chat — in-app assistant (SRS AI-01..03)."""
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.services import audit
from iam import otp

from . import gateway


class Msg(serializers.Serializer):
    role = serializers.ChoiceField(choices=["user", "assistant"])
    content = serializers.CharField(max_length=4000, trim_whitespace=False)


class ChatIn(serializers.Serializer):
    messages = Msg(many=True)
    where = serializers.CharField(required=False, allow_blank=True, max_length=200)


@extend_schema(request=ChatIn, responses=serializers.DictField())
@api_view(["POST"])
def chat(request):
    s = ChatIn(data=request.data)
    s.is_valid(raise_exception=True)
    otp.rate_limit(f"assistant:{request.user.pk}", 30, 300)  # 30 questions / 5 min per user
    out = gateway.reply(request.user, s.validated_data["messages"], {"where": s.validated_data.get("where", "")})
    audit("assistant.chat", object_type="iam.user", object_id=str(request.user.pk), actor=request.user,
          data={"provider": out["provider"], "tools": out["toolsUsed"]})
    return Response(out)


@extend_schema(responses=serializers.DictField())
@api_view(["GET"])
def status(request):
    from django.conf import settings
    return Response({"ai": bool(settings.ANTHROPIC_API_KEY), "model": settings.ASSISTANT_MODEL if settings.ANTHROPIC_API_KEY else None})


@extend_schema(responses=serializers.DictField())
@api_view(["GET"])
def draft(request, pk):
    """AI-03 review link target: the ERP form loads the assistant draft (owner + signed, 30-minute token + version)."""
    from core.services import DomainError
    from .contracts import open_review
    d, err = open_review(request.user, pk, request.query_params.get("t", ""))
    if err:
        raise DomainError({"LINK_EXPIRED": "This assistant link has expired — ask Ask Span to prepare it again.",
                           "DRAFT_CLOSED": "This draft was already used.", "VERSION_MISMATCH": "The draft changed — ask for a new link."}
                          .get(err, "This assistant link is not valid for you."), code=err, status=410 if err == "LINK_EXPIRED" else 404)
    from core.models import Project, Site
    p = Project.objects.filter(pk=d.project_id).first()
    st = Site.objects.filter(pk=d.site_id).first()
    return Response({"id": str(d.pk), "type": d.type, "version": d.version, "fields": d.fields, "provenance": d.provenance,
                     "evidenceIds": d.evidence_ids, "project": {"id": str(p.pk), "code": p.code, "name": p.name} if p else None,
                     "site": {"id": str(st.pk), "code": st.code, "name": st.name} if st else None})


class UsedIn(serializers.Serializer):
    recordId = serializers.UUIDField()


@extend_schema(request=UsedIn, responses=serializers.DictField())
@api_view(["POST"])
def draft_used(request, pk):
    """Called by the form after the person saved the ERP record; closes the draft so the link cannot be reused."""
    from .models import AssistantDraft
    s = UsedIn(data=request.data)
    s.is_valid(raise_exception=True)
    n = AssistantDraft.objects.filter(pk=pk, user=request.user, status="open").update(status="used", record_id=s.validated_data["recordId"])
    audit("assistant.draft_used", object_type="assistant.draft", object_id=str(pk), actor=request.user,
          data={"recordId": str(s.validated_data["recordId"])}) if n else None
    return Response({"ok": bool(n)})
