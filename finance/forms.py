from decimal import Decimal

from django import forms
from django.core.files.uploadedfile import UploadedFile

from core.choices import SPEND_CATEGORIES
from events.forms import BootstrapMixin
from vendors.models import Vendor

from .models import BudgetAllocation, Expense
from .permissions import managed_events
from .templatetags.finance_extras import format_inr

MAX_RECEIPT_MB = 5


class ExpenseForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Expense
        fields = ['event', 'title', 'category', 'amount', 'expense_date', 'vendor',
                  'payment_method', 'invoice_number', 'receipt', 'notes']
        widgets = {
            'title': forms.TextInput(attrs={'placeholder': 'e.g. Stage and lighting rental'}),
            'amount': forms.NumberInput(attrs={'step': '0.01', 'min': '0.01'}),
            'expense_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
            'receipt': forms.FileInput(attrs={'accept': '.pdf,.jpg,.jpeg,.png'}),
            'notes': forms.Textarea(attrs={'rows': 3}),
        }
        labels = {'amount': 'Amount (₹)', 'expense_date': 'Date', 'invoice_number': 'Invoice / bill no.'}
        help_texts = {'receipt': 'PDF, JPG or PNG, up to 5 MB. Only people who manage this event can open it.'}

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['event'].queryset = managed_events(user) if user is not None else self.fields['event'].queryset
        self.fields['event'].empty_label = 'Select an event'
        self.fields['vendor'].empty_label = 'No vendor / not applicable'
        self.fields['vendor'].queryset = Vendor.objects.all()
        self.fields['payment_method'].choices = [('', 'Not paid yet')] + list(Expense.Method.choices)
        self.style_fields()

    def clean_amount(self):
        amount = self.cleaned_data['amount']
        if amount.as_tuple().exponent < -2:
            raise forms.ValidationError('Use at most 2 decimal places.')
        return amount

    def clean_vendor(self):
        vendor = self.cleaned_data.get('vendor')
        if vendor and vendor.is_blocked and (not self.instance.pk or self.instance.vendor_id != vendor.pk):
            raise forms.ValidationError(f'{vendor.name} is marked “Do not use”. Pick another vendor.')
        return vendor

    def clean_receipt(self):
        receipt = self.cleaned_data.get('receipt')
        if isinstance(receipt, UploadedFile) and receipt.size > MAX_RECEIPT_MB * 1024 * 1024:
            raise forms.ValidationError(f'The receipt must be smaller than {MAX_RECEIPT_MB} MB.')
        return receipt


class ExpenseFilterForm(BootstrapMixin, forms.Form):
    SORTS = [('date_desc', 'Date: newest first'), ('date_asc', 'Date: oldest first'),
             ('amount_desc', 'Amount: high to low'), ('amount_asc', 'Amount: low to high')]
    q = forms.CharField(required=False, label='Search',
                        widget=forms.TextInput(attrs={'placeholder': 'Title, invoice no. or vendor…'}))
    event = forms.ModelChoiceField(queryset=None, required=False, empty_label='All events')
    category = forms.ChoiceField(required=False, choices=[('', 'All categories')] + SPEND_CATEGORIES)
    status = forms.ChoiceField(required=False, choices=[('', 'Any status')] + Expense.Status.choices)
    vendor = forms.ModelChoiceField(queryset=Vendor.objects.all(), required=False, empty_label='All vendors')
    date_from = forms.DateField(required=False, label='From', widget=forms.DateInput(attrs={'type': 'date'}))
    date_to = forms.DateField(required=False, label='To', widget=forms.DateInput(attrs={'type': 'date'}))
    sort = forms.ChoiceField(required=False, label='Sort by', choices=SORTS)

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['event'].queryset = managed_events(user)
        self.style_fields()


class AllocationForm(BootstrapMixin, forms.Form):
    """One amount box per category; blank or 0 means 'nothing planned'."""

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.event = event
        existing = {a.category: a.amount for a in BudgetAllocation.objects.filter(event=event)}
        for key, label in SPEND_CATEGORIES:
            self.fields[f'cat_{key}'] = forms.DecimalField(
                required=False, min_value=Decimal('0'), max_digits=12, decimal_places=2, label=label,
                initial=existing.get(key), widget=forms.NumberInput(attrs={'step': '0.01', 'min': '0'}))
        self.style_fields()

    def category_fields(self):
        return [(key, label, self[f'cat_{key}']) for key, label in SPEND_CATEGORIES]

    def clean(self):
        cleaned = super().clean()
        total = sum((cleaned.get(f'cat_{key}') or Decimal('0') for key, _ in SPEND_CATEGORIES), Decimal('0'))
        if total > self.event.budget:
            raise forms.ValidationError(
                f'The planned amounts add up to {format_inr(total)}, which is more than the event budget '
                f'of {format_inr(self.event.budget)}. Lower an amount or raise the event budget.')
        return cleaned

    def save(self):
        for key, _ in SPEND_CATEGORIES:
            amount = self.cleaned_data.get(f'cat_{key}')
            if amount:
                BudgetAllocation.objects.update_or_create(event=self.event, category=key,
                                                          defaults={'amount': amount})
            else:
                BudgetAllocation.objects.filter(event=self.event, category=key).delete()
