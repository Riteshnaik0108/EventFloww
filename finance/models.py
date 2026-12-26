import os
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from core.choices import SPEND_CATEGORIES

COUNTS_AGAINST_BUDGET = ('approved', 'paid')


def receipt_path(instance, filename):
    """Store receipts under a random name so the file name can never be guessed."""
    extension = os.path.splitext(filename)[1].lower()
    return f'receipts/{uuid.uuid4().hex}{extension}'


class BudgetAllocation(models.Model):
    """How much of an event's budget is planned for one spending category."""
    event = models.ForeignKey('events.Event', on_delete=models.CASCADE, related_name='allocations')
    category = models.CharField(max_length=20, choices=SPEND_CATEGORIES)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['event', 'category'], name='unique_allocation_per_category'),
        ]

    def __str__(self):
        return f'{self.event} · {self.category}: {self.amount}'


class Expense(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending approval'
        APPROVED = 'approved', 'Approved'
        PAID = 'paid', 'Paid'
        REJECTED = 'rejected', 'Rejected'

    class Method(models.TextChoices):
        UPI = 'upi', 'UPI'
        BANK = 'bank_transfer', 'Bank transfer'
        CARD = 'card', 'Card'
        CASH = 'cash', 'Cash'
        CHEQUE = 'cheque', 'Cheque'

    event = models.ForeignKey('events.Event', on_delete=models.CASCADE, related_name='expenses')
    title = models.CharField(max_length=150)
    category = models.CharField(max_length=20, choices=SPEND_CATEGORIES, default='other')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    expense_date = models.DateField(default=timezone.localdate)
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, null=True, blank=True,
                               related_name='expenses')
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    payment_method = models.CharField(max_length=15, choices=Method.choices, blank=True)
    invoice_number = models.CharField(max_length=60, blank=True)
    receipt = models.FileField(upload_to=receipt_path, blank=True,
                               validators=[FileExtensionValidator(['pdf', 'jpg', 'jpeg', 'png'])])
    notes = models.TextField(blank=True)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='expenses_created')
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                    null=True, blank=True, related_name='expenses_approved')
    approved_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-expense_date', '-pk']

    def __str__(self):
        return f'{self.title} ({self.amount})'

    @property
    def counts_against_budget(self):
        return self.status in COUNTS_AGAINST_BUDGET

    @property
    def is_locked(self):
        """Approved and paid expenses cannot be edited (re-open them first)."""
        return self.status in COUNTS_AGAINST_BUDGET
