"""Automated tests for the Event Management module.

Run them with:   python manage.py test events
"""
import shutil
import tempfile
from datetime import timedelta
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import User

from registrations.models import Registration

from .models import Event, EventCategory

TEMP_MEDIA = tempfile.mkdtemp()


def fmt(dt):
    """Format a datetime the way <input type="datetime-local"> submits it."""
    return timezone.localtime(dt).strftime('%Y-%m-%dT%H:%M')


def make_image(name='poster.png'):
    buffer = BytesIO()
    Image.new('RGB', (80, 60), (90, 80, 200)).save(buffer, format='PNG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/png')


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class BaseTestCase(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        make = User.objects.create_user
        self.admin = make('admin1', password='pass12345', role=User.Role.SUPER_ADMIN)
        self.manager = make('manager1', password='pass12345', role=User.Role.MANAGER)
        self.manager2 = make('manager2', password='pass12345', role=User.Role.MANAGER)
        self.volunteer = make('vol1', password='pass12345', role=User.Role.VOLUNTEER)
        self.participant = make('part1', password='pass12345', role=User.Role.PARTICIPANT)
        self.category = EventCategory.objects.create(name='Conference', color='blue', icon='bi-mic')
        self.start = timezone.now() + timedelta(days=10)
        self.end = self.start + timedelta(hours=6)

    def make_event(self, **kwargs):
        data = dict(title='Sample Event', venue='Hall A', start_datetime=self.start,
                    end_datetime=self.end, capacity=50, status='published',
                    created_by=self.manager, category=self.category)
        data.update(kwargs)
        return Event.objects.create(**data)

    def payload(self, **overrides):
        data = {
            'title': 'New Summit', 'category': self.category.pk, 'parent': '',
            'description': 'A great event.', 'venue': 'Panjim Hall',
            'start_datetime': fmt(self.start), 'end_datetime': fmt(self.end),
            'capacity': 100, 'budget': '5000', 'status': 'published',
        }
        data.update(overrides)
        return data


class AccessTests(BaseTestCase):
    def test_anonymous_is_redirected_to_login(self):
        url = reverse('event_list')
        self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")

    def test_participant_cannot_open_create_page(self):
        self.client.force_login(self.participant)
        self.assertEqual(self.client.get(reverse('event_create')).status_code, 403)

    def test_volunteer_cannot_create_event(self):
        self.client.force_login(self.volunteer)
        resp = self.client.post(reverse('event_create'), self.payload())
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(Event.objects.filter(title='New Summit').exists())

    def test_participant_does_not_see_drafts(self):
        self.make_event(title='Secret Draft', status='draft')
        self.make_event(title='Public Gala')
        self.client.force_login(self.participant)
        resp = self.client.get(reverse('event_list'))
        self.assertContains(resp, 'Public Gala')
        self.assertNotContains(resp, 'Secret Draft')
        draft = Event.objects.get(title='Secret Draft')
        self.assertEqual(self.client.get(reverse('event_detail', args=[draft.pk])).status_code, 404)

    def test_participant_sees_no_edit_link(self):
        event = self.make_event()
        self.client.force_login(self.participant)
        resp = self.client.get(event.get_absolute_url())
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, reverse('event_update', args=[event.pk]))
        self.assertNotContains(resp, reverse('event_delete', args=[event.pk]))

    def test_participant_cannot_open_categories(self):
        self.client.force_login(self.participant)
        self.assertEqual(self.client.get(reverse('category_list')).status_code, 403)


class CreateEventTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.manager)

    def test_create_page_loads(self):
        self.assertEqual(self.client.get(reverse('event_create')).status_code, 200)

    def test_manager_creates_event(self):
        resp = self.client.post(reverse('event_create'), self.payload())
        event = Event.objects.get(title='New Summit')
        self.assertRedirects(resp, event.get_absolute_url())
        self.assertEqual(event.created_by, self.manager)
        self.assertEqual(event.capacity, 100)
        self.assertEqual(event.category, self.category)

    def test_end_before_start_is_rejected(self):
        resp = self.client.post(reverse('event_create'),
                                self.payload(end_datetime=fmt(self.start - timedelta(hours=1))))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'must end after')
        self.assertFalse(Event.objects.filter(title='New Summit').exists())

    def test_capacity_must_be_at_least_one(self):
        resp = self.client.post(reverse('event_create'), self.payload(capacity=0))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Event.objects.filter(title='New Summit').exists())

    def test_title_is_required(self):
        resp = self.client.post(reverse('event_create'), self.payload(title=''))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Event.objects.count(), 0)

    def test_poster_upload(self):
        self.client.post(reverse('event_create'), self.payload(poster=make_image()))
        event = Event.objects.get(title='New Summit')
        self.assertTrue(event.poster)
        self.assertTrue(event.poster.name.startswith('posters/'))

    def test_fake_image_is_rejected(self):
        fake = SimpleUploadedFile('poster.png', b'this is not an image', content_type='image/png')
        resp = self.client.post(reverse('event_create'), self.payload(poster=fake))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Event.objects.filter(title='New Summit').exists())


