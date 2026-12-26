import csv
import mimetypes

from django.contrib import messages
from django.contrib.messages.views import SuccessMessageMixin
from django.db.models import Count, Q, Sum
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from accounts.mixins import StaffRequiredMixin
from events.permissions import can_manage
from vendors.models import VendorBooking

from .forms import AllocationForm, ExpenseFilterForm, ExpenseForm
from .models import COUNTS_AGAINST_BUDGET, Expense
from .permissions import managed_events
from .services import ZERO, FinanceError, budget_summary, chart_payload, change_status, spent_for_events


# ---------------------------------------------------------------- helpers

def filtered_expenses(request):
    """The expenses this user may see, narrowed by the filter form. Used by the list AND the CSV export."""
    user = request.user
    qs = (Expense.objects.filter(event__in=managed_events(user))
          .select_related('event', 'vendor', 'created_by'))
    form = ExpenseFilterForm(request.GET, user=user)
    data = form.cleaned_data if form.is_valid() else {}

    if data.get('q'):
        q = data['q']
        qs = qs.filter(Q(title__icontains=q) | Q(invoice_number__icontains=q) | Q(vendor__name__icontains=q))
    if data.get('event'):
        qs = qs.filter(event=data['event'])
    if data.get('category'):
        qs = qs.filter(category=data['category'])
    if data.get('status'):
        qs = qs.filter(status=data['status'])
    if data.get('vendor'):
        qs = qs.filter(vendor=data['vendor'])
    if data.get('date_from'):
        qs = qs.filter(expense_date__gte=data['date_from'])
    if data.get('date_to'):
        qs = qs.filter(expense_date__lte=data['date_to'])

    order = {'date_asc': ('expense_date', 'pk'), 'amount_desc': ('-amount', '-pk'),
             'amount_asc': ('amount', 'pk')}.get(data.get('sort'), ('-expense_date', '-pk'))
    return qs.order_by(*order), form


def safe_next(request, default):
    target = request.POST.get('next') or request.GET.get('next') or ''
    ok = url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure())
    return target if ok and target else default


def csv_safe(value):
    """Stop spreadsheet formula injection: a cell starting with = + - @ is read as a formula."""
    text = '' if value is None else str(value)
    return "'" + text if text[:1] in ('=', '+', '-', '@') else text


# ---------------------------------------------------------------- overview and event budget

class FinanceOverviewView(StaffRequiredMixin, View):
    def get(self, request):
        events = managed_events(request.user)
        rows = []
        annotated = (events.annotate(
            spent=Sum('expenses__amount', filter=Q(expenses__status__in=COUNTS_AGAINST_BUDGET)),
            pending=Sum('expenses__amount', filter=Q(expenses__status='pending')))
            .filter(Q(budget__gt=0) | Q(spent__gt=0)).order_by('-start_datetime'))
        for e in annotated[:15]:
            spent, pending = e.spent or ZERO, e.pending or ZERO
            rows.append({'event': e, 'budget': e.budget, 'spent': spent, 'pending': pending,
                         'remaining': e.budget - spent,
                         'percent': round(float(spent / e.budget * 100)) if e.budget > 0 else None,
                         'over': spent > e.budget})

        total_budget = events.aggregate(t=Sum('budget'))['t'] or ZERO
        total_spent = spent_for_events(events)
        pending_total = (Expense.objects.filter(event__in=events, status='pending')
                         .aggregate(t=Sum('amount'))['t'] or ZERO)
        top = sorted([r for r in rows if r['budget'] > 0], key=lambda r: r['budget'], reverse=True)[:8]
        vendors = (Expense.objects.filter(event__in=events, status__in=COUNTS_AGAINST_BUDGET, vendor__isnull=False)
                   .values('vendor__id', 'vendor__name').annotate(total=Sum('amount')).order_by('-total')[:5])
        return render(request, 'finance/overview.html', {
            'rows': rows, 'total_budget': total_budget, 'total_spent': total_spent,
            'pending_total': pending_total, 'remaining': total_budget - total_spent,
            'alerts': [r for r in rows if r['over'] or (r['percent'] is not None and r['percent'] >= 85)],
            'top_vendors': vendors, 'active_page': 'finance',
            'chart_data': {'labels': [r['event'].title[:22] for r in top],
                           'budget': [float(r['budget']) for r in top],
                           'spent': [float(r['spent']) for r in top]},
        })


