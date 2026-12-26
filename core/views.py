from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.shortcuts import redirect, render
from django.utils import timezone

from events.models import Event
from finance.permissions import managed_events
from finance.services import spent_for_events
from registrations.models import Registration


@login_required
def dashboard(request):
    # Participants and volunteers have their own home page.
    if not request.user.is_event_staff:
        return redirect('my_dashboard')

    now = timezone.now()
    confirmed = Registration.objects.filter(status='confirmed')

    total_events = Event.objects.count()
    upcoming_events = Event.objects.filter(start_datetime__gte=now).exclude(status='cancelled').count()
    total_registrations = confirmed.count()
    checked_in = confirmed.filter(checked_in=True).count()
    attendance_rate = round(checked_in / total_registrations * 100) if total_registrations else 0
    managed = managed_events(request.user)
    total_budget = managed.aggregate(total=Sum('budget'))['total'] or 0
    total_spent = spent_for_events(managed)

    monthly = (confirmed
               .filter(registered_at__gte=now - timedelta(days=180))
               .annotate(month=TruncMonth('registered_at'))
               .values('month').annotate(count=Count('id')).order_by('month'))

    status_names = dict(Event.STATUS_CHOICES)
    status_rows = Event.objects.values('status').annotate(count=Count('id')).order_by('status')

    chart_data = {
        'reg_labels': [m['month'].strftime('%b %Y') for m in monthly],
        'reg_values': [m['count'] for m in monthly],
        'status_labels': [status_names[s['status']] for s in status_rows],
        'status_values': [s['count'] for s in status_rows],
    }

    recent_events = (Event.objects.select_related('category')
                     .annotate(reg_count=Count('registrations', filter=Q(registrations__status='confirmed')))[:6])

    return render(request, 'core/dashboard.html', {
        'total_events': total_events,
        'upcoming_events': upcoming_events,
        'total_registrations': total_registrations,
        'attendance_rate': attendance_rate,
        'total_budget': total_budget,
        'total_spent': total_spent,
        'recent_events': recent_events,
        'chart_data': chart_data,
        'active_page': 'dashboard',
    })
