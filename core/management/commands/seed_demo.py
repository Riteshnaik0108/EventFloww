import io
import random
import textwrap
from datetime import timedelta
from decimal import Decimal

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.utils import timezone
from django.utils.text import slugify
from PIL import Image, ImageDraw, ImageFont

from accounts.models import User
from events.models import Event, EventCategory
from finance.models import BudgetAllocation, Expense
from registrations.models import Registration, RegistrationGroup
from schedule.models import Room, Session, Speaker
from vendors.models import Vendor, VendorBooking
from volunteers.models import Shift, ShiftAssignment, VolunteerProfile

CATEGORIES = [
    # name, icon, colour, description, poster gradient (top RGB, bottom RGB)
    ('Conference', 'bi-mic', 'blue', 'Talks, summits and industry meetups', ((37, 99, 235), (124, 58, 237))),
    ('Workshop', 'bi-easel', 'violet', 'Hands-on learning sessions', ((124, 58, 237), (59, 130, 246))),
    ('Concert', 'bi-music-note-beamed', 'rose', 'Live music and performances', ((225, 29, 72), (124, 58, 237))),
    ('Corporate', 'bi-briefcase', 'cyan', 'Company galas and offsites', ((8, 145, 178), (99, 102, 241))),
    ('Wedding', 'bi-heart', 'amber', 'Weddings and celebrations', ((217, 119, 6), (244, 63, 94))),
]

# title, category, venue, day offset, status, budget, capacity, owner, description, sub-events
# sub-event = (title, hours after parent start, duration in hours)
EVENTS = [
    ('Goa Tech Summit', 'Conference', 'Panjim Convention Hall', -120, 'completed', 250000, 150, 'manager',
     'A full-day summit bringing together developers, founders and designers from across Goa.',
     [('Opening Keynote', 0, 1), ('AI in Practice Panel', 2, 1), ('Startup Showcase', 5, 2)]),
    ('Design Thinking Workshop', 'Workshop', 'Mapusa Community Centre', -75, 'completed', 80000, 20, 'manager',
     'A small, hands-on workshop on solving real problems with design thinking.', []),
    ('Sunset Music Fest', 'Concert', 'Baga Beach Arena', -30, 'completed', 600000, 120, 'priya',
     'An open-air evening of live music by the sea.',
     [('Opening Act', 1, 1), ('Headliner Set', 4, 2)]),
    ('Annual Corporate Gala', 'Corporate', 'Taj Resort, Candolim', 10, 'published', 900000, 100, 'manager',
     'Dinner, awards and entertainment to celebrate the year.',
     [('Welcome Reception', 0, 1), ('Awards Dinner', 2, 3)]),
    ('Startup Pitch Day', 'Conference', 'Porvorim Tech Park', 25, 'published', 300000, 80, 'priya',
     'Ten early-stage startups pitch to a panel of investors.',
     [('Pitch Round 1', 1, 2), ('Investor Q&A', 4, 1)]),
    ('Photography Walk', 'Workshop', 'Old Goa Heritage Trail', 5, 'published', 15000, 25, 'priya',
     'A guided morning walk through the churches of Old Goa.', []),
    ('Wedding Expo 2027', 'Wedding', 'Margao Exhibition Centre', 50, 'draft', 450000, 200, 'manager',
     'Vendors, planners and venues under one roof.', []),
]


VENDORS = [
    # name, category, rating, status, contact, phone, email, GST
    ('Spice Route Caterers', 'catering', 4, 'active', 'Joaquim Dias', '9822011101', 'bookings@spiceroute.example', '30AAACS1234F1Z5'),
    ('Stagecraft AV', 'av', 5, 'active', 'Nikhil Prabhu', '9822011102', 'hello@stagecraft.example', '30AAACS2345G1Z4'),
    ('Bloom & Co Decor', 'decor', 4, 'active', 'Sneha Kamat', '9822011103', 'studio@bloomco.example', '30AAACB3456H1Z3'),
    ('Lensflare Studios', 'photography', 5, 'active', 'Aaron Fernandes', '9822011104', 'shoot@lensflare.example', '30AAACL4567J1Z2'),
    ('Konkan Cabs', 'transport', 3, 'active', 'Ravi Gawas', '9822011105', 'ops@konkancabs.example', ''),
    ('PrintWorks Goa', 'marketing', 4, 'active', 'Dilip Naik', '9822011106', 'orders@printworks.example', '30AAACP5678K1Z1'),
    ('Sunset Sound Collective', 'entertainment', 4, 'active', 'Mira D\'Souza', '9822011107', 'gigs@sunsetsound.example', ''),
    ('SafeGuard Security', 'staffing', 3, 'inactive', 'Capt. Prabhakar', '9822011108', 'duty@safeguard.example', '30AAACS6789L1Z0'),
    ('Shady Deals Pvt Ltd', 'other', 1, 'blocked', 'Unknown', '9000000000', '', ''),
]
VENDOR_FOR = {'catering': 'Spice Route Caterers', 'av': 'Stagecraft AV', 'decor': 'Bloom & Co Decor',
              'photography': 'Lensflare Studios', 'transport': 'Konkan Cabs', 'marketing': 'PrintWorks Goa',
              'entertainment': 'Sunset Sound Collective'}
