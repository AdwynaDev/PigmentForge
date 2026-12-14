from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils.translation import gettext_lazy as _


User = get_user_model()


class UsernameChangeForm(forms.Form):
    new_username = forms.CharField(
        label=_("New username"),
        min_length=3,
        max_length=30,
        strip=True,
        validators=User._meta.get_field(
            "username"
        ).validators,
        widget=forms.TextInput(
            attrs={
                "autocomplete": "off",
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
