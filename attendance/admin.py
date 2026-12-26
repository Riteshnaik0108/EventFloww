from django.contrib import admin

from .models import ScanLog


@admin.register(ScanLog)
class ScanLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'event', 'registration', 'result', 'method', 'scanned_by')
    list_filter = ('result', 'method')
