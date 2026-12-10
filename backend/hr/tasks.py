from celery import shared_task


@shared_task
def apply_dated_hr_changes():
    """Daily: approved changes / transfers reach their effective date; exits complete after the last working day."""
    from .services import apply_due
    return apply_due()
