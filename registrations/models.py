from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from .codes import generate_code


def unique_code(model, field, prefix):
    """Generate a random code that no row of `model` uses yet (the DB unique index is the final guard)."""
    for _ in range(20):
        code = generate_code(prefix)
        if not model.objects.filter(**{field: code}).exists():
            return code
    raise RuntimeError('Could not generate a unique code')


class RegistrationGroup(models.Model):
    """One group booking (a family, a company team...). Every attendee still gets their own ticket."""
    group_id = models.CharField(max_length=20, unique=True, editable=False)
    name = models.CharField(max_length=120)
    event = models.ForeignKey('events.Event', on_delete=models.CASCADE, related_name='groups')
    booked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                  null=True, blank=True, related_name='booked_groups')
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.name} ({self.group_id})'

    def save(self, *args, **kwargs):
        if not self.group_id:
            self.group_id = unique_code(RegistrationGroup, 'group_id', 'GR')
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse('group_detail', args=[self.group_id])


class Registration(models.Model):
    """One ticket = one attendee at one event."""

    class Status(models.TextChoices):
        CONFIRMED = 'confirmed', 'Confirmed'
        CANCELLED = 'cancelled', 'Cancelled'

    class Method(models.TextChoices):
        QR = 'qr', 'QR scan'
        MANUAL = 'manual', 'Manual entry'

    registration_id = models.CharField(max_length=20, unique=True, editable=False)
    event = models.ForeignKey('events.Event', on_delete=models.CASCADE, related_name='registrations')
    # The user account this ticket belongs to (empty for guests added in a group booking).
    participant = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                    null=True, blank=True, related_name='registrations')
    # The account that made the booking (pays/organises the group).
    booked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                  null=True, blank=True, related_name='booked_registrations')
    group = models.ForeignKey(RegistrationGroup, on_delete=models.SET_NULL,
                              null=True, blank=True, related_name='registrations')

    attendee_name = models.CharField(max_length=150)
    attendee_email = models.EmailField(blank=True)
    attendee_phone = models.CharField(max_length=20, blank=True)

    status = models.CharField(max_length=12, choices=Status.choices, default=Status.CONFIRMED)
    registered_at = models.DateTimeField(default=timezone.now)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    checked_in = models.BooleanField(default=False)
    checked_in_at = models.DateTimeField(null=True, blank=True)
    checked_in_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                      null=True, blank=True, related_name='check_ins_done')
    check_in_method = models.CharField(max_length=10, choices=Method.choices, blank=True)

    class Meta:
        ordering = ['-registered_at']
        constraints = [
            # The database itself refuses duplicates, even if two requests arrive at the same moment.
            models.UniqueConstraint(
                fields=['event', 'participant'],
                condition=Q(status='confirmed'),
                name='unique_confirmed_participant_per_event'),
            models.UniqueConstraint(
                fields=['event', 'attendee_email'],
                condition=Q(status='confirmed') & ~Q(attendee_email=''),
                name='unique_confirmed_email_per_event'),
        ]

    def __str__(self):
        return f'{self.registration_id} · {self.attendee_name}'

    def save(self, *args, **kwargs):
        if not self.registration_id:
            self.registration_id = unique_code(Registration, 'registration_id', 'EF')
        if self.participant_id:
            if not self.attendee_name:
                self.attendee_name = self.participant.display_name
            if not self.attendee_email:
                self.attendee_email = self.participant.email or ''
        if self._state.adding and not self.booked_by_id and self.participant_id:
            self.booked_by_id = self.participant_id
        self.attendee_email = (self.attendee_email or '').strip().lower()
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse('ticket_detail', args=[self.registration_id])

    @property
    def is_confirmed(self):
        return self.status == self.Status.CONFIRMED

    @property
    def qr_payload(self):
        from tickets.security import make_payload      # imported here to avoid a circular import
        return make_payload(self.registration_id)
