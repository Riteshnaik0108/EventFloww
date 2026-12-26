"""Build the agenda shown to everyone, and look for problems the organiser should fix."""
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import List

from django.utils import timezone

from .models import Session


@dataclass
class AgendaItem:
    uid: str
    title: str
    start: object
    end: object
    kind: str                       # 'session' or 'sub_event'
    type_key: str
    type_label: str
    room_name: str = ''
    description: str = ''
    speakers: List[str] = field(default_factory=list)
    speaker_objects: list = field(default_factory=list)
    url: str = ''
    cancelled: bool = False


def build_agenda(event, user, room_id=None, type_key=None):
    """Return a list of {'date', 'items'} dicts, one per day, from sessions and sub-events."""
    sessions = (Session.objects.filter(event=event).select_related('room').prefetch_related('speakers'))
    if room_id:
        sessions = sessions.filter(room_id=room_id)
    if type_key:
        sessions = sessions.filter(session_type=type_key)

    items = []
    for s in sessions:
        speakers = list(s.speakers.all())
        items.append(AgendaItem(
            uid=f'session-{s.pk}', title=s.title, start=s.start_datetime, end=s.end_datetime, kind='session',
            type_key=s.session_type, type_label=s.get_session_type_display(), room_name=s.room.name if s.room else '',
            description=s.description, speakers=[sp.name for sp in speakers], speaker_objects=speakers,
            cancelled=s.is_cancelled))

    if not room_id and not type_key:                     # sub-events are not rooms or session types, so filters hide them
        subs = event.sub_events.all()
        if not user.is_event_staff:
            subs = subs.exclude(status='draft')
        for sub in subs:
            items.append(AgendaItem(
                uid=f'event-{sub.pk}', title=sub.title, start=sub.start_datetime, end=sub.end_datetime,
                kind='sub_event', type_key='subevent', type_label='Sub-event', room_name='',
                description=sub.description, url=sub.get_absolute_url(), cancelled=sub.status == 'cancelled'))

    items.sort(key=lambda i: (i.start, i.end, i.title))
    days = OrderedDict()
    for item in items:
        days.setdefault(timezone.localtime(item.start).date(), []).append(item)
    return [{'date': d, 'items': its} for d, its in days.items()]


def flatten(agenda):
    return [item for day in agenda for item in day['items']]


def schedule_warnings(event):
    """Problems worth fixing, e.g. after the event dates were moved."""
    warnings = []
    sessions = list(Session.objects.filter(event=event, status=Session.Status.SCHEDULED)
                    .select_related('room').prefetch_related('speakers'))
    for s in sessions:
        if s.start_datetime < event.start_datetime or s.end_datetime > event.end_datetime:
            warnings.append(f'“{s.title}” is outside the event dates.')
    for i, a in enumerate(sessions):
        for b in sessions[i + 1:]:
            if a.start_datetime < b.end_datetime and b.start_datetime < a.end_datetime:
                if a.room_id and a.room_id == b.room_id:
                    warnings.append(f'“{a.title}” and “{b.title}” overlap in {a.room.name}.')
                shared = {sp.pk: sp.name for sp in a.speakers.all()} 
                for sp in b.speakers.all():
                    if sp.pk in shared:
                        warnings.append(f'{sp.name} is booked for “{a.title}” and “{b.title}” at the same time.')
    return warnings
