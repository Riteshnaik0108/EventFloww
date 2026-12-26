from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View
from django.views.generic import DetailView, ListView

from accounts.mixins import StaffRequiredMixin
from events.permissions import can_manage
from events.views import visible_events

from .forms import IndividualRegistrationForm, RegistrationFilterForm, parse_group_rows, validate_group
from .models import Registration, RegistrationGroup
from .permissions import can_cancel, can_view_ticket
from volunteers.models import ShiftAssignment
from volunteers.services import hours_for

from .services import (MAX_GROUP_SIZE, RegistrationError, cancel_registration,
                       confirmed_count, register_attendees, registration_open)


class RegisterView(LoginRequiredMixin, View):
    """Register for an event: one person (Individual) or many people (Group)."""
    template_name = 'registrations/register.html'

    def get_event(self, request, event_pk):
        return get_object_or_404(visible_events(request.user), pk=event_pk)

    def render_page(self, request, event, mode, form, rows=None, group_name='', problems=None):
        if rows is None:       # first visit to the group tab: pre-fill the first row with the logged-in user
            user = request.user
            rows = [{'name': user.display_name, 'email': user.email, 'phone': '', 'errors': []},
                    {'name': '', 'email': '', 'phone': '', 'errors': []}]
        seats_left = max(event.capacity - confirmed_count(event), 0)
        return render(request, self.template_name, {
            'event': event, 'mode': mode, 'form': form, 'rows': rows, 'group_name': group_name,
            'problems': problems or [], 'is_open': registration_open(event), 'seats_left': seats_left,
            'max_group_size': MAX_GROUP_SIZE, 'active_page': 'events',
        })

    def get(self, request, event_pk):
        event = self.get_event(request, event_pk)
        mode = 'group' if request.GET.get('mode') == 'group' else 'individual'
        form = IndividualRegistrationForm(initial={'name': request.user.display_name, 'email': request.user.email})
        return self.render_page(request, event, mode, form)

    def post(self, request, event_pk):
        event = self.get_event(request, event_pk)
        if request.POST.get('mode') == 'group':
            return self.post_group(request, event)
        return self.post_individual(request, event)

    def post_individual(self, request, event):
        form = IndividualRegistrationForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            try:
                created, _ = register_attendees(event, request.user, [{
                    'name': data['name'], 'email': data['email'], 'phone': data['phone'],
                    'participant': request.user}])
            except RegistrationError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, 'You are registered! Your ticket is ready below.')
                return redirect(created[0].get_absolute_url())
        return self.render_page(request, event, 'individual', form)

    def post_group(self, request, event):
        group_name = request.POST.get('group_name', '').strip()
        rows = parse_group_rows(request.POST)
        problems = validate_group(group_name, rows)
        form = IndividualRegistrationForm(initial={'name': request.user.display_name, 'email': request.user.email})

        if not problems and not any(r['errors'] for r in rows):
            own_email = (request.user.email or '').lower()
            attendees, linked = [], False
            for r in rows:
                attendee = {'name': r['name'], 'email': r['email'], 'phone': r['phone']}
                if own_email and r['email'] == own_email and not linked:
                    attendee['participant'] = request.user      # the booker's own ticket
                    linked = True
                attendees.append(attendee)
            try:
                created, group = register_attendees(event, request.user, attendees, group_name=group_name)
            except RegistrationError as exc:
                problems.append(str(exc))
            else:
                messages.success(request, f'Group “{group.name}” registered: {len(created)} tickets created.')
                return redirect(group.get_absolute_url())
        return self.render_page(request, event, 'group', form, rows=rows or None,
                                group_name=group_name, problems=problems)