class EditEventTests(BaseTestCase):
    def test_manager_edits_own_event(self):
        event = self.make_event()
        self.client.force_login(self.manager)
        resp = self.client.post(reverse('event_update', args=[event.pk]),
                                self.payload(title='Renamed Event', capacity=75))
        self.assertRedirects(resp, event.get_absolute_url())
        event.refresh_from_db()
        self.assertEqual(event.title, 'Renamed Event')
        self.assertEqual(event.capacity, 75)

    def test_manager_cannot_edit_someone_elses_event(self):
        event = self.make_event(created_by=self.manager2)
        self.client.force_login(self.manager)
        resp = self.client.post(reverse('event_update', args=[event.pk]), self.payload(title='Hacked'))
        self.assertEqual(resp.status_code, 403)
        event.refresh_from_db()
        self.assertEqual(event.title, 'Sample Event')

    def test_super_admin_can_edit_any_event(self):
        event = self.make_event(created_by=self.manager2)
        self.client.force_login(self.admin)
        self.client.post(reverse('event_update', args=[event.pk]), self.payload(title='Admin Edit'))
        event.refresh_from_db()
        self.assertEqual(event.title, 'Admin Edit')

    def test_capacity_cannot_drop_below_registrations(self):
        event = self.make_event(capacity=10)
        for i in range(3):
            Registration.objects.create(event=event, participant=User.objects.create_user(f'p{i}', password='x'))
        self.client.force_login(self.manager)
        resp = self.client.post(reverse('event_update', args=[event.pk]), self.payload(title='Sample Event', capacity=2))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'already registered')
        event.refresh_from_db()
        self.assertEqual(event.capacity, 10)

    def test_remove_poster(self):
        event = self.make_event()
        event.poster.save('p.png', make_image(), save=True)
        self.assertTrue(event.poster)
        self.client.force_login(self.manager)
        self.client.post(reverse('event_update', args=[event.pk]), self.payload(remove_poster='on'))
        event.refresh_from_db()
        self.assertFalse(event.poster)

    def test_status_change(self):
        event = self.make_event(status='draft')
        self.client.force_login(self.manager)
        self.client.post(reverse('event_update', args=[event.pk]), self.payload(status='cancelled'))
        event.refresh_from_db()
        self.assertEqual(event.status, 'cancelled')


class DeleteEventTests(BaseTestCase):
    def test_confirmation_page_shows_title(self):
        event = self.make_event()
        self.client.force_login(self.manager)
        resp = self.client.get(reverse('event_delete', args=[event.pk]))
        self.assertContains(resp, 'Sample Event')
        self.assertTrue(Event.objects.filter(pk=event.pk).exists())   # GET never deletes

    def test_post_deletes_event_sub_events_and_registrations(self):
        parent = self.make_event(title='Parent')
        sub = self.make_event(title='Child', parent=parent,
                              start_datetime=self.start + timedelta(hours=1),
                              end_datetime=self.start + timedelta(hours=2))
        Registration.objects.create(event=parent, participant=self.participant)
        self.client.force_login(self.manager)
        resp = self.client.post(reverse('event_delete', args=[parent.pk]))
        self.assertRedirects(resp, reverse('event_list'))
        self.assertFalse(Event.objects.filter(pk__in=[parent.pk, sub.pk]).exists())
        self.assertEqual(Registration.objects.count(), 0)

    def test_manager_cannot_delete_someone_elses_event(self):
        event = self.make_event(created_by=self.manager2)
        self.client.force_login(self.manager)
        self.assertEqual(self.client.post(reverse('event_delete', args=[event.pk])).status_code, 403)
        self.assertTrue(Event.objects.filter(pk=event.pk).exists())

    def test_participant_cannot_delete(self):
        event = self.make_event()
        self.client.force_login(self.participant)
        self.assertEqual(self.client.post(reverse('event_delete', args=[event.pk])).status_code, 403)
        self.assertTrue(Event.objects.filter(pk=event.pk).exists())


class SubEventTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.parent = self.make_event(title='Main Conference')
        self.client.force_login(self.manager)

    def sub_payload(self, **overrides):
        data = self.payload(title='Opening Keynote', parent=self.parent.pk,
                            start_datetime=fmt(self.start + timedelta(hours=1)),
                            end_datetime=fmt(self.start + timedelta(hours=2)), capacity=30)
        data.update(overrides)
        return data

    def test_create_sub_event(self):
        self.client.post(reverse('event_create'), self.sub_payload())
        sub = Event.objects.get(title='Opening Keynote')
        self.assertEqual(sub.parent, self.parent)
        self.assertTrue(sub.is_sub_event)
        self.assertEqual(list(self.parent.sub_events.all()), [sub])

    def test_create_page_prefills_parent(self):
        resp = self.client.get(reverse('event_create') + f'?parent={self.parent.pk}')
        self.assertEqual(resp.context['form'].initial['parent'], self.parent.pk)

    def test_sub_event_must_fit_inside_parent(self):
        resp = self.client.post(reverse('event_create'),
                                self.sub_payload(start_datetime=fmt(self.start - timedelta(hours=1))))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'must fall within')
        self.assertFalse(Event.objects.filter(title='Opening Keynote').exists())

    def test_sub_events_cannot_be_nested(self):
        sub = self.make_event(title='Level 1', parent=self.parent,
                              start_datetime=self.start + timedelta(hours=1),
                              end_datetime=self.start + timedelta(hours=3))
        resp = self.client.post(reverse('event_create'), self.sub_payload(title='Level 2', parent=sub.pk))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Event.objects.filter(title='Level 2').exists())

    def test_manager_cannot_attach_to_someone_elses_event(self):
        other = self.make_event(title='Not Mine', created_by=self.manager2)
        resp = self.client.post(reverse('event_create'), self.sub_payload(parent=other.pk))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Event.objects.filter(title='Opening Keynote').exists())

    def test_event_with_sub_events_cannot_become_a_sub_event(self):
        self.make_event(title='Child', parent=self.parent,
                        start_datetime=self.start + timedelta(hours=1),
                        end_datetime=self.start + timedelta(hours=2))
        other = self.make_event(title='Other Main')
        resp = self.client.post(reverse('event_update', args=[self.parent.pk]),
                                self.payload(title='Main Conference', parent=other.pk))
        self.assertEqual(resp.status_code, 200)
        self.parent.refresh_from_db()
        self.assertIsNone(self.parent.parent_id)

    def test_detail_page_lists_sub_events(self):
        self.make_event(title='Workshop Session', parent=self.parent,
                        start_datetime=self.start + timedelta(hours=1),
                        end_datetime=self.start + timedelta(hours=2))
        resp = self.client.get(self.parent.get_absolute_url())
        self.assertContains(resp, 'Workshop Session')

    def test_sub_event_page_links_back_to_parent(self):
        sub = self.make_event(title='Workshop Session', parent=self.parent,
                              start_datetime=self.start + timedelta(hours=1),
                              end_datetime=self.start + timedelta(hours=2))
        resp = self.client.get(sub.get_absolute_url())
        self.assertContains(resp, self.parent.get_absolute_url())


class SearchFilterTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.music = EventCategory.objects.create(name='Concert', color='rose', icon='bi-music-note-beamed')
        self.summit = self.make_event(title='Goa Tech Summit', venue='Panjim Hall')
        self.fest = self.make_event(title='Sunset Music Fest', venue='Baga Beach', status='completed',
                                    category=self.music)
        self.draft = self.make_event(title='Hidden Plans', status='draft')
        self.sub = self.make_event(title='Opening Act', parent=self.fest, category=self.music,
                                   start_datetime=self.start + timedelta(hours=1),
                                   end_datetime=self.start + timedelta(hours=2))
        self.client.force_login(self.manager)

    def titles(self, **params):
        resp = self.client.get(reverse('event_list'), params)
        self.assertEqual(resp.status_code, 200)
        return {e.title for e in resp.context['events']}

    def test_no_filters_shows_everything_to_staff(self):
        self.assertEqual(self.titles(), {'Goa Tech Summit', 'Sunset Music Fest', 'Hidden Plans', 'Opening Act'})

    def test_search_by_title(self):
        self.assertEqual(self.titles(q='tech'), {'Goa Tech Summit'})

    def test_search_by_venue(self):
        self.assertEqual(self.titles(q='baga'), {'Sunset Music Fest'})

    def test_search_with_no_match(self):
        self.assertEqual(self.titles(q='zzzzz'), set())

    def test_filter_by_status(self):
        self.assertEqual(self.titles(status='draft'), {'Hidden Plans'})

    def test_filter_by_category(self):
        self.assertEqual(self.titles(category=self.music.pk), {'Sunset Music Fest', 'Opening Act'})

    def test_filter_main_events_only(self):
        self.assertNotIn('Opening Act', self.titles(kind='main'))

    def test_filter_sub_events_only(self):
        self.assertEqual(self.titles(kind='sub'), {'Opening Act'})

    def test_filter_by_date_range(self):
        later = (timezone.localtime(self.start) + timedelta(days=30)).date().isoformat()
        self.assertEqual(self.titles(date_from=later), set())
        self.assertIn('Goa Tech Summit', self.titles(date_to=later))

    def test_combined_filters(self):
        self.assertEqual(self.titles(q='music', status='completed', category=self.music.pk),
                         {'Sunset Music Fest'})

    def test_sort_by_title(self):
        resp = self.client.get(reverse('event_list'), {'sort': 'title'})
        titles = [e.title for e in resp.context['events']]
        self.assertEqual(titles, sorted(titles))

    def test_invalid_filter_value_does_not_crash(self):
        resp = self.client.get(reverse('event_list'), {'date_from': 'not-a-date', 'category': '999'})
        self.assertEqual(resp.status_code, 200)

    def test_topbar_search_url_works(self):
        resp = self.client.get(reverse('event_list') + '?q=tech')
        self.assertContains(resp, 'Goa Tech Summit')


