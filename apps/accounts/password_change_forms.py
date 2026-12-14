from django import forms
from django.conf import settings
from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _


class SecurePasswordChangeForm(forms.Form):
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

    new_password = forms.CharField(
        label=_("New password"),
        strip=False,
        min_length=settings.PASSWORD_MIN_LENGTH,
        max_length=settings.PASSWORD_MAX_LENGTH,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "new-password",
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

        current_password = cleaned_data.get(
            "current_password"
        )

        new_password = cleaned_data.get(
            "new_password"
        )

        confirmation = cleaned_data.get(
            "new_password_confirmation"
        )

        if new_password and confirmation:
            if new_password != confirmation:
                self.add_error(
                    "new_password_confirmation",
                    ValidationError(
                        _("The passwords do not match."),
                        code="password_mismatch",
                    ),
                )

        if current_password and new_password:
            if current_password == new_password:
                self.add_error(
                    "new_password",
                    ValidationError(
                        _(
                            "The new password must be different "
                            "from the current password."
                        ),
                        code="password_unchanged",
                    ),
                )

        return cleaned_data
