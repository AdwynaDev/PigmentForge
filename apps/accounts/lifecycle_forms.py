from django import forms
from django.conf import settings
from django.utils.translation import gettext_lazy as _


def password_field():
    return forms.CharField(
        label=_("Current password"),
        strip=False,
        max_length=settings.PASSWORD_MAX_LENGTH,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )


class HoldForm(forms.Form):
    current_password = password_field()
    confirm = forms.BooleanField()

    def __init__(self, *args, deletion, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["confirm"].label = (
            _("I want to request deletion of my account.")
            if deletion else _("I want to deactivate my account.")
        )


class RestoreRequestForm(forms.Form):
    email = forms.EmailField(
        label=_("Email address"),
        max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )

    def clean_email(self):
        return self.cleaned_data["email"].lower()


class RestoreConfirmForm(RestoreRequestForm):
    code = forms.RegexField(
        label=_("Reactivation code"),
        regex=r"\A[0-9]{8}\Z",
        max_length=8,
        help_text=_("Enter the 8 digits from your most recent email."),
        widget=forms.PasswordInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}),
    )
    password = password_field()
