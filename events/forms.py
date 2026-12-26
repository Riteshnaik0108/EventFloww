from django import forms
from django.core.files.uploadedfile import UploadedFile

from .models import Event, EventCategory

MAX_POSTER_MB = 5
DT_FORMAT = '%Y-%m-%dT%H:%M'   # what <input type="datetime-local"> sends


class BootstrapMixin:
    """Adds Bootstrap 5 classes to every widget so templates stay clean."""

    def style_fields(self):
        for field in self.fields.values():
            if isinstance(field.widget, forms.CheckboxInput):
                css = 'form-check-input'
            elif isinstance(field.widget, forms.Select):
                css = 'form-select'
            else:
                css = 'form-control'
            existing = field.widget.attrs.get('class', '')
            field.widget.attrs['class'] = f'{existing} {css}'.strip()


class EventForm(BootstrapMixin, forms.ModelForm):
    remove_poster = forms.BooleanField(required=False, label='Remove current poster')

    class Meta:
        model = Event
        fields = ['title', 'category', 'parent', 'description', 'poster', 'venue',
                  'start_datetime', 'end_datetime', 'capacity', 'budget', 'status']
        widgets = {
            'title': forms.TextInput(attrs={'placeholder': 'e.g. Goa Tech Summit 2027'}),
            'description': forms.Textarea(attrs={'rows': 5, 'placeholder': 'What is this event about?'}),
            'poster': forms.FileInput(attrs={'accept': 'image/*'}),
            'venue': forms.TextInput(attrs={'placeholder': 'e.g. Panjim Convention Hall'}),
            'start_datetime': forms.DateTimeInput(format=DT_FORMAT, attrs={'type': 'datetime-local'}),
            'end_datetime': forms.DateTimeInput(format=DT_FORMAT, attrs={'type': 'datetime-local'}),
        }
        labels = {
            'start_datetime': 'Starts',
            'end_datetime': 'Ends',
            'capacity': 'Registration limit',
            'parent': 'Parent event',
            'budget': 'Budget (₹)',
        }
        help_texts = {
            'parent': 'Leave empty for a main event. Pick a parent to make this a sub-event (session, workshop, performance).',
            'capacity': 'Maximum number of people who can register.',
            'poster': 'JPG or PNG, up to 5 MB.',
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ('start_datetime', 'end_datetime'):
            self.fields[name].input_formats = [DT_FORMAT, '%Y-%m-%dT%H:%M:%S']

        self.fields['category'].empty_label = 'Select a category'

        # Only main events can be parents. Managers may only pick their own.
        parents = Event.objects.filter(parent__isnull=True)
        if user is not None and not user.is_super_admin:
            parents = parents.filter(created_by=user)
        if self.instance.pk:
            parents = parents.exclude(pk=self.instance.pk)
        if self.instance.parent_id:
            parents = parents | Event.objects.filter(pk=self.instance.parent_id)
        self.fields['parent'].queryset = parents
        self.fields['parent'].empty_label = 'None, this is a main event'

        self.style_fields()

    def clean_poster(self):
        poster = self.cleaned_data.get('poster')
        if isinstance(poster, UploadedFile) and poster.size > MAX_POSTER_MB * 1024 * 1024:
            raise forms.ValidationError(f'The poster must be smaller than {MAX_POSTER_MB} MB.')
        return poster

    def clean_capacity(self):
        capacity = self.cleaned_data['capacity']
        if self.instance.pk:
            taken = self.instance.registrations.filter(status='confirmed').count()
            if capacity < taken:
                raise forms.ValidationError(
                    f'{taken} people have already registered, so the limit cannot go below {taken}.')
        return capacity

    def clean(self):
        cleaned = super().clean()
        parent = cleaned.get('parent')
        if parent and self.instance.pk and self.instance.sub_events.exists():
            self.add_error('parent', 'This event has sub-events, so it cannot become a sub-event itself.')
        return cleaned

    def save(self, commit=True):
        event = super().save(commit=False)
        if self.cleaned_data.get('remove_poster') and not self.files.get('poster'):
            event.poster = ''
        if commit:
            event.save()
            self.save_m2m()
        return event


class EventFilterForm(BootstrapMixin, forms.Form):
    SORT_CHOICES = [
        ('date_desc', 'Date: newest first'),
        ('date_asc', 'Date: oldest first'),
        ('title', 'Title: A to Z'),
        ('popular', 'Most registrations'),
        ('created', 'Recently added'),
    ]
    KIND_CHOICES = [('', 'Main events and sub-events'), ('main', 'Main events only'), ('sub', 'Sub-events only')]

    q = forms.CharField(required=False, label='Search',
                        widget=forms.TextInput(attrs={'placeholder': 'Title, venue or description…'}))
    category = forms.ModelChoiceField(queryset=EventCategory.objects.all(), required=False,
                                      empty_label='All categories')
    status = forms.ChoiceField(required=False, choices=[('', 'All statuses')] + Event.STATUS_CHOICES)
    kind = forms.ChoiceField(required=False, label='Type', choices=KIND_CHOICES)
    date_from = forms.DateField(required=False, label='From date',
                                widget=forms.DateInput(attrs={'type': 'date'}))
    date_to = forms.DateField(required=False, label='To date',
                              widget=forms.DateInput(attrs={'type': 'date'}))
    sort = forms.ChoiceField(required=False, label='Sort by', choices=SORT_CHOICES)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


class CategoryForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = EventCategory
        fields = ['name', 'icon', 'color', 'description']
        widgets = {'name': forms.TextInput(attrs={'placeholder': 'e.g. Conference'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()
