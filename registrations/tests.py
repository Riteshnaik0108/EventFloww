"""Tests for individual/group registration, unique IDs, duplicate prevention and the participant dashboard.

Run with:   python manage.py test registrations
"""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from core.support import BaseTestCase

from .codes import REGISTRATION_ID_RE
from .models import Registration, RegistrationGroup
from .services import RegistrationError, register_attendees


class RegistrationTestCase(BaseTestCase):
    def individual(self, event=None, **overrides):
        data = {'mode': 'individual', 'name': 'Pat One', 'email': 'part1@example.com', 'phone': ''}
        data.update(overrides)
        return self.client.post(reverse('register', args=[(event or self.event).pk]), data)

    def group(self, names, emails, group_name='Test Team', event=None):
        data = {'mode': 'group', 'group_name': group_name, 'attendee_name': names,
                'attendee_email': emails, 'attendee_phone': [''] * len(names)}
        return self.client.post(reverse('register', args=[(event or self.event).pk]), data)


class IndividualRegistrationTests(RegistrationTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.participant)

    def test_login_required(self):
        self.client.logout()
        url = reverse('register', args=[self.event.pk])
        self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")

    def test_register_page_loads(self):
        self.assertEqual(self.client.get(reverse('register', args=[self.event.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('register', args=[self.event.pk]) + '?mode=group').status_code, 200)

    def test_individual_registration_creates_ticket(self):
        resp = self.individual()
        reg = Registration.objects.get()
        self.assertRedirects(resp, reg.get_absolute_url())
        self.assertEqual((reg.participant, reg.booked_by, reg.event), (self.participant, self.participant, self.event))
        self.assertEqual(reg.attendee_email, 'part1@example.com')
        self.assertEqual(reg.status, 'confirmed')
        self.assertFalse(reg.checked_in)
        self.assertIsNone(reg.group)

    def test_registration_id_format(self):
        self.individual()
        self.assertRegex(Registration.objects.get().registration_id, REGISTRATION_ID_RE.pattern)

    def test_invalid_email_rejected(self):
        resp = self.individual(email='not-an-email')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Registration.objects.count(), 0)

    def test_participants_cannot_register_for_draft_events(self):
        draft = self.make_event(title='Hidden', status='draft')
        self.assertEqual(self.client.get(reverse('register', args=[draft.pk])).status_code, 404)

    def test_closed_event_rejects_registration(self):
        done = self.make_event(title='Finished', status='completed')
        resp = self.individual(event=done)
        self.assertContains(resp, 'closed')
        self.assertEqual(Registration.objects.count(), 0)

    def test_event_that_already_ended_is_closed(self):
        old = self.make_event(title='Old', start_datetime=timezone.now() - timedelta(days=3),
                              end_datetime=timezone.now() - timedelta(days=2))
        self.individual(event=old)
        self.assertEqual(Registration.objects.count(), 0)

    def test_sub_events_can_be_registered_separately(self):
        sub = self.make_event(title='Workshop', parent=self.event,
                              start_datetime=self.start + timedelta(hours=1), end_datetime=self.start + timedelta(hours=2))
        self.individual()
        self.individual(event=sub)
        self.assertEqual(Registration.objects.count(), 2)


class DuplicateRegistrationTests(RegistrationTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.participant)

    def test_same_user_cannot_register_twice(self):
        self.individual()
        resp = self.individual()
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'registered for this event')
        self.assertEqual(Registration.objects.count(), 1)

    def test_same_account_with_a_different_email_is_still_a_duplicate(self):
        self.individual()
        resp = self.individual(email='another@example.com')
        self.assertContains(resp, 'already registered')
        self.assertEqual(Registration.objects.count(), 1)

    def test_email_is_compared_without_caring_about_case(self):
        self.individual()
        self.client.force_login(self.other)
        resp = self.individual(email='PART1@EXAMPLE.COM')
        self.assertContains(resp, 'registered for this event')
        self.assertEqual(Registration.objects.count(), 1)

    def test_another_account_cannot_use_a_registered_email(self):
        self.individual()
        self.client.force_login(self.other)
        self.individual(name='Sam Two', email='part1@example.com')
        self.assertEqual(Registration.objects.count(), 1)

    def test_can_register_again_after_cancelling(self):
        self.individual()
        reg = Registration.objects.get()
        self.client.post(reverse('registration_cancel', args=[reg.registration_id]))
        reg.refresh_from_db()
        self.assertEqual(reg.status, 'cancelled')
        self.individual()
        self.assertEqual(Registration.objects.filter(status='confirmed').count(), 1)
        self.assertEqual(Registration.objects.count(), 2)

    def test_database_blocks_duplicate_participant_even_without_the_form(self):
        self.make_reg()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_reg()

    def test_database_blocks_duplicate_email(self):
        self.make_guest('A', 'dup@example.com')
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_guest('B', 'dup@example.com')

    def test_service_raises_friendly_error(self):
        register_attendees(self.event, self.participant, [
            {'name': 'Pat', 'email': 'part1@example.com', 'phone': '', 'participant': self.participant}])
        with self.assertRaises(RegistrationError):
            register_attendees(self.event, self.participant, [
                {'name': 'Pat', 'email': 'part1@example.com', 'phone': '', 'participant': self.participant}])

    def test_same_person_can_attend_two_different_events(self):
        other_event = self.make_event(title='Another Event')
        self.individual()
        self.individual(event=other_event)
        self.assertEqual(Registration.objects.count(), 2)


