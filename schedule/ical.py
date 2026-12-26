"""Minimal iCalendar (.ics) writer, so people can add the agenda to Google, Apple or Outlook calendars."""
from django.utils import timezone

CRLF = '\r\n'


def escape(text):
    """Escape characters that have a special meaning in iCalendar text values (RFC 5545)."""
    return (text or '').replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,').replace('\r\n', '\\n').replace('\n', '\\n')


def fold(line):
    """Lines must be at most 75 bytes; longer ones continue on the next line after a space."""
    raw = line.encode('utf-8')
    if len(raw) <= 75:
        return line
    parts, current, size = [], '', 0
    for char in line:
        width = len(char.encode('utf-8'))
        limit = 75 if not parts else 74                  # continuation lines start with a space
        if size + width > limit:
            parts.append(current)
            current, size = '', 0
        current += char
        size += width
    parts.append(current)
    return (CRLF + ' ').join(parts)


def utc(dt):
    return dt.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def build_ics(event, items):
    """`items` are agenda items (see schedule.services.AgendaItem)."""
    stamp = utc(timezone.now())
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//EventFlow//Schedule//EN', 'CALSCALE:GREGORIAN',
             'METHOD:PUBLISH', f'X-WR-CALNAME:{escape(event.title)}']
    for item in items:
        place = ', '.join(x for x in (item.room_name, event.venue) if x)
        details = item.description
        if item.speakers:
            details = ('Speakers: ' + ', '.join(item.speakers) + ('\n\n' + details if details else ''))
        lines += ['BEGIN:VEVENT', f'UID:{item.uid}@eventflow', f'DTSTAMP:{stamp}',
                  f'DTSTART:{utc(item.start)}', f'DTEND:{utc(item.end)}', f'SUMMARY:{escape(item.title)}',
                  f'LOCATION:{escape(place)}']
        if details:
            lines.append(f'DESCRIPTION:{escape(details)}')
        lines += [f'STATUS:{"CANCELLED" if item.cancelled else "CONFIRMED"}', 'END:VEVENT']
    lines.append('END:VCALENDAR')
    return CRLF.join(fold(line) for line in lines) + CRLF
