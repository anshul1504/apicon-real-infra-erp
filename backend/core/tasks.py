from celery import shared_task
from django.db import transaction
from django.utils import timezone

from .models import OutboxEvent

MAX_ATTEMPTS = 5
HANDLERS = {}  # topic -> callable(payload); modules register consumers here


def register(topic):
    def deco(fn):
        HANDLERS.setdefault(topic, []).append(fn)
        return fn
    return deco


@shared_task
def dispatch_outbox(batch=100):
    ids = list(OutboxEvent.objects.filter(processed_at__isnull=True, dead=False).order_by("id")
               .values_list("id", flat=True)[:batch])
    for event_id in ids:
        with transaction.atomic():
            ev = OutboxEvent.objects.select_for_update(skip_locked=True).filter(id=event_id).first()
            if not ev or ev.processed_at:
                continue
            try:
                for fn in HANDLERS.get(ev.topic, []):
                    fn(ev.payload, source_event_id=ev.source_event_id)
                ev.processed_at = timezone.now()
            except Exception as exc:  # noqa: BLE001 — route to retry queue
                ev.attempts += 1
                ev.last_error = repr(exc)[:2000]
                ev.dead = ev.attempts >= MAX_ATTEMPTS
            ev.save()