class CapacityTests(RegistrationTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.participant)

    def test_full_event_rejects_new_registration(self):
        small = self.make_event(title='Tiny', capacity=1)
        self.make_guest('Taken', 'taken@example.com', event=small)
        resp = self.individual(event=small)
        self.assertContains(resp, 'full')
        self.assertEqual(small.registrations.count(), 1)

    def test_cancelled_tickets_free_a_seat(self):
        small = self.make_event(title='Tiny', capacity=1)
        reg = self.make_guest('Taken', 'taken@example.com', event=small)
        reg.status = 'cancelled'
        reg.save()
        self.individual(event=small)
        self.assertEqual(small.registrations.filter(status='confirmed').count(), 1)

    def test_group_larger_than_seats_left_is_rejected_completely(self):
        small = self.make_event(title='Small', capacity=3)
        resp = self.group(['A', 'B', 'C', 'D'], ['a@x.com', 'b@x.com', 'c@x.com', 'd@x.com'], event=small)
        self.assertContains(resp, 'Only 3 seats left')
        self.assertEqual(Registration.objects.count(), 0)


class GroupRegistrationTests(RegistrationTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.participant)

    def test_group_creates_one_ticket_per_person(self):
        resp = self.group(['Pat One', 'Guest Two', 'Guest Three'],
                          ['part1@example.com', 'g2@example.com', 'g3@example.com'], group_name='Naik family')
        group = RegistrationGroup.objects.get()
        self.assertRedirects(resp, group.get_absolute_url())
        self.assertEqual(group.name, 'Naik family')
        self.assertEqual(group.booked_by, self.participant)
        self.assertEqual(group.registrations.count(), 3)
        self.assertRegex(group.group_id, r'^GR-[A-Z0-9]{4}-[A-Z0-9]{4}$')

    def test_every_ticket_has_a_unique_registration_id(self):
        self.group(['A', 'B', 'C', 'D'], ['a@x.com', 'b@x.com', 'c@x.com', 'd@x.com'])
        ids = list(Registration.objects.values_list('registration_id', flat=True))
        self.assertEqual(len(ids), 4)
        self.assertEqual(len(set(ids)), 4)
        self.assertTrue(all(REGISTRATION_ID_RE.match(i) for i in ids))

    def test_booker_own_ticket_is_linked_to_their_account(self):
        self.group(['Pat One', 'Guest Two'], ['part1@example.com', 'g2@example.com'])
        own = Registration.objects.get(attendee_email='part1@example.com')
        guest = Registration.objects.get(attendee_email='g2@example.com')
        self.assertEqual(own.participant, self.participant)
        self.assertIsNone(guest.participant)
        self.assertEqual(guest.booked_by, self.participant)

    def test_group_needs_at_least_two_people(self):
        resp = self.group(['Solo'], ['solo@x.com'])
        self.assertContains(resp, 'at least 2')
        self.assertEqual(Registration.objects.count(), 0)

    def test_group_has_a_maximum_size(self):
        names = [f'P{i}' for i in range(11)]
        resp = self.group(names, [f'p{i}@x.com' for i in range(11)])
        self.assertContains(resp, 'at most 10')
        self.assertEqual(Registration.objects.count(), 0)

    def test_group_name_is_required(self):
        resp = self.group(['A', 'B'], ['a@x.com', 'b@x.com'], group_name='')
        self.assertContains(resp, 'Give your group a name')
        self.assertEqual(Registration.objects.count(), 0)

    def test_invalid_email_row_blocks_everything(self):
        resp = self.group(['A', 'B'], ['a@x.com', 'nope'])
        self.assertContains(resp, 'valid email')
        self.assertEqual(Registration.objects.count(), 0)
        self.assertEqual(RegistrationGroup.objects.count(), 0)

    def test_same_email_twice_in_one_group_is_rejected(self):
        resp = self.group(['A', 'B'], ['same@x.com', 'SAME@x.com'])
        self.assertContains(resp, 'more than once')
        self.assertEqual(Registration.objects.count(), 0)

    def test_group_containing_an_already_registered_email_creates_nothing(self):
        self.make_guest('Existing', 'taken@x.com')
        resp = self.group(['Taken', 'New'], ['taken@x.com', 'new@x.com'])
        self.assertContains(resp, 'taken@x.com')
        self.assertEqual(Registration.objects.count(), 1)                 # only the pre-existing one
        self.assertEqual(RegistrationGroup.objects.count(), 0)            # nothing half-created

    def test_blank_rows_are_ignored(self):
        self.group(['A', 'B', '', ''], ['a@x.com', 'b@x.com', '', ''])
        self.assertEqual(Registration.objects.count(), 2)

    def test_group_page_visible_to_booker_and_event_manager_only(self):
        self.group(['A', 'B'], ['a@x.com', 'b@x.com'])
        url = RegistrationGroup.objects.get().get_absolute_url()
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.manager2)
        self.assertEqual(self.client.get(url).status_code, 404)


