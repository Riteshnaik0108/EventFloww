from django import forms

from events.forms import DT_FORMAT, BootstrapMixin

from .models import Room, Session, Speaker


class SessionForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Session
        fields = ['title', 'session_type', 'description', 'room', 'start_datetime', 'end_datetime', 'speakers', 'status']
        widgets = {
            'title': forms.TextInput(attrs={'placeholder': 'e.g. Opening keynote'}),
            'description': forms.Textarea(attrs={'rows': 3}),
            'start_datetime': forms.DateTimeInput(format=DT_FORMAT, attrs={'type': 'datetime-local'}),
            'end_datetime': forms.DateTimeInput(format=DT_FORMAT, attrs={'type': 'datetime-local'}),
            'speakers': forms.SelectMultiple(attrs={'size': 6}),
        }
        labels = {'session_type': 'Type', 'start_datetime': 'Starts', 'end_datetime': 'Ends'}
        help_texts = {'speakers': 'Hold Ctrl (or Cmd on a Mac) to choose more than one.'}

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.event = event
        self.instance.event = event                      # the model's clean() needs it
        for name in ('start_datetime', 'end_datetime'):
            self.fields[name].input_formats = [DT_FORMAT, '%Y-%m-%dT%H:%M:%S']
        self.fields['room'].queryset = Room.objects.filter(event=event)
        self.fields['room'].empty_label = 'No room (or not needed)'
        self.fields['speakers'].queryset = Speaker.objects.all()
        self.style_fields()

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('start_datetime'), cleaned.get('end_datetime')
        speakers = cleaned.get('speakers')
        if start and end and end > start and speakers and cleaned.get('status') != Session.Status.CANCELLED:
            for speaker in speakers:
                clash = (Session.objects.filter(speakers=speaker, status=Session.Status.SCHEDULED,
                                                start_datetime__lt=end, end_datetime__gt=start)
                         .exclude(pk=self.instance.pk).select_related('event').first())
                if clash:
                    self.add_error('speakers', f'{speaker.name} is already speaking at “{clash.title}” '
                                               f'({clash.event.title}) at that time.')
        return cleaned


class RoomForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Room
        fields = ['name', 'capacity', 'notes']

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.event = event
        self.style_fields()

    def clean_name(self):
        name = self.cleaned_data['name'].strip()
        if Room.objects.filter(event=self.event, name__iexact=name).exists():
            raise forms.ValidationError('This event already has a room with that name.')
        return name


class SpeakerForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Speaker
        fields = ['name', 'job_title', 'organisation', 'email', 'bio']
        widgets = {'bio': forms.Textarea(attrs={'rows': 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


class AgendaFilterForm(BootstrapMixin, forms.Form):
    type = forms.ChoiceField(required=False, choices=[('', 'All session types')] + Session.Type.choices)
    room = forms.ChoiceField(required=False, choices=[('', 'All rooms')])

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['room'].choices = [('', 'All rooms')] + [(str(r.pk), r.name) for r in Room.objects.filter(event=event)]
        self.style_fields()
