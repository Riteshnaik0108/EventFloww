from itertools import zip_longest

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from events.forms import BootstrapMixin
from events.models import Event

from .models import Registration
from .services import MAX_GROUP_SIZE


class IndividualRegistrationForm(BootstrapMixin, forms.Form):
    name = forms.CharField(max_length=150, label='Full name')
    email = forms.EmailField(label='Email address', help_text='Your ticket details are tied to this email.')
    phone = forms.CharField(max_length=20, required=False, label='Phone (optional)')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


def parse_group_rows(post):
    """Read the dynamic attendee table (name[], email[], phone[]) and validate each row."""
    rows = []
    columns = zip_longest(post.getlist('attendee_name'), post.getlist('attendee_email'),
                          post.getlist('attendee_phone'), fillvalue='')
    for name, email, phone in columns:
        name, email, phone = name.strip(), email.strip().lower(), phone.strip()
        if not (name or email or phone):
            continue                                   # ignore completely empty rows
        errors = []
        if not name:
            errors.append('Name is required.')
        try:
            validate_email(email)
        except ValidationError:
            errors.append('Enter a valid email address.')
        if len(phone) > 20:
            errors.append('Phone number is too long.')
        rows.append({'name': name, 'email': email, 'phone': phone, 'errors': errors})
    return rows


def validate_group(group_name, rows):
    """Return a list of problems with the whole group (empty list = fine)."""
    problems = []
    if not group_name.strip():
        problems.append('Give your group a name (for example “Fernandes family”).')
    if len(rows) < 2:
        problems.append('A group booking needs at least 2 attendees. For one person use Individual.')
    if len(rows) > MAX_GROUP_SIZE:
        problems.append(f'A group can have at most {MAX_GROUP_SIZE} attendees.')
    return problems


class RegistrationFilterForm(BootstrapMixin, forms.Form):
    """Filters for the staff registrations list."""
    q = forms.CharField(required=False, label='Search',
                        widget=forms.TextInput(attrs={'placeholder': 'Name, email or registration ID…'}))
    event = forms.ModelChoiceField(queryset=Event.objects.none(), required=False, empty_label='All events')
    status = forms.ChoiceField(required=False, choices=[('', 'Any status')] + Registration.Status.choices)
    attendance = forms.ChoiceField(required=False, label='Attendance', choices=[
        ('', 'Everyone'), ('in', 'Checked in'), ('out', 'Not checked in')])

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        events = Event.objects.all()
        if user is not None and not user.is_super_admin:
            events = events.filter(created_by=user)
        self.fields['event'].queryset = events
        self.style_fields()