class MyDashboardView(LoginRequiredMixin, View):
    """The participant's home page: tickets, groups, upcoming events."""

    def get(self, request):
        user, now = request.user, timezone.now()
        mine = (Registration.objects.filter(Q(participant=user) | Q(booked_by=user))
                .select_related('event', 'event__category', 'group'))
        upcoming = mine.filter(status='confirmed', event__end_datetime__gte=now).order_by('event__start_datetime')
        past = mine.exclude(pk__in=upcoming.values('pk')).order_by('-event__start_datetime')[:15]
        groups = RegistrationGroup.objects.filter(booked_by=user).select_related('event')

        my_event_ids = mine.filter(status='confirmed').values_list('event_id', flat=True)
        discover = [e for e in (visible_events(user).filter(status='published', end_datetime__gt=now)
                                .exclude(pk__in=my_event_ids).order_by('start_datetime')[:12])
                    if not e.is_full][:4]
        volunteer_shifts, volunteer_hours = [], None
        if user.role == user.Role.VOLUNTEER:
            volunteer_shifts = (ShiftAssignment.objects.filter(volunteer=user, status='signed_up', shift__end_datetime__gte=now)
                                .select_related('shift', 'shift__event').order_by('shift__start_datetime')[:4])
            volunteer_hours = hours_for(user)
        return render(request, 'registrations/my_dashboard.html', {
            'volunteer_shifts': volunteer_shifts, 'volunteer_hours': volunteer_hours,
            'upcoming': upcoming, 'past': past, 'groups': groups, 'discover': discover,
            'attended_count': mine.filter(participant=user, checked_in=True).count(),
            'ticket_count': upcoming.count(), 'group_count': groups.count(),
            'active_page': 'my',
        })


class GroupDetailView(LoginRequiredMixin, DetailView):
    template_name = 'registrations/group_detail.html'
    context_object_name = 'group'
    slug_field = 'group_id'
    slug_url_kwarg = 'group_id'

    def get_queryset(self):
        return RegistrationGroup.objects.select_related('event', 'booked_by')

    def get_object(self, queryset=None):
        group = super().get_object(queryset)
        user = self.request.user
        if group.booked_by_id != user.id and not can_manage(user, group.event):
            raise Http404
        return group

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['tickets'] = self.object.registrations.order_by('attendee_name')
        ctx['active_page'] = 'my'
        return ctx


class RegistrationListView(StaffRequiredMixin, ListView):
    """Staff view: every registration for the events they manage."""
    template_name = 'registrations/registration_list.html'
    context_object_name = 'registrations'
    paginate_by = 15
    extra_context = {'active_page': 'registrations'}

    def get_queryset(self):
        user = self.request.user
        qs = Registration.objects.select_related('event', 'group', 'participant')
        if not user.is_super_admin:
            qs = qs.filter(event__created_by=user)
        self.filter_form = RegistrationFilterForm(self.request.GET, user=user)
        data = self.filter_form.cleaned_data if self.filter_form.is_valid() else {}
        if data.get('q'):
            q = data['q']
            qs = qs.filter(Q(attendee_name__icontains=q) | Q(attendee_email__icontains=q)
                           | Q(registration_id__icontains=q) | Q(group__name__icontains=q))
        if data.get('event'):
            qs = qs.filter(event=data['event'])
        if data.get('status'):
            qs = qs.filter(status=data['status'])
        if data.get('attendance') == 'in':
            qs = qs.filter(checked_in=True)
        elif data.get('attendance') == 'out':
            qs = qs.filter(checked_in=False)
        return qs.order_by('-registered_at', '-pk')

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        params = self.request.GET.copy()
        params.pop('page', None)
        ctx['filter_form'] = self.filter_form
        ctx['querystring'] = params.urlencode()
        ctx['has_filters'] = any(params.values())
        ctx['total_found'] = ctx['paginator'].count
        return ctx


class CancelRegistrationView(LoginRequiredMixin, View):
    """GET shows a confirmation page, POST cancels the ticket."""

    def get_registration(self, request, reg_id):
        reg = get_object_or_404(Registration.objects.select_related('event'), registration_id=reg_id)
        if not can_view_ticket(request.user, reg):
            raise Http404
        return reg

    def get(self, request, reg_id):
        reg = self.get_registration(request, reg_id)
        if not can_cancel(request.user, reg):
            messages.error(request, 'This ticket cannot be cancelled.')
            return redirect(reg.get_absolute_url())
        return render(request, 'confirm_delete.html', {
            'heading': 'Cancel registration', 'item_name': f'{reg.attendee_name} · {reg.event.title}',
            'warnings': ['The seat will be released and the QR code will stop working.'],
            'cancel_url': reg.get_absolute_url(), 'confirm_label': 'Yes, cancel registration',
            'active_page': 'my'})

    def post(self, request, reg_id):
        reg = self.get_registration(request, reg_id)
        if not can_cancel(request.user, reg):
            messages.error(request, 'This ticket cannot be cancelled.')
            return redirect(reg.get_absolute_url())
        try:
            cancel_registration(reg)
        except RegistrationError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f'Registration {reg.registration_id} was cancelled.')
        return redirect('my_dashboard')
