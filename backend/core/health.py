"""GET /api/v1/health — load balancer / uptime probe: database and Redis reachable. No data, no auth."""
from django.conf import settings
from django.db import connection
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([])
def health(request):
    out, ok = {}, True
    try:
        with connection.cursor() as c:
            c.execute("SELECT 1")
        out["db"] = "ok"
    except Exception:
        out["db"], ok = "down", False
    try:
        import redis
        redis.Redis.from_url(settings.CELERY_BROKER_URL, socket_connect_timeout=2).ping()
        out["redis"] = "ok"
    except Exception:
        out["redis"], ok = "down", False
    return Response({"status": "ok" if ok else "degraded", **out}, status=200 if ok else 503)
