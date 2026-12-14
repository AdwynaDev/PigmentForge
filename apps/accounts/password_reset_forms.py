from django import forms
from django.conf import settings
from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _


class PasswordResetRequestForm(forms.Form):
    email = forms.EmailField(
        label=_("Email address"),
        max_length=254,
        widget=forms.EmailInput(
            attrs={
                "autocomplete": "email",
                "autofocus": True,
            }
        ),
    )

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


class PasswordResetConfirmForm(forms.Form):
    new_password = forms.CharField(
        label=_("New password"),
        strip=False,
        min_length=settings.PASSWORD_MIN_LENGTH,
        max_length=settings.PASSWORD_MAX_LENGTH,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "new-password",
                "autofocus": True,
            }
        ),
    )

    new_password_confirmation = forms.CharField(
        label=_("Confirm new password"),
        strip=False,
        max_length=settings.PASSWORD_MAX_LENGTH,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "new-password",
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["new_password"].help_text = " ".join(
            str(text)
            for text in
            password_validation.password_validators_help_texts()
        )

    def clean(self):
        cleaned_data = super().clean()

        password = cleaned_data.get("new_password")
        confirmation = cleaned_data.get(
            "new_password_confirmation"
        )

        if password and confirmation:
            if password != confirmation:
                self.add_error(
                    "new_password_confirmation",
                    ValidationError(
                        _("The passwords do not match."),
                        code="password_mismatch",
                    ),
                )

        return cleaned_data
