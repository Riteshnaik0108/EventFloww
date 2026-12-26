from .models import Event


def can_manage(user, event):
    """Super Admins manage every event; Event Managers manage only the events they created."""
    return user.is_event_staff and (user.is_super_admin or event.created_by_id == user.id)


def managed_events(user):
    """Events this user may manage: everything for a Super Admin, own events for a manager."""
    if not user.is_authenticated or not user.is_event_staff:
        return Event.objects.none()
    if user.is_super_admin:
        return Event.objects.all()
    return Event.objects.filter(created_by=user)