class EventBudgetView(StaffRequiredMixin, View):
    def get(self, request, pk):
        event = get_object_or_404(managed_events(request.user), pk=pk)
        summary = budget_summary(event)
        paid_by_vendor = {row['vendor']: row['total'] for row in
                          event.expenses.filter(status='paid', vendor__isnull=False)
                          .values('vendor').annotate(total=Sum('amount'))}
        bookings = list(VendorBooking.objects.filter(event=event).select_related('vendor'))
        for b in bookings:
            b.paid = paid_by_vendor.get(b.vendor_id, ZERO)
        recent = list(event.expenses.select_related('vendor', 'event')[:8])
        for e in recent:
            e.can_act = True                      # this page is only open to people who manage the event
        return render(request, 'finance/event_budget.html', {
            'event': event, 'summary': summary, 'chart_data': chart_payload(summary),
            'recent': recent,
            'counts': {r['status']: r['n'] for r in event.expenses.values('status').annotate(n=Count('id'))},
            'bookings': bookings, 'active_page': 'finance',
        })


class AllocationView(StaffRequiredMixin, View):
    template_name = 'finance/allocations_form.html'

    def get_event(self, request, pk):
        return get_object_or_404(managed_events(request.user), pk=pk)

    def get(self, request, pk):
        event = self.get_event(request, pk)
        return render(request, self.template_name, {
            'event': event, 'form': AllocationForm(event=event), 'active_page': 'finance'})

    def post(self, request, pk):
        event = self.get_event(request, pk)
        form = AllocationForm(request.POST, event=event)
        if form.is_valid():
            form.save()
            messages.success(request, 'Planned budget per category was saved.')
            return redirect('finance_event', pk=event.pk)
        return render(request, self.template_name, {'event': event, 'form': form, 'active_page': 'finance'})


# ---------------------------------------------------------------- expenses

class ExpenseListView(StaffRequiredMixin, ListView):
    template_name = 'finance/expense_list.html'
    context_object_name = 'expenses'
    paginate_by = 15
    extra_context = {'active_page': 'finance'}

    def get_queryset(self):
        qs, self.filter_form = filtered_expenses(self.request)
        self.all_filtered = qs
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        params = self.request.GET.copy()
        params.pop('page', None)
        user = self.request.user
        for expense in ctx['expenses']:
            expense.can_act = can_manage(user, expense.event)
        ctx.update(
            filter_form=self.filter_form, querystring=params.urlencode(),
            has_filters=any(params.values()), total_found=ctx['paginator'].count,
            filtered_total=self.all_filtered.exclude(status='rejected').aggregate(t=Sum('amount'))['t'] or ZERO,
            export_query=params.urlencode())
        return ctx


class ExpenseCreateView(StaffRequiredMixin, SuccessMessageMixin, CreateView):
    model = Expense
    form_class = ExpenseForm
    template_name = 'finance/expense_form.html'
    success_message = 'Expense “%(title)s” was added and is waiting for approval.'
    extra_context = {'active_page': 'finance', 'page_title': 'Add expense'}

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs

    def get_initial(self):
        initial = super().get_initial()
        event_id = self.request.GET.get('event', '')
        if event_id.isdigit() and managed_events(self.request.user).filter(pk=event_id).exists():
            initial['event'] = int(event_id)
        return initial

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        form.instance.status = Expense.Status.PENDING
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('finance_event', args=[self.object.event_id])


class ExpenseOwnerMixin(StaffRequiredMixin):
    """Staff only, and only for expenses of events they manage."""

    def test_func(self):
        user = self.request.user
        return user.is_event_staff and can_manage(user, self.get_object().event)


