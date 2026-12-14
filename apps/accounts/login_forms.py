from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.utils.translation import gettext_lazy as _


class LoginForm(AuthenticationForm):
    username = forms.CharField(
        label=_("Username"),
        max_length=30,
        widget=forms.TextInput(
            attrs={
                "autocomplete": "username",
                "autofocus": True,
            }
        ),
    )

    password = forms.CharField(
        label=_("Password"),
        max_length=128,
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "current-password",
            }
        ),
    )

    remember_me = forms.BooleanField(
        label=_("Remember me"),
        required=False,
        initial=False,
    )

    error_messages = {
        "invalid_login": _(
            "Invalid username or password."
        ),
        "inactive": _(
            "Invalid username or password."
        ),
    }
