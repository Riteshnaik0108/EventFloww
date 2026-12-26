"""Tests for QR validation at the door, check-in, and duplicate check-in prevention.

Run with:   python manage.py test attendance
"""
import json

from django.urls import reverse

from core.support import BaseTestCase
from registrations.models import Registration

from .models import ScanLog
from .services import can_scan, process_scan

R = ScanLog.Result


class ScanServiceTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.assign_volunteer(self.volunteer, self.event)
        self.reg = self.make_reg()

    def scan(self, raw=None, event=None, user=None, manual=False):
        return process_scan(event or self.event, raw if raw is not None else self.reg.qr_payload,
                            user or self.volunteer, allow_manual=manual)

    # ---------------------------------------------------------------- the happy path
    def test_valid_qr_checks_the_attendee_in(self):
        outcome = self.scan()
        self.assertEqual(outcome.result, R.CHECKED_IN)
        self.assertTrue(outcome.ok)
        self.reg.refresh_from_db()
        self.assertTrue(self.reg.checked_in)
        self.assertIsNotNone(self.reg.checked_in_at)
        self.assertEqual(self.reg.checked_in_by, self.volunteer)
        self.assertEqual(self.reg.check_in_method, 'qr')

    def test_successful_scan_is_logged(self):
        self.scan()
        log = ScanLog.objects.get()
        self.assertEqual((log.result, log.registration, log.scanned_by, log.event),
                         (R.CHECKED_IN, self.reg, self.volunteer, self.event))

    # ---------------------------------------------------------------- duplicate check-in
    def test_second_scan_of_the_same_ticket_is_refused(self):
        self.assertEqual(self.scan().result, R.CHECKED_IN)
        again = self.scan()
        self.assertEqual(again.result, R.DUPLICATE)
        self.assertFalse(again.ok)
        self.assertIn('Already checked in', again.message)

    def test_duplicate_does_not_change_the_original_check_in(self):
        self.scan(user=self.volunteer)
        self.reg.refresh_from_db()
        first_time, first_by = self.reg.checked_in_at, self.reg.checked_in_by
        self.scan(user=self.manager)                      # a different staff member scans it again
        self.reg.refresh_from_db()
        self.assertEqual(self.reg.checked_in_at, first_time)
        self.assertEqual(self.reg.checked_in_by, first_by)

    def test_duplicate_attempts_are_logged_but_only_one_check_in_exists(self):
        for _ in range(4):
            self.scan()
        results = list(ScanLog.objects.order_by('pk').values_list('result', flat=True))
        self.assertEqual(results, [R.CHECKED_IN, R.DUPLICATE, R.DUPLICATE, R.DUPLICATE])
        self.assertEqual(Registration.objects.filter(checked_in=True).count(), 1)

    def test_duplicate_via_manual_entry_after_qr_is_refused(self):
        self.scan()
        self.assertEqual(self.scan(self.reg.registration_id, manual=True).result, R.DUPLICATE)

    def test_stale_copy_of_a_ticket_cannot_check_in_twice(self):
        """Simulates two scanners racing: the conditional UPDATE lets exactly one win."""
        stale = Registration.objects.get(pk=self.reg.pk)             # loaded while checked_in is still False
        self.scan()                                                  # the other scanner wins
        claimed = Registration.objects.filter(pk=stale.pk, checked_in=False, status='confirmed').update(checked_in=True)
        self.assertEqual(claimed, 0)

    def test_group_members_check_in_independently(self):
        a = self.make_guest('Guest A', 'a@x.com')
        b = self.make_guest('Guest B', 'b@x.com')
        self.assertEqual(self.scan(a.qr_payload).result, R.CHECKED_IN)
        self.assertEqual(self.scan(b.qr_payload).result, R.CHECKED_IN)
        self.assertEqual(self.scan(a.qr_payload).result, R.DUPLICATE)

    # ---------------------------------------------------------------- invalid / forged / wrong
    def test_forged_qr_is_rejected(self):
        forged = f'EF1.{self.reg.registration_id}.AAAAAAAAAAAAAAAAAAAA'
        outcome = self.scan(forged)
        self.assertEqual(outcome.result, R.INVALID)
        self.reg.refresh_from_db()
        self.assertFalse(self.reg.checked_in)

    def test_tampered_qr_is_rejected(self):
        payload = self.reg.qr_payload
        tampered = payload[:-1] + ('A' if payload[-1] != 'A' else 'B')
        self.assertEqual(self.scan(tampered).result, R.INVALID)

    def test_random_text_is_rejected(self):
        self.assertEqual(self.scan('https://example.com/not-a-ticket').result, R.INVALID)
        self.assertEqual(self.scan('').result, R.INVALID)

    def test_validly_signed_ticket_that_does_not_exist_is_rejected(self):
        from tickets.security import make_payload
        ghost = make_payload('EF-ZZZZ-ZZZZ')
        self.assertEqual(self.scan(ghost).result, R.INVALID)

    def test_invalid_scans_are_logged_without_a_registration(self):
        self.scan('garbage')
        log = ScanLog.objects.get()
        self.assertEqual(log.result, R.INVALID)
        self.assertIsNone(log.registration)

    def test_ticket_for_another_event_is_refused(self):
        other_event = self.make_event(title='Other Event')
        wrong = self.make_reg(user=self.other, event=other_event)
        outcome = self.scan(wrong.qr_payload)
        self.assertEqual(outcome.result, R.WRONG_EVENT)
        self.assertIn('Other Event', outcome.message)
        wrong.refresh_from_db()
        self.assertFalse(wrong.checked_in)

    def test_cancelled_ticket_is_refused(self):
        self.reg.status = 'cancelled'
        self.reg.save()
        outcome = self.scan()
        self.assertEqual(outcome.result, R.CANCELLED)
        self.reg.refresh_from_db()
        self.assertFalse(self.reg.checked_in)

    # ---------------------------------------------------------------- manual entry
    def test_plain_id_is_not_accepted_from_the_scanner(self):
        self.assertEqual(self.scan(self.reg.registration_id).result, R.INVALID)

    def test_manual_entry_checks_in_and_records_the_method(self):
        outcome = self.scan(self.reg.registration_id.lower(), manual=True)
        self.assertEqual(outcome.result, R.CHECKED_IN)
        self.reg.refresh_from_db()
        self.assertEqual(self.reg.check_in_method, 'manual')

    def test_manual_entry_with_unknown_id(self):
        self.assertEqual(self.scan('EF-ZZZZ-ZZZZ', manual=True).result, R.INVALID)

    # ---------------------------------------------------------------- who may scan
    def test_scanning_permissions(self):
        self.assertTrue(can_scan(self.admin, self.event))
        self.assertTrue(can_scan(self.volunteer, self.event))        # booked on a shift at this event
        self.assertTrue(can_scan(self.manager, self.event))          # creator of the event
        self.assertFalse(can_scan(self.manager2, self.event))        # another manager
        self.assertFalse(can_scan(self.participant, self.event))


