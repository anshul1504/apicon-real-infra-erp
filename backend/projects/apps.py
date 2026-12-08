from django.apps import AppConfig


class ProjectsConfig(AppConfig):
    name = "projects"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from django.db.models.signals import pre_save
        from .models import WbsNode
        from .project_master import guard_closed_project, guard_closed_wbs
        pre_save.connect(guard_closed_project, dispatch_uid="pl01_closed_project_guard")
        pre_save.connect(guard_closed_wbs, sender=WbsNode, dispatch_uid="pl01_closed_wbs_guard")
