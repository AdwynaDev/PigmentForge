import hashlib
import re
import secrets
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .security_events import (
    EventType,
    Outcome,
    record_security_event,
)

from .activation_models import EmailVerificationToken


User = get_user_model()

TOKEN_LIFETIME = timedelta(hours=24)
RESEND_COOLDOWN = timedelta(seconds=60)
RESEND_WINDOW = timedelta(hours=1)
MAX_TOKENS_PER_WINDOW = 5

TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")


def hash_token(raw_token):
    return hashlib.sha256(
        raw_token.encode("ascii")
    ).hexdigest()


def invalid_token_error():
    return ValidationError(
        _("This activation link is invalid or has expired."),
        code="invalid_activation_token",
    )


def validate_token_format(raw_token):
    if (
        not isinstance(raw_token, str)
        or TOKEN_PATTERN.fullmatch(raw_token) is None
    ):
        raise invalid_token_error()


def issue_verification_token(*, user):
    with transaction.atomic():
        locked_user = User.objects.select_for_update().get(
            pk=user.pk
        )

        if (
            locked_user.is_active
            or locked_user.email_verified_at is not None
            or locked_user.is_staff
            or locked_user.is_superuser
        ):
            raise ValidationError(
                _("This account cannot request activation."),
                code="activation_not_allowed",
            )

        now = timezone.now()

        tokens = EmailVerificationToken.objects.filter(
            user=locked_user
        )

        if tokens.filter(
            created_at__gt=now - RESEND_COOLDOWN
        ).exists():
            raise ValidationError(
                _("Please wait before requesting another link."),
                code="activation_cooldown",
            )

        recent_count = tokens.filter(
            created_at__gt=now - RESEND_WINDOW
        ).count()

        if recent_count >= MAX_TOKENS_PER_WINDOW:
            raise ValidationError(
                _("Too many activation requests."),
                code="activation_rate_limit",
            )

        tokens.filter(
            used_at__isnull=True,
            revoked_at__isnull=True,
        ).update(
            revoked_at=now
        )

        raw_token = secrets.token_urlsafe(32)

        EmailVerificationToken.objects.create(
            user=locked_user,
            email=locked_user.email,
            token_hash=hash_token(raw_token),
            created_at=now,
            expires_at=now + TOKEN_LIFETIME,
        )

        return raw_token


def activate_user(*, raw_token):
    validate_token_format(raw_token)

    token_hash = hash_token(raw_token)

    with transaction.atomic():
        user_id = (
            EmailVerificationToken.objects.filter(
                token_hash=token_hash
            )
            .values_list("user_id", flat=True)
            .first()
        )

        if user_id is None:
            raise invalid_token_error()

        try:
            user = User.objects.select_for_update().get(
                pk=user_id
            )

            token = (
                EmailVerificationToken.objects
                .select_for_update()
                .get(
                    token_hash=token_hash,
                    user=user,
                )
            )

        except (
            User.DoesNotExist,
            EmailVerificationToken.DoesNotExist,
        ):
            raise invalid_token_error() from None

        now = timezone.now()

        if (
            token.used_at is not None
            or token.revoked_at is not None
            or now >= token.expires_at
            or token.email != user.email
            or user.is_active
            or user.email_verified_at is not None
            or user.is_staff
            or user.is_superuser
            or user.age_confirmed_at is None
        ):
            raise invalid_token_error()

        token.used_at = now

        token.save(
            update_fields=["used_at"]
        )

        user.is_active = True
        user.email_verified_at = now

        user.save(
            update_fields=[
                "is_active",
                "email_verified_at",
            ]
        )

        record_security_event(
            user=user,
            event_type=EventType.EMAIL_VERIFIED,
            outcome=Outcome.SUCCESS,
        )

        return user
