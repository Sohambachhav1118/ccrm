"""Administrators use this for staff accounts and for removing records entered by mistake."""
from django.contrib import admin

from .models import TRACKED, AuditLog

admin.site.site_header = "CCRM administration"
admin.site.site_title = "CCRM"


class RecordAdmin(admin.ModelAdmin):
    list_per_page = 50
    show_full_result_count = False
    exclude = ("document",)  # signed copies go in through the app, where their contents are checked

    def get_list_display(self, request):
        return ("__str__", "updated_at") if self.model._meta.model_name == "college" else (
            "__str__", "college", "updated_at")

    def get_list_select_related(self, request):
        return [] if self.model._meta.model_name == "college" else ["college"]

    def get_search_fields(self, request):
        return ["name", "code"] if self.model._meta.model_name == "college" else ["college__name"]

    @property
    def raw_id_fields(self):
        return [f.name for f in self.model._meta.fields if f.many_to_one]


for model in TRACKED:
    admin.site.register(model, RecordAdmin)


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("at", "actor", "action", "model", "object_label")
    list_select_related = ("actor",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
