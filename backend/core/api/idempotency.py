"""API-03 Idempotency-Key handling for create commands."""
import hashlib
import json
from functools import wraps

from django.db import IntegrityError, transaction
from rest_framework.response import Response
from rest_framework.renderers import JSONRenderer

from core.models import IdempotencyRecord
from core.services import DomainError


def _hash(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def idempotent(view_fn):
    """Decorate a DRF view method. Replays the stored response for a repeat key + identical payload."""

    @wraps(view_fn)
    def wrapper(self, request, *args, **kwargs):
        key = request.headers.get("Idempotency-Key")
        if not key:
            return view_fn(self, request, *args, **kwargs)
        scope = f"{request.method} {request.path}"
        h = _hash(request.data)
        existing = IdempotencyRecord.objects.filter(user=request.user, key=key).first()
        if existing:
            if existing.request_hash != h or existing.scope != scope:
                raise DomainError("Idempotency-Key reused with a different request", code="IDEMPOTENCY_CONFLICT",
                                  status=409)
            if existing.response_status is not None:
                return Response(existing.response_body, status=existing.response_status)
            raise DomainError("Original request still in progress", code="IN_PROGRESS", status=409)
        with transaction.atomic():
            try:
                with transaction.atomic():
                    rec = IdempotencyRecord.objects.create(user=request.user, key=key, scope=scope, request_hash=h)
            except IntegrityError:
                raise DomainError("Concurrent request with same key", code="IN_PROGRESS", status=409)
            response = view_fn(self, request, *args, **kwargs)
            if response.status_code < 500:
                rec.response_status = response.status_code
                rec.response_body = json.loads(JSONRenderer().render(response.data))
                rec.save(update_fields=["response_status", "response_body"])
            return response

    return wrapper
