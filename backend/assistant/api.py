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
