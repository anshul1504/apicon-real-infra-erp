"""WT-2 scheduled jobs (celery beat, hourly): repeating duties, overdue escalation, 9 am digest."""
from celery import shared_task


@shared_task
def task_automation():
    from .automation import escalate_overdue, morning_digest, spawn_recurring
    return {"spawned": spawn_recurring(), "escalated": escalate_overdue(), "digest": morning_digest()}
