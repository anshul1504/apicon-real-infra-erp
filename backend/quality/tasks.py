from celery import shared_task
@shared_task
def escalate_inspections():
    from .services import generate_escalations
    return generate_escalations()
