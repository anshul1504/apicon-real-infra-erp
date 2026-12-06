"""API-01 error envelope: {code, message, fieldErrors, traceId, retryable}."""
from django.core.exceptions import PermissionDenied, ValidationError as DjangoValidationError
from django.db import IntegrityError
from django.http import Http404
from rest_framework import exceptions as drf
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_handler

from core.middleware import trace_id_var
from core.services import DomainError


def _body(code, message, status, field_errors=None, retryable=False):
    return Response(
        {"code": code, "message": message, "fieldErrors": field_errors or {}, "traceId": trace_id_var.get(),
         "retryable": retryable},
        status=status,
    )


def exception_handler(exc, context):
    if isinstance(exc, DomainError):
        return _body(exc.code, exc.message, exc.status, exc.field_errors)
    if isinstance(exc, DjangoValidationError):
        fe = exc.message_dict if hasattr(exc, "error_dict") else {"non_field": exc.messages}
        return _body("VALIDATION_FAILED", "Validation failed", 422, fe)
    if isinstance(exc, IntegrityError):
        return _body("DUPLICATE", "Conflicts with an existing record", 409)
    if isinstance(exc, Http404):
        return _body("NOT_FOUND", "Not found", 404)
    if isinstance(exc, PermissionDenied):
        return _body("FORBIDDEN", "You do not have permission for this action", 403)
    resp = drf_handler(exc, context)
    if resp is None:
        return None
    if isinstance(exc, drf.ValidationError):
        data = exc.detail if isinstance(exc.detail, dict) else {"non_field": exc.detail}
        return _body("VALIDATION_FAILED", "Validation failed", 422, data)
    if isinstance(exc, drf.NotAuthenticated | drf.AuthenticationFailed):
        return _body("UNAUTHENTICATED", str(exc.detail), 401)
    if isinstance(exc, drf.PermissionDenied):
        return _body("FORBIDDEN", str(exc.detail), 403)
    if isinstance(exc, drf.NotFound):
        return _body("NOT_FOUND", "Not found", 404)
    if isinstance(exc, drf.Throttled):
        return _body("THROTTLED", str(exc.detail), 429, retryable=True)
    return _body(getattr(exc, "default_code", "ERROR").upper(), str(getattr(exc, "detail", exc)), resp.status_code)
