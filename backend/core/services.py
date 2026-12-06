"""Shared domain services: numbering, audit, outbox, version checks."""
from datetime import date

from django.db import transaction
from django.utils import timezone

from .middleware import trace_id_var
from .models import AuditEvent, NumberSequence, OutboxEvent, NumberingRule


class DomainError(Exception):
    status = 422
    code = "VALIDATION_FAILED"

    def __init__(self, message, code=None, field_errors=None, status=None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status:
            self.status = status
        self.field_errors = field_errors or {}


class StaleVersion(DomainError):
    status = 409
    code = "STALE_VERSION"


class Forbidden(DomainError):
    status = 403
    code = "FORBIDDEN"


def fiscal_year(d: date, start_month: int = 4) -> str:
    """Configured fiscal year; default Indian Apr–Mar, e.g. 2026-27."""
    start = d.year if d.month >= start_month else d.year - 1
    return str(start) if start_month == 1 else f"{start}-{str(start + 1)[-2:]}"


def business_date():
    """Today's business date in the display zone (IST). Storage stays UTC, so plain timezone.localdate() would be the
    UTC date and lag IST between 00:00 and 05:30 (rejecting today's challans/invoices, wrong FY on 1 April)."""
    from zoneinfo import ZoneInfo
    from django.conf import settings
    return timezone.localdate(timezone=ZoneInfo(settings.DISPLAY_TIME_ZONE))


def next_document_no(entity, doc_type: str, on: date | None = None) -> str:
    on = on or business_date()
    fy = fiscal_year(on, entity.org.financial_year_start_month)
    with transaction.atomic():
        seq, _ = NumberSequence.objects.select_for_update().get_or_create(
            entity=entity, doc_type=doc_type, fiscal_year=fy
        )
        seq.last_value += 1
        seq.save(update_fields=["last_value"])
    rule = NumberingRule.objects.filter(entity=entity, doc_type=doc_type, is_active=True).first()
    prefix, padding = (rule.prefix, rule.padding) if rule else (doc_type, 5)
    return f"{prefix}/{entity.code}/{fy}/{seq.last_value:0{padding}d}"


def audit(action, obj=None, *, actor=None, role="", reason="", data=None, object_type=None, object_id=None,
          on_behalf_of=None, org_id=None):
    return AuditEvent.objects.create(
        org_id=org_id or getattr(obj, "org_id", None),
        entity_id=getattr(obj, "entity_id", None),
        actor=actor,
        effective_role=role or "",
        on_behalf_of=on_behalf_of,
        action=action,
        object_type=object_type or (obj._meta.label_lower if obj is not None else ""),
        object_id=str(object_id or getattr(obj, "pk", "")),
        object_version=getattr(obj, "version", None),
        reason=reason or "",
        data=data or {},
        trace_id=trace_id_var.get(),
    )


def emit(topic: str, source_event_id: str, payload: dict):
    """Write an outbox event; unique source_event_id makes consumers idempotent."""
    obj, _ = OutboxEvent.objects.get_or_create(
        source_event_id=source_event_id, defaults={"topic": topic, "payload": payload}
    )
    return obj


def check_version(obj, expected_version):
    if expected_version is None:
        raise DomainError("expectedVersion is required", field_errors={"expectedVersion": ["required"]})
    try:
        if isinstance(expected_version, bool): raise ValueError
        version = int(expected_version)
        if version < 1: raise ValueError
    except (ValueError, TypeError):
        raise DomainError("expectedVersion must be a positive integer", field_errors={"expectedVersion": ["Invalid version"]})
    if version != obj.version:
        raise StaleVersion(f"Record is at version {obj.version}, not {expected_version}")


def bump(obj, user, fields=()):
    obj.version += 1
    obj.updated_by = user
    obj.save(update_fields=["version", "updated_by", "updated_at", *fields])
