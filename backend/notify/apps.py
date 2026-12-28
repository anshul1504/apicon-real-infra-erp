from django.apps import AppConfig


class NotifyConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'notify'
    verbose_name = 'Notifications, email reminders and digests'

    def ready(self):
        from core.tasks import register
        from . import services
        register('workflow.task_opened')(services.on_task_opened)
