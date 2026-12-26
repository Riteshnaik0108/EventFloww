from django import forms
from django.contrib.auth.forms import AuthenticationForm


class StyledAuthenticationForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].widget = forms.TextInput(attrs={
            'class': 'form-control', 'placeholder': 'Enter your username', 'autofocus': True})
        self.fields['password'].widget = forms.PasswordInput(attrs={
            'class': 'form-control', 'placeholder': 'Enter your password', 'id': 'passwordInput'})