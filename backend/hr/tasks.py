from celery import shared_task


@shared_task
def apply_dated_hr_changes():
    """Daily: approved changes / transfers reach their effective date; exits complete after the last working day."""
    from .services import apply_due
    return apply_due()


@shared_task
def close_attendance_exceptions():
    """Hourly: forgotten open punches become missing out-punch exceptions; unused comp-off credits lapse at expiry."""
    from .time_services import apply_time_due
    return apply_time_due()


@shared_task
def flag_expired_insurance():
    """Daily: members of a lapsed policy (not covered by an approved renewal) are flagged for benefits review."""
    from .benefits_services import apply_benefits_due
    return apply_benefits_due()


@shared_task
def expire_parking_allocations():
    """Daily: confirmed allocations past their end date expire and the bay becomes free."""
    from .property_services import expire_parking
    return expire_parking()


@shared_task
def lapse_unanswered_offers():
    """Hourly: an offer letter not accepted within 7 days lapses and HR is told."""
    from .hiring import expire_offers
    return expire_offers()


@shared_task
def send_greetings():
    """Hourly from 9 am IST: birthday / work-anniversary mail from HR to active employees (once per day each)."""
    from .occasions import send_due
    return send_due()


@shared_task
def work_report_reminders():
    """Hourly from 6 pm IST (Mon–Sat): one reminder to write today's work report (HR-20)."""
    from .workreport_api import manager_reminders, send_reminders
    return {'employees': send_reminders(), 'managers': manager_reminders()}
