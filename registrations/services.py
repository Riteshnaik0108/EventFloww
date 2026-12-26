"""Business rules for registering and cancelling. Views call these; they never touch the rules directly."""
from django.db import IntegrityError, transaction
from django.utils import timezone

from events.models import Event

from .models import Registration, RegistrationGroup

MAX_GROUP_SIZE = 10
OPEN_STATUSES = ('published', 'ongoing')


class RegistrationError(Exception):
    """Carries a message that is safe to show to the user."""


def registration_open(event):
    return event.status in OPEN_STATUSES and event.end_datetime > timezone.now()


def confirmed_count(event):
    return event.registrations.filter(status=Registration.Status.CONFIRMED).count()


def register_attendees(event, booked_by, attendees, group_name=''):
    """Create one ticket per attendee, all or nothing.

    `attendees` is a list of dicts: name, email, phone and (optionally) participant.
    Returns (list_of_registrations, group_or_None). Raises RegistrationError with a friendly message.
    """
    if not attendees:
        raise RegistrationError('Add at least one attendee.')

    with transaction.atomic():
        # On PostgreSQL this locks the event row so two people cannot take the last seat together.
        # (SQLite ignores the lock, but the constraints below still prevent duplicates.)
        event = Event.objects.select_for_update().get(pk=event.pk)

        if not registration_open(event):
            raise RegistrationError('Registration is closed for this event.')

        seats_left = event.capacity - confirmed_count(event)
        if seats_left <= 0:
            raise RegistrationError('Sorry, this event is full.')
        if len(attendees) > seats_left:
            raise RegistrationError(
                f'Only {seats_left} seat{"s" if seats_left != 1 else ""} left, '
                f'but you are registering {len(attendees)} people.')

        # Duplicates inside the same request
        emails = [a['email'].strip().lower() for a in attendees]
        repeated = sorted({e for e in emails if emails.count(e) > 1})
        if repeated:
            raise RegistrationError(f'The same email is used more than once: {", ".join(repeated)}.')

        # Duplicates against people who are already registered
        active = event.registrations.filter(status=Registration.Status.CONFIRMED)
        already = sorted(set(active.filter(attendee_email__in=emails).values_list('attendee_email', flat=True)))
        if already:
            raise RegistrationError(f'Already registered for this event: {", ".join(already)}.')
        for a in attendees:
            participant = a.get('participant')
            if participant and active.filter(participant=participant).exists():
                raise RegistrationError('You are already registered for this event.')

        group = None
        if group_name:
            group = RegistrationGroup.objects.create(name=group_name, event=event, booked_by=booked_by)

        created = []
        for a in attendees:
            try:
                with transaction.atomic():
                    created.append(Registration.objects.create(
                        event=event, group=group, booked_by=booked_by,
                        participant=a.get('participant'),
                        attendee_name=a['name'].strip(), attendee_email=a['email'],
                        attendee_phone=a.get('phone', '').strip()))
            except IntegrityError:
                # Another request registered the same person a split second ago.
                raise RegistrationError('One of these attendees is already registered for this event.')
    return created, group


def cancel_registration(registration):
    """Cancel a ticket and free its seat. Checked-in tickets cannot be cancelled."""
    if registration.status == Registration.Status.CANCELLED:
        raise RegistrationError('This registration is already cancelled.')
    if registration.checked_in:
        raise RegistrationError('This attendee has already checked in, so the ticket cannot be cancelled.')
    registration.status = Registration.Status.CANCELLED
    registration.cancelled_at = timezone.now()
    registration.save(update_fields=['status', 'cancelled_at'])
    return registration
