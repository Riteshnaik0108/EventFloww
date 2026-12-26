from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.db.models import Count, Q
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views import View
from django.views.generic import ListView

from events.models import Event
from registrations.models import Registration

from .models import ScanLog
from .services import attendance_stats, can_scan, process_scan


class ScannerAccessMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Super Admins, Event Managers (own events) and Volunteers may run a check-in desk."""

    def get_event(self):
        if not hasattr(self, '_event'):
            self._event = get_object_or_404(Event, pk=self.kwargs['pk'])
        return self._event

    def test_func(self):
        return can_scan(self.request.user, self.get_event())


class AttendanceHomeView(LoginRequiredMixin, View):
    """Pick which event you are checking people in for."""

    def get(self, request):
        user = request.user
        if not (user.is_event_staff or user.role == user.Role.VOLUNTEER):
            raise PermissionDenied
        events = (Event.objects.filter(status__in=['published', 'ongoing', 'completed'])
                  .select_related('category')
                  .annotate(registered=Count('registrations', filter=Q(registrations__status='confirmed'), distinct=True),
                            inside=Count('registrations', filter=Q(registrations__status='confirmed',
                                                                   registrations__checked_in=True), distinct=True))
                  .order_by('-start_datetime'))
        events = [e for e in events if can_scan(user, e)]
        return render(request, 'attendance/home.html', {'events': events, 'active_page': 'attendance'})


class CheckInDeskView(ScannerAccessMixin, View):
    def get(self, request, pk):
        event = self.get_event()
        return render(request, 'attendance/desk.html', {
            'event': event, 'stats': attendance_stats(event),
            'recent': ScanLog.objects.filter(event=event).select_related('registration', 'scanned_by')[:8],
            'active_page': 'attendance',
        })


class ScanView(ScannerAccessMixin, View):
    """JSON endpoint used by the scanner page (camera, USB scanner or manual entry)."""
    http_method_names = ['post']

    def post(self, request, pk):
        event = self.get_event()
        outcome = process_scan(event, request.POST.get('code', ''), request.user,
                               allow_manual=request.POST.get('manual') == '1')
        reg = outcome.registration
        return JsonResponse({
            'result': outcome.result,
            'ok': outcome.ok,
            'message': outcome.message,
            'attendee': ({'name': reg.attendee_name, 'registration_id': reg.registration_id,
                          'group': reg.group.name if reg.group_id else ''} if reg else None),
            'stats': attendance_stats(event),
        })


class AttendeeListView(ScannerAccessMixin, ListView):
    template_name = 'attendance/attendees.html'
    context_object_name = 'attendees'
    paginate_by = 20

    def get_queryset(self):
        qs = (Registration.objects.filter(event=self.get_event(), status='confirmed')
              .select_related('group', 'checked_in_by').order_by('attendee_name', 'pk'))
        q = self.request.GET.get('q', '').strip()
        if q:
            qs = qs.filter(Q(attendee_name__icontains=q) | Q(attendee_email__icontains=q)
                           | Q(registration_id__icontains=q))
        state = self.request.GET.get('state')
        if state == 'in':
            qs = qs.filter(checked_in=True)
        elif state == 'out':
            qs = qs.filter(checked_in=False)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        params = self.request.GET.copy()
        params.pop('page', None)
        ctx.update(event=self.get_event(), stats=attendance_stats(self.get_event()),
                   querystring=params.urlencode(), q=self.request.GET.get('q', ''),
                   state=self.request.GET.get('state', ''), active_page='attendance')
        return ctx
