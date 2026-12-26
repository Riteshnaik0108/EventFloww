"""The check-in rules. Both the scanner page and the tests call process_scan()."""
from dataclasses import dataclass

from django.utils import timezone

from registrations.models import Registration
from tickets.security import InvalidTicket, parse_scan_input
from volunteers.models import ShiftAssignment

from .models import ScanLog

Result = ScanLog.Result


@dataclass
class ScanOutcome:
    result: str
    message: str
    registration: Registration = None

    @property
    def ok(self):
        return self.result == Result.CHECKED_IN


def can_scan(user, event):
    """Super Admins can scan anywhere, managers at their own events, and volunteers only at events
    where they are booked on a shift."""
    if not user.is_authenticated:
        return False
    if user.is_super_admin:
        return True
    if user.role == user.Role.VOLUNTEER:
        return ShiftAssignment.objects.filter(volunteer=user, shift__event=event,
                                              status__in=('signed_up', 'completed')).exists()
    return user.role == user.Role.MANAGER and event.created_by_id == user.id


def _log(event, user, result, method, raw, registration=None):
    ScanLog.objects.create(event=event, registration=registration, scanned_by=user,
                           result=result, method=method, raw_input=(raw or '')[:120])


def process_scan(event, raw, user, allow_manual=False):
    """Validate a scanned QR (or a typed registration ID) and check the attendee in.

    Steps: verify signature → find ticket → same event? → still confirmed? → claim the check-in.
    The final step is ONE conditional UPDATE ("only if checked_in is still False"), so even if two
    scanners read the same QR at the same instant, exactly one of them wins.
    """
    try:
        reg_id, method = parse_scan_input(raw, allow_plain=allow_manual)
    except InvalidTicket as exc:
        _log(event, user, Result.INVALID, 'manual' if allow_manual else 'qr', raw)
        return ScanOutcome(Result.INVALID, str(exc))

    reg = Registration.objects.select_related('event').filter(registration_id=reg_id).first()
    if reg is None:
        _log(event, user, Result.INVALID, method, raw)
        return ScanOutcome(Result.INVALID, 'No ticket with this ID exists.')

    if reg.event_id != event.pk:
        _log(event, user, Result.WRONG_EVENT, method, raw, reg)
        return ScanOutcome(Result.WRONG_EVENT, f'This ticket is for “{reg.event.title}”, not this event.', reg)

    if not reg.is_confirmed:
        _log(event, user, Result.CANCELLED, method, raw, reg)
        return ScanOutcome(Result.CANCELLED, 'This registration was cancelled. Do not admit.', reg)

    claimed = Registration.objects.filter(
        pk=reg.pk, checked_in=False, status=Registration.Status.CONFIRMED,
    ).update(checked_in=True, checked_in_at=timezone.now(), checked_in_by=user, check_in_method=method)

    reg.refresh_from_db()
    if claimed:
        _log(event, user, Result.CHECKED_IN, method, raw, reg)
        return ScanOutcome(Result.CHECKED_IN, 'Checked in. Welcome!', reg)

    when = timezone.localtime(reg.checked_in_at).strftime('%d %b, %H:%M') if reg.checked_in_at else 'earlier'
    _log(event, user, Result.DUPLICATE, method, raw, reg)
    return ScanOutcome(Result.DUPLICATE, f'Already checked in at {when}. Do not admit twice.', reg)


def attendance_stats(event):
    confirmed = event.registrations.filter(status=Registration.Status.CONFIRMED)
    total = confirmed.count()
    inside = confirmed.filter(checked_in=True).count()
    return {'registered': total, 'checked_in': inside, 'remaining': total - inside,
            'percent': round(inside / total * 100) if total else 0}
