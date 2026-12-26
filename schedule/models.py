from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


def _local(value):
    return timezone.localtime(value).strftime('%H:%M')


class Room(models.Model):
    """A room, hall or stage used by one event."""
    event = models.ForeignKey('events.Event', on_delete=models.CASCADE, related_name='rooms')
    name = models.CharField(max_length=80)
    capacity = models.PositiveIntegerField(null=True, blank=True, validators=[MinValueValidator(1)])
    notes = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['event', 'name'], name='unique_room_name_per_event')]

    def __str__(self):
        return f'{self.name} ({self.event})'


class Speaker(models.Model):
    """People who present at sessions. One directory is shared by all events."""
    name = models.CharField(max_length=120)
    job_title = models.CharField(max_length=120, blank=True)
    organisation = models.CharField(max_length=120, blank=True)
    email = models.EmailField(blank=True)
    bio = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='speakers_created')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name', 'pk']

    def __str__(self):
        return self.name

    @property
    def subtitle(self):
        return ', '.join(x for x in (self.job_title, self.organisation) if x)


class Session(models.Model):
    class Type(models.TextChoices):
        KEYNOTE = 'keynote', 'Keynote'
        TALK = 'talk', 'Talk'
        PANEL = 'panel', 'Panel'
        WORKSHOP = 'workshop', 'Workshop'
        BREAK = 'break', 'Break / meal'
        NETWORKING = 'networking', 'Networking'
        OTHER = 'other', 'Other'

    class Status(models.TextChoices):
        SCHEDULED = 'scheduled', 'Scheduled'
        CANCELLED = 'cancelled', 'Cancelled'

    event = models.ForeignKey('events.Event', on_delete=models.CASCADE, related_name='sessions')
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    session_type = models.CharField(max_length=12, choices=Type.choices, default=Type.TALK)
    room = models.ForeignKey(Room, on_delete=models.SET_NULL, null=True, blank=True, related_name='sessions')
    start_datetime = models.DateTimeField()
    end_datetime = models.DateTimeField()
    speakers = models.ManyToManyField(Speaker, blank=True, related_name='sessions')
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SCHEDULED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='sessions_created')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['start_datetime', 'pk']

    def __str__(self):
        return f'{self.title} ({self.event})'

    @property
    def is_cancelled(self):
        return self.status == self.Status.CANCELLED

    def overlapping(self):
        """Other scheduled sessions that overlap this one in time."""
        return Session.objects.filter(status=self.Status.SCHEDULED, start_datetime__lt=self.end_datetime,
                                      end_datetime__gt=self.start_datetime).exclude(pk=self.pk)

    def clean(self):
        errors = {}
        if self.start_datetime and self.end_datetime:
            if self.end_datetime <= self.start_datetime:
                errors['end_datetime'] = 'The session must end after it starts.'
            elif self.event_id:
                event = self.event
                if self.start_datetime < event.start_datetime or self.end_datetime > event.end_datetime:
                    errors['start_datetime'] = (
                        'A session must fall within the event '
                        f'({timezone.localtime(event.start_datetime).strftime("%d %b %H:%M")} to '
                        f'{timezone.localtime(event.end_datetime).strftime("%d %b %H:%M")}).')
        if self.room_id and self.event_id and self.room.event_id != self.event_id:
            errors['room'] = 'This room belongs to a different event.'
        if (not errors and self.room_id and not self.is_cancelled and self.start_datetime and self.end_datetime):
            clash = self.overlapping().filter(room=self.room).first()
            if clash:
                errors['room'] = (f'{self.room.name} is already used by “{clash.title}” '
                                  f'from {_local(clash.start_datetime)} to {_local(clash.end_datetime)}.')
        if errors:
            raise ValidationError(errors)
