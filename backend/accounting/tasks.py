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


@shared_task
def apply_tally_import(imp_id, user_id, books_from=None):
    """TL-02: post a large Tally day book / masters import in the worker."""
    from datetime import date
    from .tally_import import run
    return str(run(imp_id, user_id, date.fromisoformat(books_from) if books_from else None).status)


@shared_task(name='accounting.payment_paid_notice')
def payment_paid_notice(payment_id):
    from .paid_notice import send
    return send(payment_id)
