from django.contrib import admin

from .models import MaterialRequest, MaterialRequestLine


class LineInline(admin.TabularInline):
    model = MaterialRequestLine
    extra = 0


@admin.register(MaterialRequest)
class MrAdmin(admin.ModelAdmin):
    list_display = ["document_no", "project", "status", "need_by", "created_by"]
    list_filter = ["status"]
    inlines = [LineInline]
