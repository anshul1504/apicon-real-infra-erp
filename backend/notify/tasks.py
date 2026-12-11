from celery import shared_task

from . import services


@shared_task
def notify_sweep():
    """Every 5 minutes: sync notification centre, email per preferences, send due daily digests."""
    return services.sweep()