class ExpenseUpdateView(ExpenseOwnerMixin, SuccessMessageMixin, UpdateView):
    model = Expense
    form_class = ExpenseForm
    template_name = 'finance/expense_form.html'
    success_message = 'Expense “%(title)s” was updated.'
    extra_context = {'active_page': 'finance', 'page_title': 'Edit expense'}

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs

    def locked_redirect(self):
        messages.error(self.request, 'Approved and paid expenses are locked. Re-open it to “pending” first if it must change.')
        return redirect('expense_list')

    def get(self, request, *args, **kwargs):
        if self.get_object().is_locked:
            return self.locked_redirect()
        return super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        if self.get_object().is_locked:
            return self.locked_redirect()
        return super().post(request, *args, **kwargs)

    def get_success_url(self):
        return reverse('finance_event', args=[self.object.event_id])


class ExpenseDeleteView(ExpenseOwnerMixin, DeleteView):
    model = Expense
    template_name = 'confirm_delete.html'
    success_url = reverse_lazy('expense_list')
    extra_context = {'active_page': 'finance', 'heading': 'Delete expense',
                     'cancel_url': reverse_lazy('expense_list')}

    def get(self, request, *args, **kwargs):
        if self.get_object().is_locked:
            messages.error(request, 'Approved and paid expenses cannot be deleted. Re-open or reject it first.')
            return redirect('expense_list')
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['item_name'] = self.object.title
        return ctx

    def form_valid(self, form):
        if self.object.is_locked:
            messages.error(self.request, 'Approved and paid expenses cannot be deleted.')
            return redirect('expense_list')
        title = self.object.title
        if self.object.receipt:
            self.object.receipt.delete(save=False)
        response = super().form_valid(form)
        messages.success(self.request, f'Expense “{title}” was deleted.')
        return response


class ExpenseStatusView(StaffRequiredMixin, View):
    """POST only: approve / reject / pay / reopen."""
    http_method_names = ['post']

    def post(self, request, pk):
        expense = get_object_or_404(Expense.objects.select_related('event'),
                                    pk=pk, event__in=managed_events(request.user))
        if not can_manage(request.user, expense.event):
            raise Http404
        try:
            updated = change_status(expense, request.POST.get('action', ''), request.user)
        except FinanceError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f'“{updated.title}” is now {updated.get_status_display().lower()}.')
        return redirect(safe_next(request, reverse('expense_list')))


class ExpenseReceiptView(StaffRequiredMixin, View):
    """Receipts are private: they are only served to people who manage the event."""

    def get(self, request, pk):
        expense = get_object_or_404(Expense, pk=pk, event__in=managed_events(request.user))
        if not expense.receipt:
            raise Http404
        try:
            handle = expense.receipt.open('rb')
        except FileNotFoundError:
            raise Http404
        content_type = mimetypes.guess_type(expense.receipt.name)[0] or 'application/octet-stream'
        extension = expense.receipt.name.rsplit('.', 1)[-1]
        response = FileResponse(handle, content_type=content_type)
        response['Content-Disposition'] = f'inline; filename="receipt-{expense.pk}.{extension}"'
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'private, no-store'
        return response


class ExpenseExportView(StaffRequiredMixin, View):
    def get(self, request):
        qs, _ = filtered_expenses(request)
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="eventflow-expenses.csv"'
        response.write('\ufeff')                       # lets Excel read ₹ and accents correctly
        writer = csv.writer(response)
        writer.writerow(['ID', 'Date', 'Event', 'Title', 'Category', 'Vendor', 'Amount (INR)', 'Status',
                         'Payment method', 'Invoice no.', 'Added by'])
        for e in qs.iterator():
            writer.writerow([e.pk, e.expense_date.isoformat(), csv_safe(e.event.title), csv_safe(e.title),
                             e.get_category_display(), csv_safe(e.vendor.name if e.vendor else ''), e.amount,
                             e.get_status_display(), e.get_payment_method_display(), csv_safe(e.invoice_number),
                             csv_safe(e.created_by.display_name if e.created_by else '')])
        return response
