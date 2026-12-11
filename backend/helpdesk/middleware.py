"""IT-04 health telemetry. Records only abnormal API requests (5xx, slow, 401, 403) with the trace id; never request bodies.

Runs inside TraceIdMiddleware so the response trace id is known. A failure to record never affects the response.
"""
import logging
import re
import time

from django.conf import settings

from core.middleware import trace_id_var

log = logging.getLogger(__name__)
ID_RE = re.compile(r'/(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32}|\d+)(?=/|$)', re.I)


def route_of(path):
    return ID_RE.sub('/:id', path)[:300]


def classify(status, duration_ms):
    if status >= 500: return 'server_error'
    if status == 401: return 'auth_failure'
    if status == 403: return 'permission_denied'
    if duration_ms >= getattr(settings, 'HEALTH_SLOW_MS', 2000): return 'slow_request'
    return None


class HealthMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = time.monotonic()
        request._health_error = ''
        response = self.get_response(request)
        try:
            if request.path.startswith('/api/'):
                ms = int((time.monotonic() - start) * 1000)
                kind = classify(response.status_code, ms)
                if kind: record(request, response.status_code, ms, kind)
        except Exception:  # telemetry must never break a request
            log.exception('health telemetry not recorded')
        return response

    def process_exception(self, request, exception):
        # exception type + code location only: messages can carry business values IT support must not see
        tb = exception.__traceback__
        while tb and tb.tb_next: tb = tb.tb_next
        where = f' at {tb.tb_frame.f_code.co_filename.rsplit("/backend/", 1)[-1]}:{tb.tb_lineno}' if tb else ''
        request._health_error = f'{type(exception).__name__}{where}'[:300]
        return None


def record(request, status, ms, kind):
    from .models import HealthEvent
    user = getattr(request, 'user', None)
    uid = user.pk if user is not None and getattr(user, 'is_authenticated', False) else None
    org = getattr(user, 'org_id', None) if uid else None
    HealthEvent.objects.create(kind=kind, method=request.method[:8], path=request.path[:300], route=route_of(request.path), status=status,
                               duration_ms=ms, trace_id=trace_id_var.get()[:64], user_id=uid, org_id=org,
                               error=getattr(request, '_health_error', '') if kind == 'server_error' else '')
