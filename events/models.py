from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone


class EventCategory(models.Model):
    COLOR_CHOICES = [
        ('blue', 'Blue'), ('violet', 'Violet'), ('green', 'Green'),
        ('amber', 'Amber'), ('rose', 'Rose'), ('cyan', 'Cyan'), ('slate', 'Slate'),
    ]
    ICON_CHOICES = [
        ('bi-calendar-event', 'Calendar'),
        ('bi-mic', 'Microphone (conference)'),
        ('bi-easel', 'Easel (workshop)'),
        ('bi-music-note-beamed', 'Music note'),
        ('bi-heart', 'Heart (wedding)'),
        ('bi-briefcase', 'Briefcase (corporate)'),
        ('bi-trophy', 'Trophy (sports)'),
        ('bi-balloon', 'Balloon (party)'),
        ('bi-mortarboard', 'Graduation cap (education)'),
    ]

    name = models.CharField(max_length=60, unique=True)
    icon = models.CharField(max_length=40, choices=ICON_CHOICES, default='bi-calendar-event')
    color = models.CharField(max_length=10, choices=COLOR_CHOICES, default='blue')
    description = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'event categories'

    def __str__(self):
        return self.name


class Event(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('published', 'Published'),
        ('ongoing', 'Ongoing'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    category = models.ForeignKey(EventCategory, on_delete=models.SET_NULL,
                                 null=True, blank=True, related_name='events')
    poster = models.ImageField(upload_to='posters/%Y/%m/', blank=True)
    venue = models.CharField(max_length=200)
    start_datetime = models.DateTimeField()
    end_datetime = models.DateTimeField()
    capacity = models.PositiveIntegerField(default=100, validators=[MinValueValidator(1)])
    budget = models.DecimalField(max_digits=12, decimal_places=2, default=0,
                                 validators=[MinValueValidator(0)])
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    # A sub-event (session, workshop, performance...) points to its parent event.
    parent = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True,
                               related_name='sub_events')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, related_name='created_events')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-start_datetime']

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse('event_detail', args=[self.pk])

    def clean(self):
        errors = {}
        if self.start_datetime and self.end_datetime and self.end_datetime <= self.start_datetime:
            errors['end_datetime'] = 'The event must end after it starts.'

        if self.parent_id:
            parent = self.parent
            if self.pk and parent.pk == self.pk:
                errors['parent'] = 'An event cannot be its own parent.'
            elif parent.parent_id:
                errors['parent'] = 'Sub-events cannot be nested more than one level deep.'
            elif self.start_datetime and self.end_datetime and (
                    self.start_datetime < parent.start_datetime
                    or self.end_datetime > parent.end_datetime):
                errors['start_datetime'] = (
                    'A sub-event must fall within the parent event '
                    f'({_local(parent.start_datetime)} to {_local(parent.end_datetime)}).')
        if errors:
            raise ValidationError(errors)

    @property
    def is_sub_event(self):
        return self.parent_id is not None

    @property
    def registered_count(self):
        # Lists annotate reg_count so we do not run one query per card.
        if hasattr(self, 'reg_count'):
            return self.reg_count
        return self.registrations.filter(status='confirmed').count()

    @property
    def seats_left(self):
        return max(self.capacity - self.registered_count, 0)

    @property
    def is_full(self):
        return self.registered_count >= self.capacity

    @property
    def fill_percent(self):
        if not self.capacity:
            return 0
        return min(round(self.registered_count / self.capacity * 100), 100)


def _local(value):
    return timezone.localtime(value).strftime('%d %b %Y, %H:%M')