class CancelTests(RegistrationTestCase):
    def test_owner_can_cancel_and_ticket_stops_counting(self):
        reg = self.make_reg()
        self.client.force_login(self.participant)
        self.assertEqual(self.client.get(reverse('registration_cancel', args=[reg.registration_id])).status_code, 200)
        resp = self.client.post(reverse('registration_cancel', args=[reg.registration_id]))
        self.assertRedirects(resp, reverse('my_dashboard'))
        reg.refresh_from_db()
        self.assertEqual(reg.status, 'cancelled')
        self.assertIsNotNone(reg.cancelled_at)

    def test_checked_in_ticket_cannot_be_cancelled(self):
        reg = self.make_reg(checked_in=True, checked_in_at=timezone.now())
        self.client.force_login(self.participant)
        self.client.post(reverse('registration_cancel', args=[reg.registration_id]))
        reg.refresh_from_db()
        self.assertEqual(reg.status, 'confirmed')

    def test_stranger_cannot_cancel(self):
        reg = self.make_reg()
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(reverse('registration_cancel', args=[reg.registration_id])).status_code, 404)
        reg.refresh_from_db()
        self.assertEqual(reg.status, 'confirmed')

    def test_booker_can_cancel_a_guest_ticket(self):
        guest = self.make_guest('Guest', 'guest@x.com', booked_by=self.participant)
        self.client.force_login(self.participant)
        self.client.post(reverse('registration_cancel', args=[guest.registration_id]))
        guest.refresh_from_db()
        self.assertEqual(guest.status, 'cancelled')

    def test_event_manager_can_cancel(self):
        reg = self.make_reg()
        self.client.force_login(self.manager)
        self.client.post(reverse('registration_cancel', args=[reg.registration_id]))
        reg.refresh_from_db()
        self.assertEqual(reg.status, 'cancelled')


