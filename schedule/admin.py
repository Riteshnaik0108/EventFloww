from django.contrib import admin

from .models import Room, Session, Speaker


@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = ('name', 'event', 'capacity')


@admin.register(Speaker)
class SpeakerAdmin(admin.ModelAdmin):
    list_display = ('name', 'job_title', 'organisation')
    search_fields = ('name', 'organisation')


@admin.register(Session)
class SessionAdmin(admin.ModelAdmin):
    list_display = ('title', 'event', 'session_type', 'room', 'start_datetime', 'status')
    list_filter = ('session_type', 'status')