SPLIT = {'venue': .22, 'catering': .25, 'av': .10, 'decor': .08, 'photography': .04, 'marketing': .08,
         'staffing': .07, 'transport': .04, 'entertainment': .06}
EXPENSE_TITLES = {
    'venue': ['Hall rental', 'Venue deposit'], 'catering': ['Lunch and tea service', 'Snacks and beverages'],
    'av': ['Stage and lighting rental', 'Microphones and speakers'], 'decor': ['Stage backdrop and flowers', 'Signage and banners'],
    'photography': ['Photo and video coverage'], 'marketing': ['Posters and flyers', 'Social media ads'],
    'staffing': ['Event security staff', 'Registration desk staff'], 'transport': ['Guest shuttle service'],
    'entertainment': ['Live performance fee'],
}
# title -> share of each category's plan that is actually spent
SPEND_FACTOR = {'Goa Tech Summit': .93, 'Design Thinking Workshop': .88, 'Sunset Music Fest': 1.12,
                'Annual Corporate Gala': .46, 'Startup Pitch Day': .9, 'Photography Walk': .35}


VOLUNTEERS = [
    # username, first, last, skills, availability
    ('anjali', 'Anjali', 'Kamat', 'Registration desk, Hospitality', 'Weekends'),
    ('rahul', 'Rahul', 'Shetty', 'First aid, Crowd management', 'Evenings and weekends'),
    ('sana', 'Sana', 'Fernandes', 'Photography, Social media', 'Weekends'),
    ('kabir', 'Kabir', 'Naik', 'Stage crew, Sound basics', 'Any day after 4 pm'),
    ('tara', 'Tara', 'Desai', 'Registration desk, Languages (Konkani, Hindi)', 'Weekends'),
    ('neil', 'Neil', 'Pereira', 'Driving, Logistics', 'Flexible'),
    ('meera', 'Meera', 'Gaonkar', 'Hospitality, Ushering', 'Weekends'),
]
SHIFT_PLANS = [
    # title, location, start hour, end hour, slots
    ('Registration desk', 'Main entrance', 0, 4, 3),
    ('Hospitality and ushers', 'Foyer', 0, 8, 2),
    ('Stage and AV crew', 'Main hall', 1, 7, 2),
]
SPEAKERS = [
    ('Dr. Aditi Rao', 'Chief Scientist', 'Konkan AI Labs', 'Applied AI and its limits.'),
    ('Marcus D\'Souza', 'Founder', 'Beachside Ventures', 'Early-stage investor and ex-founder.'),
    ('Priyanka Joshi', 'Engineering Manager', 'Mandovi Systems', 'Builds developer platforms.'),
    ('Samuel Pinto', 'Design Lead', 'Pixel Feni Studio', 'Design thinking facilitator.'),
    ('Farah Khan', 'Photographer', 'Independent', 'Heritage and street photography.'),
    ('Vivek Naik', 'CEO', 'Goa Logistics Co.', 'Operations and leadership.'),
    ('Ingrid Fernandes', 'Event Producer', 'Sunset Sessions', 'Live music production.'),
    ('Rohan Kulkarni', 'Principal Engineer', 'Zuari Cloud', 'Cloud architecture and reliability.'),
]
SCHEDULES = {
    # title -> (rooms [name, seats], sessions [title, type, room index or None, start h, end h, speaker indexes])
    'Goa Tech Summit': ([('Main Hall', 300), ('Workshop Lab', 60), ('Foyer', None)], [
        ('Welcome and registration', 'break', 2, 0, 1, []), ('Keynote: The next decade of Goa tech', 'keynote', 0, 1, 2, [0]),
        ('Panel: Building products in India', 'panel', 0, 2, 3.5, [2, 7]), ('Workshop: Building with Django', 'workshop', 1, 2, 4, [0]),
        ('Lunch break', 'break', 2, 4, 5, []), ('Lightning talks', 'talk', 0, 5, 6.5, [7]), ('Closing remarks', 'talk', 0, 7, 8, [0])]),
    'Design Thinking Workshop': ([('Studio', 25)], [
        ('Introduction and warm-up', 'talk', 0, 0, 1, [3]), ('Empathy mapping', 'workshop', 0, 1, 3, [3]),
        ('Tea break', 'break', None, 3, 3.5, []), ('Prototype and present', 'workshop', 0, 3.5, 6, [3])]),
    'Annual Corporate Gala': ([('Grand Ballroom', 250), ('Terrace', 80)], [
        ('Welcome drinks', 'networking', 1, 0, 1.5, []), ('Chairman\'s address', 'keynote', 0, 1.5, 2.5, [5]),
        ('Awards ceremony', 'talk', 0, 2.5, 4.5, []), ('Dinner', 'break', 0, 4.5, 6, []), ('Live music and dancing', 'networking', 0, 6, 8, [6])]),
    'Startup Pitch Day': ([('Pitch Arena', 120), ('Investor Lounge', 30)], [
        ('Registration and coffee', 'break', 1, 0, 1, []), ('Opening: why Goa for startups', 'keynote', 0, 1, 2, [1]),
        ('Pitch session 1', 'talk', 0, 2, 4, [1, 5]), ('Lunch and networking', 'networking', 1, 4, 5, []),
        ('Pitch session 2', 'talk', 0, 5, 7, [1, 5]), ('Investor Q&A', 'panel', 0, 7, 8, [1, 5, 0])]),
    'Photography Walk': ([('Old Goa Trail', None)], [
        ('Meet at the cathedral steps', 'networking', 0, 0, 0.5, []), ('Guided walk and shooting tips', 'workshop', 0, 0.5, 3, [4]),
        ('Chai and photo review', 'break', None, 3, 4, [4])]),
}


