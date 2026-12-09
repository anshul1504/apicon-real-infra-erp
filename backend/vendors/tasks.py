from celery import shared_task
@shared_task
def document_expiry_alerts():
    from .governance import generate_alerts
    return generate_alerts()
