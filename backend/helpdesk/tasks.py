from celery import shared_task


@shared_task
def helpdesk_sla_sweep():
    from .services import sweep
    return sweep()
