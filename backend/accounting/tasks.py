from celery import shared_task


@shared_task
def sync_ledger():
    """Every 15 min: discover new module postings and post them through the signed posting policy (exceptions stay visible)."""
    from .services import sync
    return sync()


@shared_task
def compliance_reminders():
    from .compliance import send_reminders
    return send_reminders()