class ParticipantDashboardTests(RegistrationTestCase):
    def test_participants_are_sent_to_their_own_dashboard(self):
        self.client.force_login(self.participant)
        self.assertRedirects(self.client.get(reverse('dashboard')), reverse('my_dashboard'))

    def test_staff_keep_the_admin_dashboard(self):
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)

    def test_dashboard_lists_my_upcoming_tickets_only(self):
        mine = self.make_reg()
        theirs = self.make_reg(user=self.other)
        self.client.force_login(self.participant)
        resp = self.client.get(reverse('my_dashboard'))
        self.assertEqual(resp.status_code, 200)
        tickets = list(resp.context['upcoming'])
        self.assertIn(mine, tickets)
        self.assertNotIn(theirs, tickets)
        self.assertEqual(resp.context['ticket_count'], 1)

    def test_booker_sees_guest_tickets_and_groups(self):
        group = RegistrationGroup.objects.create(name='Team', event=self.event, booked_by=self.participant)
        guest = self.make_guest('Guest', 'guest@x.com', group=group)
        self.client.force_login(self.participant)
        resp = self.client.get(reverse('my_dashboard'))
        self.assertIn(guest, list(resp.context['upcoming']))
        self.assertEqual(resp.context['group_count'], 1)

    def test_cancelled_tickets_move_to_past(self):
        reg = self.make_reg(status='cancelled')
        self.client.force_login(self.participant)
        resp = self.client.get(reverse('my_dashboard'))
        self.assertNotIn(reg, list(resp.context['upcoming']))
        self.assertIn(reg, list(resp.context['past']))

    def test_discover_hides_events_i_already_have_tickets_for(self):
        self.make_reg()
        other_event = self.make_event(title='Something Else')
        self.client.force_login(self.participant)
        discover = self.client.get(reverse('my_dashboard')).context['discover']
        self.assertIn(other_event, discover)
        self.assertNotIn(self.event, discover)

    def test_event_page_shows_register_button_then_view_ticket(self):
        self.client.force_login(self.participant)
        resp = self.client.get(self.event.get_absolute_url())
        self.assertContains(resp, reverse('register', args=[self.event.pk]))
        self.make_reg()
        resp = self.client.get(self.event.get_absolute_url())
        self.assertContains(resp, 'View my ticket')


class StaffRegistrationListTests(RegistrationTestCase):
    def setUp(self):
        super().setUp()
        self.mine = self.make_reg(attendee_name='Findable Person')
        self.foreign_event = self.make_event(title='Not Mine', created_by=self.manager2)
        self.foreign = self.make_reg(user=self.other, event=self.foreign_event)

    def test_participants_cannot_open_the_list(self):
        self.client.force_login(self.participant)
        self.assertEqual(self.client.get(reverse('registration_list')).status_code, 403)

    def test_manager_sees_only_registrations_for_own_events(self):
        self.client.force_login(self.manager)
        regs = list(self.client.get(reverse('registration_list')).context['registrations'])
        self.assertIn(self.mine, regs)
        self.assertNotIn(self.foreign, regs)

    def test_super_admin_sees_everything(self):
        self.client.force_login(self.admin)
        regs = list(self.client.get(reverse('registration_list')).context['registrations'])
        self.assertIn(self.mine, regs)
        self.assertIn(self.foreign, regs)

    def test_search_by_registration_id_and_name(self):
        self.client.force_login(self.admin)
        by_id = self.client.get(reverse('registration_list'), {'q': self.mine.registration_id})
        self.assertEqual(list(by_id.context['registrations']), [self.mine])
        by_name = self.client.get(reverse('registration_list'), {'q': 'findable'})
        self.assertEqual(list(by_name.context['registrations']), [self.mine])

    def test_filter_by_attendance(self):
        self.foreign.checked_in = True
        self.foreign.save()
        self.client.force_login(self.admin)
        inside = self.client.get(reverse('registration_list'), {'attendance': 'in'})
        self.assertEqual(list(inside.context['registrations']), [self.foreign])


class ModelTests(RegistrationTestCase):
    def test_registration_defaults_come_from_the_account(self):
        reg = self.make_reg()
        self.assertEqual(reg.attendee_name, 'Pat One')
        self.assertEqual(reg.attendee_email, 'part1@example.com')
        self.assertEqual(reg.booked_by, self.participant)

    def test_event_counts_only_confirmed_registrations(self):
        self.make_reg()
        self.make_reg(user=self.other, status='cancelled')
        self.assertEqual(self.event.registered_count, 1)
