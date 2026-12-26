"""Budget maths and the expense approval workflow. Views call these functions."""
from collections import OrderedDict
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from core.choices import SPEND_CATEGORIES

from .models import COUNTS_AGAINST_BUDGET, Expense
from .templatetags.finance_extras import format_inr

ZERO = Decimal('0')
CATEGORY_LABELS = dict(SPEND_CATEGORIES)

# status -> statuses it may move to
TRANSITIONS = {
    'pending': {'approved', 'rejected'},
    'approved': {'paid', 'pending'},
    'rejected': {'pending'},
    'paid': set(),
}
ACTIONS = {          # button name -> target status
    'approve': 'approved', 'reject': 'rejected', 'pay': 'paid', 'reopen': 'pending',
}


class FinanceError(Exception):
    """A rule was broken; the message is safe to show to the user."""


def _money(value):
    return value if value is not None else ZERO


def spent_for_events(queryset_of_events):
    """Approved + paid spending for a set of events."""
    total = Expense.objects.filter(event__in=queryset_of_events, status__in=COUNTS_AGAINST_BUDGET) \
        .aggregate(total=Sum('amount'))['total']
    return _money(total)


def budget_summary(event):
    """Everything the budget page needs, computed from the database (nothing is hard-coded)."""
    expenses = event.expenses.all()
    totals = expenses.aggregate(
        spent=Sum('amount', filter=Q(status__in=COUNTS_AGAINST_BUDGET)),
        paid=Sum('amount', filter=Q(status='paid')),
        pending=Sum('amount', filter=Q(status='pending')),
    )
    spent, paid, pending = _money(totals['spent']), _money(totals['paid']), _money(totals['pending'])
    budget = event.budget or ZERO
    remaining = budget - spent

    planned = {a.category: a.amount for a in event.allocations.all()}
    actual = {row['category']: row['total'] for row in
              expenses.filter(status__in=COUNTS_AGAINST_BUDGET).values('category').annotate(total=Sum('amount'))}
    rows = []
    for key, label in SPEND_CATEGORIES:
        plan, used = planned.get(key, ZERO), _money(actual.get(key))
        if plan or used:
            rows.append({'key': key, 'label': label, 'planned': plan, 'actual': used,
                         'over': used > plan, 'remaining': plan - used})
    rows.sort(key=lambda r: r['actual'], reverse=True)

    timeline, running = OrderedDict(), ZERO
    daily = (expenses.filter(status__in=COUNTS_AGAINST_BUDGET).values('expense_date')
             .annotate(total=Sum('amount')).order_by('expense_date'))
    for row in daily:
        running += row['total']
        timeline[row['expense_date']] = running

    percent = float(spent / budget * 100) if budget > 0 else None
    return {
        'budget': budget, 'spent': spent, 'paid': paid, 'pending': pending,
        'unpaid_approved': spent - paid, 'remaining': remaining,
        'percent_used': round(percent) if percent is not None else None,
        'over_budget': spent > budget,
        'allocated': sum(planned.values(), ZERO), 'unallocated': budget - sum(planned.values(), ZERO),
        'categories': rows, 'timeline': timeline,
    }


def chart_payload(summary):
    """Plain lists for Chart.js (rendered with json_script)."""
    return {
        'cat_labels': [r['label'] for r in summary['categories']],
        'cat_planned': [float(r['planned']) for r in summary['categories']],
        'cat_actual': [float(r['actual']) for r in summary['categories']],
        'time_labels': [d.strftime('%d %b') for d in summary['timeline']],
        'time_values': [float(v) for v in summary['timeline'].values()],
        'budget': float(summary['budget']),
    }


def change_status(expense, action, user):
    """Move an expense through pending → approved → paid (or rejected).

    The caller must already have checked that `user` may manage the event.
    Approving over the event budget needs a Super Admin.
    """
    target = ACTIONS.get(action)
    if target is None:
        raise FinanceError('Unknown action.')

    with transaction.atomic():
        expense = Expense.objects.select_for_update().select_related('event').get(pk=expense.pk)
        if target not in TRANSITIONS[expense.status]:
            raise FinanceError(f'A {expense.get_status_display().lower()} expense cannot be changed this way.')

        if target == 'approved' and not user.is_super_admin:
            summary = budget_summary(expense.event)
            overshoot = summary['spent'] + expense.amount - summary['budget']
            if overshoot > 0:
                raise FinanceError(
                    f'Approving this would put the event {format_inr(overshoot)} over budget. '
                    'Ask a Super Admin to approve it, or raise the event budget first.')

        now = timezone.now()
        expense.status = target
        if target == 'approved':
            expense.approved_by, expense.approved_at = user, now
        elif target == 'paid':
            expense.paid_at = now
        elif target == 'pending':                      # re-opened: clear the approval trail
            expense.approved_by = expense.approved_at = expense.paid_at = None
        elif target == 'rejected':
            expense.approved_by, expense.approved_at = user, now
        expense.save()
    return expense
