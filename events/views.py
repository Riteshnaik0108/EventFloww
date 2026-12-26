from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.db.models import Count, Q
from django.urls import reverse_lazy
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from accounts.mixins import StaffRequiredMixin
from registrations.models import Registration
from registrations.services import registration_open

from .forms import CategoryForm, EventFilterForm, EventForm
from .models import Event, EventCategory
from .permissions import can_manage


# ---------------------------------------------------------------- helpers

def visible_events(user):
    """Events this user is allowed to see, with registration/sub-event counts."""
    qs = (Event.objects
          .select_related('category', 'parent', 'created_by')
          .annotate(reg_count=Count('registrations', filter=Q(registrations__status='confirmed'), distinct=True),
                    sub_count=Count('sub_events', distinct=True)))
    if not user.is_event_staff:
        qs = qs.exclude(status='draft')       # participants/volunteers never see drafts
    return qs


class EventManageMixin(StaffRequiredMixin):
    """Staff only AND must own the event (or be a Super Admin)."""

    def test_func(self):
        user = self.request.user
        if not user.is_event_staff:
            return False
        return can_manage(user, self.get_object())


# ---------------------------------------------------------------- events

class EventListView(LoginRequiredMixin, ListView):
    model = Event
    template_name = 'events/event_list.html'
    context_object_name = 'events'
    paginate_by = 9
    extra_context = {'active_page': 'events'}

    SORTS = {
        'date_desc': ('-start_datetime', '-pk'),
        'date_asc': ('start_datetime', 'pk'),
        'title': ('title', 'pk'),
        'popular': ('-reg_count', '-start_datetime', 'pk'),
        'created': ('-created_at', '-pk'),
    }

    def get_queryset(self):
        qs = visible_events(self.request.user)
        self.filter_form = EventFilterForm(self.request.GET)
        data = self.filter_form.cleaned_data if self.filter_form.is_valid() else {}

        if data.get('q'):
            q = data['q']
            qs = qs.filter(Q(title__icontains=q) | Q(venue__icontains=q) | Q(description__icontains=q))
        if data.get('category'):
            qs = qs.filter(category=data['category'])
        if data.get('status'):
            qs = qs.filter(status=data['status'])
        if data.get('kind') == 'main':
            qs = qs.filter(parent__isnull=True)
        elif data.get('kind') == 'sub':
            qs = qs.filter(parent__isnull=False)
        if data.get('date_from'):
            qs = qs.filter(start_datetime__date__gte=data['date_from'])
        if data.get('date_to'):
            qs = qs.filter(start_datetime__date__lte=data['date_to'])

        return qs.order_by(*self.SORTS.get(data.get('sort'), self.SORTS['date_desc']))

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        params = self.request.GET.copy()
        params.pop('page', None)
        ctx['filter_form'] = self.filter_form
        ctx['querystring'] = params.urlencode()          # keeps filters while paging
        ctx['has_filters'] = any(value for key, value in params.items() if key != 'sort')
        ctx['total_found'] = ctx['paginator'].count
        ctx['can_create'] = self.request.user.is_event_staff
        return ctx


class EventDetailView(LoginRequiredMixin, DetailView):
    template_name = 'events/event_detail.html'
    context_object_name = 'event'

    def get_queryset(self):
        return visible_events(self.request.user)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user, event = self.request.user, self.object
        ctx['active_page'] = 'events'
        ctx['can_manage'] = can_manage(user, event)
        ctx['sub_events'] = visible_events(user).filter(parent=event).order_by('start_datetime')
        my_tickets = Registration.objects.filter(event=event, status='confirmed').filter(
            Q(participant=user) | Q(booked_by=user))
        ctx['my_ticket_count'] = my_tickets.count()
        ctx['registration_open'] = registration_open(event)
        ctx['session_count'] = event.sessions.exclude(status='cancelled').count()
        if user.is_event_staff:
            ctx['registrations'] = (event.registrations.filter(status='confirmed')
                                    .order_by('-registered_at')[:10])
        return ctx


