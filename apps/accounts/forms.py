from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import (
    password_validators_help_texts,
    validate_password,
)
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from .username_security import validate_username_security


User = get_user_model()


class RegistrationForm(forms.Form):
    username = forms.CharField(
        label=_("Username"),
        min_length=3,
        max_length=30,
        help_text=_(
            "Use letters, numbers, underscores and hyphens."
        ),
        widget=forms.TextInput(
            attrs={
                "autocomplete": "username",
            }
        ),
    )

    email = forms.EmailField(
        label=_("Email address"),
        max_length=254,
        widget=forms.EmailInput(
            attrs={
                "autocomplete": "email",
            }
        ),
    )

    password = forms.CharField(
        label=_("Password"),
        strip=False,
        min_length=15,
        max_length=128,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "new-password",
            }
        ),
    )

    password_confirmation = forms.CharField(
        label=_("Confirm password"),
        strip=False,
        max_length=128,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "new-password",
            }
        ),
    )

    age_confirmed = forms.BooleanField(
        label=_("I confirm that I am at least 18 years old."),
        required=True,
    )

    terms_accepted = forms.BooleanField(
        label=_("I accept the Terms of Service."),
        required=True,
    )

    privacy_acknowledged = forms.BooleanField(
        label=_("I acknowledge the Privacy Policy."),
        required=True,
    )

    terms_document_id = forms.IntegerField(
        min_value=1,
        widget=forms.HiddenInput(),
    )

    privacy_document_id = forms.IntegerField(
        min_value=1,
        widget=forms.HiddenInput(),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["password"].help_text = " ".join(
            str(message)
            for message in password_validators_help_texts()
        )

    def clean_username(self):
        username = self.cleaned_data["username"]

        User._meta.get_field("username").run_validators(
            username
        )

        validate_username_security(username)

        if User.objects.filter(
            username__iexact=username,
        ).exists():
            raise ValidationError(
                _("This username is unavailable."),
                code="username_unavailable",
            )

        return username

    def clean_email(self):
        email = User.objects.normalize_email(
            self.cleaned_data["email"]
        )

        return email

    def clean(self):
        cleaned_data = super().clean()

        username = cleaned_data.get("username")
        email = cleaned_data.get("email")
        password = cleaned_data.get("password")
        confirmation = cleaned_data.get(
            "password_confirmation"
        )

        if (
            password is not None
            and confirmation is not None
            and password != confirmation
        ):
            self.add_error(
                "password_confirmation",
                ValidationError(
                    _("The passwords do not match."),
                    code="password_mismatch",
                ),
            )

        if (
            username is not None
            and email is not None
            and password is not None
            and confirmation == password
        ):
            candidate = User(
                username=username,
                email=email,
            )

            try:
                validate_password(
                    password,
                    user=candidate,
                )

            except ValidationError as error:
                self.add_error(
                    "password",
                    error,
                )

        return cleaned_data