class PaginationTests(BaseTestCase):
    def test_pagination(self):
        for i in range(12):
            self.make_event(title=f'Event {i:02d}')
        self.client.force_login(self.manager)
        page1 = self.client.get(reverse('event_list'))
        page2 = self.client.get(reverse('event_list'), {'page': 2})
        self.assertEqual(len(page1.context['events']), 9)
        self.assertEqual(len(page2.context['events']), 3)
        self.assertEqual(self.client.get(reverse('event_list'), {'page': 99}).status_code, 404)

    def test_filters_survive_paging(self):
        for i in range(12):
            self.make_event(title=f'Gala {i:02d}')
        self.client.force_login(self.manager)
        resp = self.client.get(reverse('event_list'), {'q': 'gala'})
        self.assertContains(resp, 'href="?q=gala&page=2"')


class CategoryTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.manager)

    def test_create_category(self):
        resp = self.client.post(reverse('category_create'), {
            'name': 'Wedding', 'icon': 'bi-heart', 'color': 'amber', 'description': 'Celebrations'})
        self.assertRedirects(resp, reverse('category_list'))
        self.assertTrue(EventCategory.objects.filter(name='Wedding').exists())

    def test_duplicate_name_is_rejected(self):
        resp = self.client.post(reverse('category_create'), {
            'name': 'Conference', 'icon': 'bi-mic', 'color': 'blue', 'description': ''})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(EventCategory.objects.filter(name='Conference').count(), 1)

    def test_edit_category(self):
        self.client.post(reverse('category_update', args=[self.category.pk]), {
            'name': 'Summit', 'icon': 'bi-mic', 'color': 'violet', 'description': ''})
        self.category.refresh_from_db()
        self.assertEqual((self.category.name, self.category.color), ('Summit', 'violet'))

    def test_deleting_category_keeps_events(self):
        event = self.make_event()
        self.client.post(reverse('category_delete', args=[self.category.pk]))
        event.refresh_from_db()
        self.assertIsNone(event.category)
        self.assertFalse(EventCategory.objects.filter(pk=self.category.pk).exists())

    def test_category_list_shows_event_counts(self):
        self.make_event()
        resp = self.client.get(reverse('category_list'))
        self.assertEqual(resp.context['categories'][0].event_count, 1)


class ModelTests(BaseTestCase):
    def test_capacity_helpers(self):
        event = self.make_event(capacity=2)
        self.assertEqual((event.registered_count, event.seats_left, event.is_full), (0, 2, False))
        for i in range(2):
            Registration.objects.create(event=event, participant=User.objects.create_user(f'q{i}', password='x'))
        event = Event.objects.get(pk=event.pk)
        self.assertEqual((event.registered_count, event.seats_left, event.is_full, event.fill_percent),
                         (2, 0, True, 100))

    def test_event_without_category_still_renders(self):
        event = self.make_event(category=None)
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(event.get_absolute_url()).status_code, 200)
        self.assertEqual(self.client.get(reverse('event_list')).status_code, 200)


class DashboardIntegrationTests(BaseTestCase):
    def test_dashboard_reflects_real_events(self):
        self.make_event(title='Dashboard Gala')
        self.client.force_login(self.manager)
        resp = self.client.get(reverse('dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['total_events'], 1)
        self.assertContains(resp, 'Dashboard Gala')
