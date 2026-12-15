from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from django.utils.translation import gettext_lazy as _

from .security_events import (
    EventType,
    Outcome,
    record_security_event,
)

from .password_reset import is_reset_eligible
from .password_reset_tokens import password_reset_token_generator
from .session_security import revoke_all_sessions


from .email_change_security import revoke_pending_email_changes


User = get_user_model()


def decode_reset_uid(uid):
    if not isinstance(uid, str) or not uid or len(uid) > 64:
        return None

    try:
        decoded = force_str(
            urlsafe_base64_decode(uid)
        )

        if not decoded.isascii() or not decoded.isdecimal():
            return None

        user_id = int(decoded)

    except (ValueError, TypeError, OverflowError):
        return None

    if not 1 <= user_id <= 9223372036854775807:
        return None

    return user_id


def get_reset_user(*, uid, token):
    user_id = decode_reset_uid(uid)

    if user_id is None:
        return None

    if not isinstance(token, str) or not token or len(token) > 128:
        return None

    user = User.objects.filter(
        pk=user_id
    ).first()

    if user is None or not is_reset_eligible(user):
        return None

    if not password_reset_token_generator.check_token(
        user,
        token,
    ):
        return None

    return user


def reset_account_password(
    *,
    uid,
    token,
    new_password,
):
    user = get_reset_user(
        uid=uid,
        token=token,
    )

    if user is None:
        raise ValidationError(
            _("This password reset link is invalid or expired."),
            code="invalid_reset_token",
        )

    if (
        not isinstance(new_password, str)
        or len(new_password) < settings.PASSWORD_MIN_LENGTH
        or len(new_password) > settings.PASSWORD_MAX_LENGTH
    ):
        raise ValidationError(
            _("Invalid new password length."),
            code="invalid_password_length",
        )

    validate_password(
        new_password,
        user=user,
    )

    with transaction.atomic():
        locked_user = (
            User.objects
            .select_for_update()
            .filter(pk=user.pk)
            .first()
        )

        if (
            locked_user is None
            or not is_reset_eligible(locked_user)
            or not password_reset_token_generator.check_token(
                locked_user,
                token,
            )
        ):
            raise ValidationError(
                _("This password reset link is invalid or expired."),
                code="invalid_reset_token",
            )

        revoke_pending_email_changes(user=locked_user)

        locked_user.set_password(new_password)
        locked_user.password_reset_version += 1

        locked_user.save(
            update_fields=[
                "password",
                "password_reset_version",
            ]
        )

        revoke_all_sessions(
            user=locked_user,
        )

        record_security_event(
            user=locked_user,
            event_type=EventType.PASSWORD_RESET_COMPLETED,
            outcome=Outcome.SUCCESS,
        )

    return locked_user
