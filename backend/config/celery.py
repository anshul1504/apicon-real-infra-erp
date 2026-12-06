import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
app = Celery("bridgelink")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
app.conf.beat_schedule = {
    "approval-reminders": {"task": "workflow.tasks.remind_overdue", "schedule": 60.0},
    "dispatch-outbox": {"task": "core.tasks.dispatch_outbox", "schedule": 10.0},
}
