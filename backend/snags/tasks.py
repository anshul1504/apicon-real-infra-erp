from celery import shared_task

@shared_task
def escalate_overdue_snags():
    from .services import escalate
    return escalate()
