from celery import shared_task


@shared_task
def meeting_reminders():
    """Bell reminder before each meeting / event (its own reminder time), every minute."""
    from .services import send_reminders
    return send_reminders()
