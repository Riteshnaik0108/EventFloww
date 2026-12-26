from events.permissions import can_manage


def can_view_ticket(user, registration):
    """The attendee, whoever booked it, or staff who manage the event. (Everyone else gets a 404.)"""
    if user.id in (registration.participant_id, registration.booked_by_id):
        return True
    return can_manage(user, registration.event)


def can_cancel(user, registration):
    return registration.is_confirmed and not registration.checked_in and can_view_ticket(user, registration)