def make_poster(title, palette):
    """Draw a gradient poster with the event title (no external files needed)."""
    width, height = 900, 600
    top, bottom = palette
    img = Image.new('RGB', (width, height))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / height
        draw.line([(0, y), (width, y)],
                  fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    try:
        font = ImageFont.load_default(size=58)
    except Exception:
        font = ImageFont.load_default()
    draw.multiline_text((60, 190), '\n'.join(textwrap.wrap(title, width=16)),
                        fill=(255, 255, 255), font=font, spacing=14)
    buffer = io.BytesIO()
    img.save(buffer, format='JPEG', quality=88)
    return ContentFile(buffer.getvalue())


class Command(BaseCommand):
    help = 'Creates demo categories, events, sub-events, users and registrations'

    def seed_finance(self, owners):
        """Vendors, budget plans, expenses and bookings (only when no vendors exist yet)."""
        if Vendor.objects.exists():
            return
        rng = random.Random(7)
        today = timezone.localdate()
        admin = User.objects.filter(is_superuser=True).first()
        vendors = {}
        for name, cat, rating, status, contact, phone, email, gst in VENDORS:
            vendors[name] = Vendor.objects.create(
                name=name, category=cat, rating=rating, status=status, contact_person=contact, phone=phone,
                email=email, tax_id=gst, created_by=owners['manager'])

        def rupees(value):
            return Decimal(int(round(value / 500.0)) * 500)

        for title, factor in SPEND_FACTOR.items():
            event = Event.objects.filter(title=title, parent__isnull=True).first()
            if event is None:
                continue
            owner = event.created_by or owners['manager']
            approver = admin or owner
            completed = event.status == 'completed'
            spent_by_vendor = {}
            for cat, share in SPLIT.items():
                planned = float(event.budget) * share
                BudgetAllocation.objects.create(event=event, category=cat, amount=rupees(planned))
                parts = EXPENSE_TITLES[cat][:2 if planned > 40000 else 1]
                for i, label in enumerate(parts):
                    amount = rupees(planned * factor / len(parts))
                    if amount <= 0:
                        continue
                    roll = rng.random()
                    if completed:
                        status = 'paid' if roll < .9 else 'approved'
                    elif factor < .5:
                        status = 'paid' if roll < .35 else ('approved' if roll < .65 else 'pending')
                    else:
                        status = 'paid' if roll < .5 else ('approved' if roll < .85 else 'pending')
                    when = (event.start_datetime.date() - timedelta(days=rng.randint(2, 30))) if completed \
                        else today - timedelta(days=rng.randint(1, 25))
                    vendor = vendors.get(VENDOR_FOR.get(cat, ''))
                    expense = Expense.objects.create(
                        event=event, title=label, category=cat, amount=amount, expense_date=when, vendor=vendor,
                        status=status, created_by=owner, invoice_number=f'INV-{rng.randint(1000, 9999)}',
                        payment_method='bank_transfer' if status == 'paid' else '',
                        approved_by=approver if status in ('approved', 'paid') else None,
                        approved_at=timezone.now() if status in ('approved', 'paid') else None,
                        paid_at=timezone.now() if status == 'paid' else None)
                    if vendor:
                        spent_by_vendor[vendor] = spent_by_vendor.get(vendor, 0) + expense.amount
            for vendor, total in spent_by_vendor.items():
                VendorBooking.objects.create(
                    vendor=vendor, event=event, service=f'{vendor.get_category_display()} services',
                    agreed_amount=rupees(float(total) * 1.04), created_by=owner,
                    status='completed' if completed else 'confirmed')
            if title == 'Annual Corporate Gala':                       # a rejected claim and a proposal
                Expense.objects.create(event=event, title='Unapproved chauffeur service', category='transport',
                                       amount=Decimal('18500'), expense_date=today - timedelta(days=3),
                                       status='rejected', created_by=owner, approved_by=approver,
                                       approved_at=timezone.now(), notes='Duplicate of the shuttle booking.')
                VendorBooking.objects.create(vendor=vendors['SafeGuard Security'], event=event,
                                             service='Event security (quote requested)', agreed_amount=Decimal('45000'),
                                             status='proposed', created_by=owner)

    def seed_operations(self, owners):
        """Volunteers with shifts and hours, plus rooms, speakers and agendas (only on a first run)."""
        rng = random.Random(11)
        now = timezone.now()
        volunteer = User.objects.filter(username='volunteer').first()
        if not Shift.objects.exists():
            people = [volunteer] if volunteer else []
            for username, first, last, skills, availability in VOLUNTEERS:
                user, created = User.objects.get_or_create(username=username, defaults={
                    'role': 'volunteer', 'first_name': first, 'last_name': last, 'email': f'{username}@example.com'})
                if created:
                    user.set_password('demo12345')
                    user.save()
                VolunteerProfile.objects.get_or_create(user=user, defaults={
                    'skills': skills, 'availability': availability, 'phone': f'98220{rng.randint(10000, 99999)}',
                    'emergency_contact': 'Family contact', 'emergency_phone': f'98230{rng.randint(10000, 99999)}'})
                people.append(user)
            if volunteer:
                VolunteerProfile.objects.get_or_create(user=volunteer, defaults={
                    'skills': 'First aid, Registration desk, Scanning tickets', 'availability': 'Weekends and evenings',
                    'phone': '9822012345', 'emergency_contact': 'Family contact', 'emergency_phone': '9823012345'})

            for title in ('Goa Tech Summit', 'Design Thinking Workshop', 'Sunset Music Fest', 'Annual Corporate Gala',
                          'Startup Pitch Day', 'Photography Walk'):
                event = Event.objects.filter(title=title, parent__isnull=True).first()
                if event is None:
                    continue
                owner = event.created_by or owners['manager']
                completed = event.status == 'completed'
                used = set()
                # the demo volunteer is always on the first shift, so the scanner works for them at upcoming events
                for index, (label, place, start_h, end_h, slots) in enumerate(SHIFT_PLANS):
                    start = event.start_datetime + timedelta(hours=start_h)
                    shift = Shift.objects.create(event=event, title=label, location=place, start_datetime=start,
                                                 end_datetime=event.start_datetime + timedelta(hours=end_h), slots=slots,
                                                 description='Arrive 15 minutes early and check in with the shift lead.',
                                                 created_by=owner)
                    pool = [p for p in people if p.pk not in used]
                    chosen = ([volunteer] if volunteer and index == 0 and volunteer.pk not in used else [])
                    chosen += rng.sample([p for p in pool if p not in chosen], k=min(len(pool) - len(chosen), rng.randint(1, slots)))
                    for person in chosen[:slots - (0 if completed else rng.choice([0, 1]))]:
                        used.add(person.pk)
                        a = ShiftAssignment(shift=shift, volunteer=person, assigned_by=owner if rng.random() < .3 else None)
                        if completed:
                            if rng.random() < .12:
                                a.status = 'no_show'
                            else:
                                a.status, a.hours = 'completed', shift.duration_hours
                        a.save()

        if not Speaker.objects.exists():
            speakers = [Speaker.objects.create(name=n, job_title=t, organisation=o, bio=b, created_by=owners['manager'],
                                               email=f'{n.split()[-1].lower().strip(chr(39))}@example.com')
                        for n, t, o, b in SPEAKERS]
            for title, (rooms, sessions) in SCHEDULES.items():
                event = Event.objects.filter(title=title, parent__isnull=True).first()
                if event is None:
                    continue
                made = [Room.objects.create(event=event, name=n, capacity=c) for n, c in rooms]
                for label, kind, room_i, start_h, end_h, speaker_ids in sessions:
                    session = Session.objects.create(
                        event=event, title=label, session_type=kind, room=made[room_i] if room_i is not None else None,
                        start_datetime=event.start_datetime + timedelta(hours=start_h),
                        end_datetime=event.start_datetime + timedelta(hours=end_h), created_by=event.created_by,
                        description='Details will be shared at the venue.' if kind in ('keynote', 'panel') else '')
                    session.speakers.set([speakers[i] for i in speaker_ids])

    def handle(self, *args, **options):
        now = timezone.now()

        owners = {}
        for username, first, last in (('manager', 'Maya', 'Fernandes'), ('priya', 'Priya', 'Naik')):
            user, created = User.objects.get_or_create(
                username=username, defaults={'role': 'manager', 'first_name': first, 'last_name': last})
            if created:
                user.set_password('demo12345')
                user.save()
            owners[username] = user

        volunteer, created = User.objects.get_or_create(
            username='volunteer', defaults={'role': 'volunteer', 'first_name': 'Vikram', 'last_name': 'Gaonkar'})
        if created:
            volunteer.set_password('demo12345')
            volunteer.save()

        people = []
        for i in range(1, 31):
            user, created = User.objects.get_or_create(
                username=f'guest{i}', defaults={'role': 'participant', 'first_name': f'Guest{i}',
                                            'email': f'guest{i}@example.com'})
            if created:
                user.set_password('demo12345')
                user.save()
            people.append(user)

        categories, palettes = {}, {}
        for name, icon, color, description, palette in CATEGORIES:
            categories[name], _ = EventCategory.objects.get_or_create(
                name=name, defaults={'icon': icon, 'color': color, 'description': description})
            palettes[name] = palette

        for (title, cat, venue, offset, status, budget, capacity, owner, description, subs) in EVENTS:
            start = (now + timedelta(days=offset)).replace(hour=10, minute=0, second=0, microsecond=0)
            event, created = Event.objects.get_or_create(title=title, defaults={
                'category': categories[cat], 'venue': venue, 'description': description,
                'start_datetime': start, 'end_datetime': start + timedelta(hours=8),
                'capacity': capacity, 'budget': budget, 'status': status, 'created_by': owners[owner]})
            if not created:
                continue
            event.poster.save(f'{slugify(title)}.jpg', make_poster(title, palettes[cat]), save=True)

            attendees = []
            if status != 'draft':
                count = capacity if capacity <= 20 else random.randint(8, 25)
                attendees = random.sample(people, min(count, len(people)))
                for person in attendees:
                    arrived = status == 'completed' and random.random() < 0.8
                    Registration.objects.create(
                        event=event, participant=person,
                        registered_at=start - timedelta(days=random.randint(1, 60)),
                        checked_in=arrived, checked_in_at=start if arrived else None,
                        checked_in_by=volunteer if arrived else None,
                        check_in_method='qr' if arrived else '')

                if title == 'Annual Corporate Gala':       # a sample group booking made by guest1
                    booker = people[0]
                    group = RegistrationGroup.objects.create(name='Naik family', event=event, booked_by=booker)
                    for name, email in (('Anita Naik', 'anita.naik@example.com'),
                                        ('Rohan Naik', 'rohan.naik@example.com'),
                                        ('Meera Naik', 'meera.naik@example.com')):
                        Registration.objects.create(event=event, group=group, booked_by=booker,
                                                    attendee_name=name, attendee_email=email)

            for sub_title, hours_in, hours_long in subs:
                sub_start = start + timedelta(hours=hours_in)
                sub = Event.objects.create(
                    title=sub_title, category=categories[cat], venue=venue, parent=event,
                    start_datetime=sub_start, end_datetime=sub_start + timedelta(hours=hours_long),
                    capacity=max(capacity // 2, 5), budget=0, status=status, created_by=owners[owner])
                for person in random.sample(attendees, min(len(attendees), random.randint(4, 10))):
                    arrived = status == 'completed' and random.random() < 0.8
                    Registration.objects.create(
                        event=sub, participant=person,
                        registered_at=start - timedelta(days=random.randint(1, 30)),
                        checked_in=arrived, checked_in_at=sub_start if arrived else None,
                        checked_in_by=volunteer if arrived else None,
                        check_in_method='qr' if arrived else '')

        self.seed_finance(owners)
        self.seed_operations(owners)

        self.stdout.write(self.style.SUCCESS(
            'Demo data created. Log in as manager, priya, volunteer or guest1 (password demo12345).'))
