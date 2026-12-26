from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django import template

register = template.Library()


def format_inr(value, decimals=0):
    """1234567 -> ₹12,34,567 (Indian digit grouping)."""
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return ''
    negative = amount < 0
    quantum = Decimal(1).scaleb(-decimals)
    amount = abs(amount).quantize(quantum, rounding=ROUND_HALF_UP)
    integer, _, fraction = f'{amount:f}'.partition('.')
    if len(integer) > 3:
        head, tail = integer[:-3], integer[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        integer = ','.join(groups + [tail])
    text = '₹' + integer + (('.' + fraction) if decimals else '')
    return '-' + text if negative and amount else text


@register.filter
def inr(value, decimals=0):
    return format_inr(value, int(decimals))


@register.filter
def percent_class(percent):
    """CSS class for a budget progress bar."""
    if percent is None:
        return ''
    if percent > 100:
        return 'over'
    if percent >= 85:
        return 'warn'
    return ''
