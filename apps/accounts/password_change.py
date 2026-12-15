from django.conf import settings
from django.contrib.auth import HASH_SESSION_KEY
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import gettext_lazy as _

from .security_events import (
    EventType,
    Outcome,
    record_security_event,
)

from .password_change_email import send_password_change_email
from .reauthentication import (
    clear_reauthentication,
    has_valid_registered_session,
)
from .reauthentication_security import verify_current_password
from .session_native import rotate_current_session
from .session_security import (
    revoke_all_sessions,
    revoke_other_sessions,
)


from .email_change_security import revoke_pending_email_changes


from .two_factor_guard import require_two_factor_confirmation


from .two_factor_session import (
    get_enabled_configuration,
    has_verified_two_factor_session,
    mark_two_factor_verified,
)

User = get_user_model()


def change_account_password(
    *,
    request,
    current_password,
    new_password,
):
    clear_reauthentication(request)

    if not has_valid_registered_session(request):
        raise ValidationError(
            _("Your session is no longer valid."),
            code="invalid_session",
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

    if not verify_current_password(
        user=request.user,
        password=current_password,
    ):
        raise ValidationError(
            _(
                "Invalid current password or "
                "temporarily restricted access."
            ),
            code="invalid_current_password",
        )

    if current_password == new_password:
        raise ValidationError(
            _("The new password must be different."),
            code="password_unchanged",
        )

    validate_password(
        new_password,
        user=request.user,
    )

    language = getattr(
        request,
        "LANGUAGE_CODE",
        "en",
    ).split("-")[0].lower()

    if language not in {"fr", "en"}:
        language = "en"


    with transaction.atomic():
        user = User.objects.select_for_update().get(
            pk=request.user.pk
        )

        if not user.is_active or not user.email_verified_at:
            raise ValidationError(
                _("Your account is not eligible for this operation."),
                code="invalid_account",
            )

        if not check_password(
            current_password,
            user.password,
        ):
            raise ValidationError(
                _("Your credentials have changed. Please try again."),
                code="credentials_changed",
            )

        request.user = user

        if not has_valid_registered_session(request):
            raise ValidationError(
                _("Your session is no longer valid."),
                code="invalid_session",
            )

        require_two_factor_confirmation(
            request=request,
            action="change_password",
        )

        preserve_two_factor = (
            has_verified_two_factor_session(request)
        )

        revoke_pending_email_changes(user=user)

        user.set_password(new_password)
        user.save(update_fields=["password"])

        request.session[HASH_SESSION_KEY] = (
            user.get_session_auth_hash()
        )

        if preserve_two_factor:
            if not mark_two_factor_verified(request):
                raise ValidationError(
                    _("Two-factor verification failed."),
                    code="invalid_two_factor_session",
                )

        rotation_succeeded = rotate_current_session(
            request
        )

        if rotation_succeeded:
            revoke_other_sessions(
                user=user,
                current_session_key=request.session.session_key,
            )
        else:
            revoke_all_sessions(user=user)

        record_security_event(
            user=user,
            event_type=EventType.PASSWORD_CHANGED,
            outcome=Outcome.SUCCESS,
            request=request,
        )

        recipient = user.email

        transaction.on_commit(
            lambda: send_password_change_email(
                email=recipient,
                language=language,
            ),
            robust=True,
        )

    return rotation_succeeded
