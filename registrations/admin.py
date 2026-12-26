from django.contrib import admin

from .models import Registration, RegistrationGroup


@admin.register(Registration)
class RegistrationAdmin(admin.ModelAdmin):
    list_display = ('registration_id', 'attendee_name', 'event', 'status', 'checked_in', 'registered_at')
    list_filter = ('status', 'checked_in', 'event')
    search_fields = ('registration_id', 'attendee_name', 'attendee_email')
    readonly_fields = ('registration_id',)


@admin.register(RegistrationGroup)
class RegistrationGroupAdmin(admin.ModelAdmin):
    list_display = ('group_id', 'name', 'event', 'booked_by', 'created_at')
    search_fields = ('group_id', 'name')
