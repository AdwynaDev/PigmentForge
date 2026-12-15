from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .security_events import (
    EventType,
    Outcome,
    record_security_event,
)

from .email_change_models import EmailChangeRequest
from .email_change_tokens import (
    hash_email_change_token,
    is_valid_email_change_token,
)
from .reauthentication import (
    clear_reauthentication,
    has_valid_registered_session,
)
from .session_security import revoke_other_sessions


from .two_factor_session import (
    get_enabled_configuration,
    has_verified_two_factor_session,
    clear_two_factor_proof,
)
from .session_security import revoke_all_sessions

User = get_user_model()


def invalid_email_change():
    return ValidationError(
        _("This email change link is invalid or expired."),
        code="invalid_email_change_token",
    )


def get_pending_email_change(*, user, token):
    if not user.is_authenticated or not user.is_active:
        return None

    if not is_valid_email_change_token(token):
        return None

    return EmailChangeRequest.objects.filter(
        user_id=user.pk,
        token_hash=hash_email_change_token(token),
        old_email=user.email,
        used_at__isnull=True,
        revoked_at__isnull=True,
        expires_at__gt=timezone.now(),
    ).first()


def confirm_email_change(*, request, token):
    if not has_valid_registered_session(request):
        raise invalid_email_change()

    if not is_valid_email_change_token(token):
        raise invalid_email_change()

    token_hash = hash_email_change_token(token)

    try:
        with transaction.atomic():
            user = User.objects.select_for_update().get(
                pk=request.user.pk
            )

            if (
                not user.is_active
                or user.email_verified_at is None
            ):
                raise invalid_email_change()

            if not has_valid_registered_session(request):
                raise invalid_email_change()

            pending = (
                EmailChangeRequest.objects
                .select_for_update()
                .filter(
                    user=user,
                    token_hash=token_hash,
                    used_at__isnull=True,
                    revoked_at__isnull=True,
                )
                .first()
            )

            now = timezone.now()

            if (
                pending is None
                or pending.expires_at <= now
                or pending.old_email != user.email
            ):
                raise invalid_email_change()

            if User.objects.filter(
                email__iexact=pending.new_email
            ).exclude(pk=user.pk).exists():
                raise ValidationError(
                    _("This email address is unavailable."),
                    code="email_unavailable",
                )

            request.user = user

            two_factor_enabled = (
                get_enabled_configuration(user) is not None
            )

            if two_factor_enabled:
                if not has_verified_two_factor_session(request):
                    raise invalid_email_change()

            old_email = user.email

            user.email = pending.new_email
            user.email_verified_at = now
            user.password_reset_version += 1

            user.save(
                update_fields=[
                    "email",
                    "email_verified_at",
                    "password_reset_version",
                ]
            )

            pending.used_at = now

            pending.save(
                update_fields=["used_at"]
            )

            if two_factor_enabled:
                revoke_all_sessions(user=user)
                clear_two_factor_proof(request)

            else:
                revoke_other_sessions(
                    user=user,
                    current_session_key=request.session.session_key,
                )

            record_security_event(
                user=user,
                event_type=EventType.EMAIL_CHANGED,
                outcome=Outcome.SUCCESS,
                request=request,
            )

    except IntegrityError:
        raise ValidationError(
            _("This email address is unavailable."),
            code="email_unavailable",
        ) from None

    request.user = user

    clear_reauthentication(request)

    return {
        "old_email": old_email,
        "new_email": user.email,
        "reauthentication_required": two_factor_enabled,
    }
