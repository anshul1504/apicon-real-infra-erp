from celery import shared_task


@shared_task
def first_login_reminders():
    """Hourly: employees who never signed in get one reminder mail a day (ORG-08)."""
    from .login_reminders import send_login_reminders
    return send_login_reminders()