class EventFormMixin:
    model = Event
    form_class = EventForm
    template_name = 'events/event_form.html'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs


class EventCreateView(StaffRequiredMixin, EventFormMixin, SuccessMessageMixin, CreateView):
    success_message = 'Event “%(title)s” was created.'
    extra_context = {'active_page': 'events', 'page_title': 'Create event'}

    def get_initial(self):
        initial = super().get_initial()
        parent_id = self.request.GET.get('parent', '')
        if parent_id.isdigit():
            parent = Event.objects.filter(pk=parent_id, parent__isnull=True).first()
            if parent:
                initial.update(parent=parent.pk, category=parent.category_id, venue=parent.venue,
                               start_datetime=parent.start_datetime, end_datetime=parent.end_datetime,
                               capacity=parent.capacity)
        return initial

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        return super().form_valid(form)


class EventUpdateView(EventManageMixin, EventFormMixin, SuccessMessageMixin, UpdateView):
    success_message = 'Event “%(title)s” was updated.'
    extra_context = {'active_page': 'events', 'page_title': 'Edit event'}


class EventDeleteView(EventManageMixin, DeleteView):
    model = Event
    template_name = 'confirm_delete.html'
    success_url = reverse_lazy('event_list')
    extra_context = {'active_page': 'events', 'heading': 'Delete event'}

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        event = self.object
        warnings = []
        subs = event.sub_events.count()
        regs = Registration.objects.filter(Q(event=event) | Q(event__parent=event)).count()
        if subs:
            warnings.append(f'{subs} sub-event{"s" if subs != 1 else ""} will be deleted with it.')
        if regs:
            warnings.append(f'{regs} registration{"s" if regs != 1 else ""} will be permanently removed.')
        ctx.update(item_name=event.title, warnings=warnings, cancel_url=event.get_absolute_url())
        return ctx

    def form_valid(self, form):
        title = self.object.title
        response = super().form_valid(form)
        messages.success(self.request, f'Event “{title}” was deleted.')
        return response


# ---------------------------------------------------------------- categories

class CategoryListView(StaffRequiredMixin, ListView):
    model = EventCategory
    template_name = 'events/category_list.html'
    context_object_name = 'categories'
    extra_context = {'active_page': 'categories'}

    def get_queryset(self):
        return EventCategory.objects.annotate(event_count=Count('events'))


class CategoryFormMixin:
    model = EventCategory
    form_class = CategoryForm
    template_name = 'events/category_form.html'
    success_url = reverse_lazy('category_list')


class CategoryCreateView(StaffRequiredMixin, CategoryFormMixin, SuccessMessageMixin, CreateView):
    success_message = 'Category “%(name)s” was created.'
    extra_context = {'active_page': 'categories', 'page_title': 'New category'}


class CategoryUpdateView(StaffRequiredMixin, CategoryFormMixin, SuccessMessageMixin, UpdateView):
    success_message = 'Category “%(name)s” was updated.'
    extra_context = {'active_page': 'categories', 'page_title': 'Edit category'}


class CategoryDeleteView(StaffRequiredMixin, DeleteView):
    model = EventCategory
    template_name = 'confirm_delete.html'
    success_url = reverse_lazy('category_list')
    extra_context = {'active_page': 'categories', 'heading': 'Delete category',
                     'cancel_url': reverse_lazy('category_list')}

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        count = self.object.events.count()
        ctx['item_name'] = self.object.name
        ctx['warnings'] = ([f'{count} event{"s" if count != 1 else ""} will become uncategorised '
                            '(the events themselves are kept).'] if count else [])
        return ctx

    def form_valid(self, form):
        name = self.object.name
        response = super().form_valid(form)
        messages.success(self.request, f'Category “{name}” was deleted.')
        return response
