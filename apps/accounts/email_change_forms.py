from django import forms
from django.conf import settings
from django.utils.translation import gettext_lazy as _


class EmailChangeForm(forms.Form):
    new_email = forms.EmailField(
        label=_("New email address"),
        max_length=254,
        widget=forms.EmailInput(
            attrs={
                "autocomplete": "email",
                "autofocus": True,
            }
        ),
    )

    current_password = forms.CharField(
        label=_("Current password"),
        strip=False,
        max_length=settings.PASSWORD_MAX_LENGTH,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "current-password",
            }
        ),
    )

    def clean_new_email(self):
        return (
            self.cleaned_data["new_email"]
            .strip()
            .lower()
        )