class VolunteerScanScopeTests(BaseTestCase):
    """Volunteers may only scan at events where they are booked on a shift."""

    def test_volunteer_without_a_shift_cannot_scan(self):
        reg = self.make_reg()
        self.client.force_login(self.volunteer)
        self.assertEqual(self.client.post(reverse('checkin_scan', args=[self.event.pk]), {'code': reg.qr_payload}).status_code, 403)
        self.assertEqual(self.client.get(reverse('checkin_desk', args=[self.event.pk])).status_code, 403)
        reg.refresh_from_db()
        self.assertFalse(reg.checked_in)

    def test_cancelled_shift_removes_scanning_rights(self):
        assignment = self.assign_volunteer(self.volunteer, self.event)
        self.assertTrue(can_scan(self.volunteer, self.event))
        assignment.status = 'cancelled'
        assignment.save()
        self.assertFalse(can_scan(self.volunteer, self.event))

    def test_shift_at_another_event_does_not_help(self):
        other = self.make_event(title='Other Event')
        self.assign_volunteer(self.volunteer, other)
        self.assertFalse(can_scan(self.volunteer, self.event))
        self.assertTrue(can_scan(self.volunteer, other))

    def test_home_lists_only_events_with_a_shift(self):
        other = self.make_event(title='Other Event')
        self.assign_volunteer(self.volunteer, other)
        self.client.force_login(self.volunteer)
        events = self.client.get(reverse('attendance_home')).context['events']
        self.assertEqual(events, [other])


class ScanEndpointTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.assign_volunteer(self.volunteer, self.event)
        self.reg = self.make_reg()
        self.url = reverse('checkin_scan', args=[self.event.pk])

    def post(self, code, **extra):
        return self.client.post(self.url, {'code': code, **extra})

    def test_volunteer_scan_returns_json(self):
        self.client.force_login(self.volunteer)
        resp = self.post(self.reg.qr_payload)
        self.assertEqual(resp.status_code, 200)
        data = json.loads(resp.content)
        self.assertTrue(data['ok'])
        self.assertEqual(data['result'], 'checked_in')
        self.assertEqual(data['attendee']['registration_id'], self.reg.registration_id)
        self.assertEqual(data['stats']['checked_in'], 1)
        self.assertEqual(data['stats']['registered'], 1)

    def test_second_scan_over_http_is_a_duplicate(self):
        self.client.force_login(self.volunteer)
        self.post(self.reg.qr_payload)
        data = json.loads(self.post(self.reg.qr_payload).content)
        self.assertFalse(data['ok'])
        self.assertEqual(data['result'], 'duplicate')
        self.assertEqual(data['stats']['checked_in'], 1)           # still just one person inside

    def test_manual_flag_is_needed_for_plain_ids(self):
        self.client.force_login(self.volunteer)
        self.assertEqual(json.loads(self.post(self.reg.registration_id).content)['result'], 'invalid')
        self.assertEqual(json.loads(self.post(self.reg.registration_id, manual='1').content)['result'], 'checked_in')

    def test_forged_qr_over_http(self):
        self.client.force_login(self.volunteer)
        data = json.loads(self.post(f'EF1.{self.reg.registration_id}.BADBADBADBADBADBADBA').content)
        self.assertEqual(data['result'], 'invalid')
        self.assertIsNone(data['attendee'])

    def test_participants_cannot_scan(self):
        self.client.force_login(self.participant)
        self.assertEqual(self.post(self.reg.qr_payload).status_code, 403)
        self.reg.refresh_from_db()
        self.assertFalse(self.reg.checked_in)

    def test_other_managers_cannot_scan_here(self):
        self.client.force_login(self.manager2)
        self.assertEqual(self.post(self.reg.qr_payload).status_code, 403)

    def test_anonymous_cannot_scan(self):
        self.assertEqual(self.post(self.reg.qr_payload).status_code, 302)

    def test_get_is_not_allowed(self):
        self.client.force_login(self.volunteer)
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_csrf_protection_is_active(self):
        from django.test import Client
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.volunteer)
        self.assertEqual(strict.post(self.url, {'code': self.reg.qr_payload}).status_code, 403)

    def test_unknown_event_is_404(self):
        self.client.force_login(self.volunteer)
        self.assertEqual(self.client.post(reverse('checkin_scan', args=[99999]), {'code': 'x'}).status_code, 404)


class AttendancePagesTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.assign_volunteer(self.volunteer, self.event)
        self.reg = self.make_reg()
        self.checked = self.make_reg(user=self.other, checked_in=True)

    def test_home_lists_events_a_volunteer_can_scan(self):
        self.client.force_login(self.volunteer)
        resp = self.client.get(reverse('attendance_home'))
        self.assertEqual(resp.status_code, 200)
        self.assertIn(self.event, resp.context['events'])

    def test_manager_home_shows_only_own_events(self):
        foreign = self.make_event(title='Foreign', created_by=self.manager2)
        self.client.force_login(self.manager)
        events = self.client.get(reverse('attendance_home')).context['events']
        self.assertIn(self.event, events)
        self.assertNotIn(foreign, events)

    def test_participants_cannot_open_attendance_pages(self):
        self.client.force_login(self.participant)
        self.assertEqual(self.client.get(reverse('attendance_home')).status_code, 403)
        self.assertEqual(self.client.get(reverse('checkin_desk', args=[self.event.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('attendee_list', args=[self.event.pk])).status_code, 403)

    def test_desk_shows_live_stats(self):
        self.client.force_login(self.volunteer)
        resp = self.client.get(reverse('checkin_desk', args=[self.event.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['stats'], {'registered': 2, 'checked_in': 1, 'remaining': 1, 'percent': 50})

    def test_attendee_list_filters(self):
        self.client.force_login(self.manager)
        url = reverse('attendee_list', args=[self.event.pk])
        self.assertEqual(len(self.client.get(url).context['attendees']), 2)
        self.assertEqual(list(self.client.get(url, {'state': 'in'}).context['attendees']), [self.checked])
        self.assertEqual(list(self.client.get(url, {'state': 'out'}).context['attendees']), [self.reg])
        self.assertEqual(list(self.client.get(url, {'q': self.reg.registration_id}).context['attendees']), [self.reg])

    def test_cancelled_tickets_are_not_in_the_attendee_list(self):
        self.reg.status = 'cancelled'
        self.reg.save()
        self.client.force_login(self.manager)
        attendees = self.client.get(reverse('attendee_list', args=[self.event.pk])).context['attendees']
        self.assertNotIn(self.reg, attendees)

    def test_dashboard_attendance_rate_uses_confirmed_tickets_only(self):
        self.make_reg(user=self.volunteer, status='cancelled')
        self.client.force_login(self.manager)
        resp = self.client.get(reverse('dashboard'))
        self.assertEqual(resp.context['total_registrations'], 2)
        self.assertEqual(resp.context['attendance_rate'], 50)
