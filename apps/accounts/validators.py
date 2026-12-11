from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from .password_security import (
    PasswordSecurityUnavailable,
    is_password_compromised,
)


class MaximumLengthValidator:
    def validate(self, password, user=None):
        max_length = settings.PASSWORD_MAX_LENGTH

        if len(password) > max_length:
            raise ValidationError(
                _("Your password must not exceed %(max_length)d characters."),
                code="password_too_long",
                params={"max_length": max_length},
            )

    def get_help_text(self):
        return _(
            "Your password must not exceed %(max_length)d characters."
        ) % {
            "max_length": settings.PASSWORD_MAX_LENGTH,
        }


class CompromisedPasswordValidator:
    def validate(self, password, user=None):
        if not (
            settings.PASSWORD_MIN_LENGTH
            <= len(password)
            <= settings.PASSWORD_MAX_LENGTH
        ):
            return

        try:
            compromised = is_password_compromised(password)

        except PasswordSecurityUnavailable:
            raise ValidationError(
                _(
                    "Password security verification is temporarily "
                    "unavailable. Please try again later."
                ),
                code="password_security_unavailable",
            ) from None

        if compromised:
            raise ValidationError(
                _(
                    "This password has appeared in a data breach. "
                    "Please choose another password."
                ),
                code="password_compromised",
            )

    def get_help_text(self):
        return _(
            "Your password must not have appeared in a known data breach."
        )
