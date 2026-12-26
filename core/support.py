"""Shared helpers for the test suites of the registrations, tickets and attendance apps."""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from events.models import Event, EventCategory
from registrations.models import Registration
from volunteers.models import Shift, ShiftAssignment


class BaseTestCase(TestCase):
    def setUp(self):
        make = User.objects.create_user
        self.admin = make('admin1', password='pass12345', role=User.Role.SUPER_ADMIN)
        self.manager = make('manager1', password='pass12345', role=User.Role.MANAGER)
        self.manager2 = make('manager2', password='pass12345', role=User.Role.MANAGER)
        self.volunteer = make('vol1', password='pass12345', role=User.Role.VOLUNTEER)
        self.participant = make('part1', password='pass12345', role=User.Role.PARTICIPANT,
                                email='part1@example.com', first_name='Pat', last_name='One')
        self.other = make('part2', password='pass12345', role=User.Role.PARTICIPANT,
                          email='part2@example.com', first_name='Sam', last_name='Two')
        self.category = EventCategory.objects.create(name='Conference', color='blue', icon='bi-mic')
        # Whole minutes only: browser date-time inputs drop seconds, which would blur 'back to back' times.
        self.start = (timezone.now() + timedelta(days=10)).replace(second=0, microsecond=0)
        self.end = self.start + timedelta(hours=6)
        self.event = self.make_event()

    def make_event(self, **kwargs):
        data = dict(title='Test Summit', venue='Hall A', start_datetime=self.start, end_datetime=self.end,
                    capacity=50, status='published', created_by=self.manager, category=self.category)
        data.update(kwargs)
        return Event.objects.create(**data)

    def make_reg(self, user=None, event=None, **kwargs):
        """A confirmed registration for `user` (defaults to the main participant)."""
        user = user or self.participant
        return Registration.objects.create(event=event or self.event, participant=user, **kwargs)

    def make_guest(self, name, email, event=None, booked_by=None, group=None, **kwargs):
        return Registration.objects.create(event=event or self.event, attendee_name=name, attendee_email=email,
                                           booked_by=booked_by or self.participant, group=group, **kwargs)

    def make_shift(self, event=None, **kwargs):
        event = event or self.event
        data = dict(event=event, title='Registration desk', start_datetime=event.start_datetime,
                    end_datetime=event.start_datetime + timedelta(hours=4), slots=3, created_by=self.manager)
        data.update(kwargs)
        return Shift.objects.create(**data)

    def assign_volunteer(self, user, event=None, **kwargs):
        """Book `user` on a new shift at `event` (needed before a volunteer may scan tickets there)."""
        shift = self.make_shift(event, **kwargs)
        return ShiftAssignment.objects.create(shift=shift, volunteer=user)
