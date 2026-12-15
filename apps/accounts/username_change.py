from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .security_events import (
    EventType,
    Outcome,
    record_security_event,
)

from .reauthentication import (
    clear_reauthentication,
    has_valid_registered_session,
)
from .reauthentication_security import verify_current_password
from .username_security import validate_username_security


from .two_factor_guard import require_two_factor_confirmation


User = get_user_model()

USERNAME_CHANGE_INTERVAL = timedelta(days=30)


def get_next_username_change_date(user):
    if user.username_changed_at is None:
        return None

    return (
        user.username_changed_at
        + USERNAME_CHANGE_INTERVAL
    )


def can_change_username(user):
    next_change = get_next_username_change_date(user)

    return (
        next_change is None
        or timezone.now() >= next_change
    )


def change_account_username(
    *,
    request,
    new_username,
    current_password,
):
    clear_reauthentication(request)

    if not has_valid_registered_session(request):
        raise ValidationError(
            _("Your session is no longer valid."),
            code="invalid_session",
        )

    if not isinstance(new_username, str):
        raise ValidationError(
            _("Invalid username."),
            code="invalid_username",
        )

    new_username = new_username.strip()

    username_field = User._meta.get_field("username")

    username_field.clean(
        new_username,
        request.user,
    )

    validate_username_security(new_username)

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



    try:
        with transaction.atomic():
            user = User.objects.select_for_update().get(
                pk=request.user.pk
            )

            if (
                not user.is_active
                or user.email_verified_at is None
            ):
                raise ValidationError(
                    _("Your account is not eligible."),
                    code="invalid_account",
                )

            if not check_password(
                current_password,
                user.password,
            ):
                raise ValidationError(
                    _("Your credentials have changed."),
                    code="credentials_changed",
                )

            if not has_valid_registered_session(request):
                raise ValidationError(
                    _("Your session is no longer valid."),
                    code="invalid_session",
                )

            if not can_change_username(user):
                raise ValidationError(
                    _(
                        "You can only change your username "
                        "once every 30 days."
                    ),
                    code="username_change_cooldown",
                )

            if user.username.lower() == new_username.lower():
                raise ValidationError(
                    _("Choose a different username."),
                    code="username_unchanged",
                )

            if User.objects.filter(
                username__iexact=new_username
            ).exclude(pk=user.pk).exists():
                raise ValidationError(
                    _("This username is unavailable."),
                    code="username_unavailable",
                )

            request.user = user

            require_two_factor_confirmation(
                request=request,
                action="change_username",
            )

            user.username = new_username
            user.username_changed_at = timezone.now()

            user.save(
                update_fields=[
                    "username",
                    "username_changed_at",
                ]
            )

            record_security_event(
                user=user,
                event_type=EventType.USERNAME_CHANGED,
                outcome=Outcome.SUCCESS,
                request=request,
            )

    except IntegrityError:
        raise ValidationError(
            _("This username is unavailable."),
            code="username_unavailable",
        ) from None

    request.user = user

    return user
