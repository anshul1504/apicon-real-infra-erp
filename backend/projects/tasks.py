"""Idempotent instrument expiry alerts; deadlines never auto-release or invoke securities."""
from celery import shared_task


@shared_task
def security_expiry_alerts():
    from .securities import generate_alerts
    return generate_alerts()


@shared_task
def dlp_alerts():
    from .dlp import alerts
    return alerts()
