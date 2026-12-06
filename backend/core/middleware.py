import uuid
from contextvars import ContextVar

trace_id_var: ContextVar[str] = ContextVar("trace_id", default="")


class TraceIdMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        tid = request.headers.get("X-Trace-Id") or uuid.uuid4().hex
        token = trace_id_var.set(tid)
        try:
            response = self.get_response(request)
            response["X-Trace-Id"] = tid
            return response
        finally:
            trace_id_var.reset(token)
