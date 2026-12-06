from django.contrib import admin

from projects.models import WbsNode
from qr.models import QrActionRoute, QrAlias, QrScanEvent
from workflow.models import ApprovalStage, ApprovalTemplate, WorkflowInstance

from .models import Bin, Item, ItemCategory, Uom, UomConversion, Warehouse

admin.site.register(Uom, list_display=["code", "name"])
admin.site.register(ItemCategory)
admin.site.register(Item, list_display=["code", "name", "category", "base_uom", "is_active"], search_fields=["code", "name"])
admin.site.register(UomConversion)
admin.site.register(Warehouse, list_display=["code", "name", "entity", "project", "status"])
admin.site.register(Bin)
admin.site.register(WbsNode, list_display=["code", "name", "project", "parent"])
admin.site.register(QrAlias, list_display=["code", "label", "org", "site", "active"])
admin.site.register(QrActionRoute, list_display=["key", "label", "resource", "action", "sort"])
admin.site.register(QrScanEvent, list_display=["at", "alias", "user", "outcome", "client"])


class StageInline(admin.TabularInline):
    model = ApprovalStage
    extra = 0


@admin.register(ApprovalTemplate)
class TemplateAdmin(admin.ModelAdmin):
    list_display = ["doc_type", "version", "name", "is_active"]
    inlines = [StageInline]


admin.site.register(WorkflowInstance, list_display=["object_type", "status", "revision", "submitted_by"])
