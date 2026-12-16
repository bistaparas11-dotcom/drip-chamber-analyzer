from django.contrib import admin

from .models import Alert, DropEvent, Measurement, MonitoringSession


@admin.register(MonitoringSession)
class MonitoringSessionAdmin(admin.ModelAdmin):
    list_display = ("id", "session_name", "original_filename", "status", "human_count", "created_at")


admin.site.register(DropEvent)
admin.site.register(Alert)
admin.site.register(Measurement)
