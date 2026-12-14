from django import forms
from django.conf import settings
from django.utils.translation import gettext_lazy as _


class TwoFactorManagementForm(forms.Form):
    current_password = forms.CharField(
        label=_("Current password"),
        strip=False,
        max_length=settings.PASSWORD_MAX_LENGTH,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "current-password",
                "autofocus": True,
            }
        ),
    )


class TwoFactorVerificationForm(forms.Form):
    code = forms.RegexField(
        label=_("Verification code"),
        regex=r"\A[0-9]{6}\Z",
        min_length=6,
        max_length=6,
        widget=forms.TextInput(
            attrs={
                "autocomplete": "one-time-code",
                "inputmode": "numeric",
                "autofocus": True,
            }
        ),
    )


class TwoFactorLoginForm(forms.Form):
    code = forms.CharField(
        label=_("Verification or recovery code"),
        min_length=6,
        max_length=19,
        strip=True,
        widget=forms.TextInput(
            attrs={
                "autocomplete": "one-time-code",
                "autofocus": True,
            }
        ),
    )
