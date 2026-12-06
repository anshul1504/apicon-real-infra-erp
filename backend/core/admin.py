from django.contrib import admin

from .models import AuditEvent, LegalEntity, Organisation, OutboxEvent, Project, Site

admin.site.register(Organisation)
admin.site.register(LegalEntity, list_display=["code", "name", "org", "gstin"])
admin.site.register(Project, list_display=["code", "name", "entity", "status"], list_filter=["status", "entity"])
admin.site.register(Site, list_display=["code", "name", "project"])
admin.site.register(OutboxEvent, list_display=["id", "topic", "processed_at", "attempts", "dead"])


@admin.register(AuditEvent)
class AuditAdmin(admin.ModelAdmin):
    list_display = ["at", "action", "object_type", "object_id", "actor", "effective_role"]
    list_filter = ["action", "object_type"]

    def has_change_permission(self, *a):
        return False

    def has_delete_permission(self, *a):
        return False
