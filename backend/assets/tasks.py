from celery import shared_task


@shared_task
def policy_renewal_reminders():
    """Every 6 h: POL-02 renewal reminders to the people responsible for each policy (once per milestone)."""
    from .policy_alerts import send_reminders
    return send_reminders()
