import hashlib
import hmac
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .two_factor_models import TwoFactorChallenge
from .two_factor_tokens import (
    generate_two_factor_code,
    hash_two_factor_code,
    verify_two_factor_code,
)


User = get_user_model()

CHALLENGE_TIMEOUT = timedelta(minutes=5)
CHALLENGE_COOLDOWN = timedelta(seconds=60)
CHALLENGE_WINDOW = timedelta(hours=1)

MAX_CHALLENGES = 5
MAX_ATTEMPTS = 5


def hash_binding(namespace, value):
    message = (
        f"pigmentforge:2fa:{namespace}:{value}"
    ).encode("utf-8")

    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()


def get_session_binding(session_key):
    if not isinstance(session_key, str) or not session_key:
        raise ValueError("Invalid session key.")

    return hash_binding(
        "session",
        session_key,
    )


def get_credential_binding(user):
    value = (
        f"{user.pk}:{user.password}:"
        f"{user.email}:{user.email_verified_at}:"
        f"{int(user.is_active)}"
    )

    return hash_binding(
        "credentials",
        value,
    )


@transaction.atomic
def issue_two_factor_challenge(
    *,
    user,
    purpose,
    session_key,
):
    if purpose not in TwoFactorChallenge.Purpose.values:
        raise ValueError("Invalid challenge purpose.")

    user = User.objects.select_for_update().get(
        pk=user.pk
    )

    if not user.is_active or user.email_verified_at is None:
        raise ValidationError(
            _("Your account is not eligible."),
            code="invalid_account",
        )

    session_binding = get_session_binding(
        session_key
    )

    now = timezone.now()

    recent = TwoFactorChallenge.objects.filter(
        user=user,
        created_at__gte=now - CHALLENGE_WINDOW,
    )

    if recent.count() >= MAX_CHALLENGES:
        raise ValidationError(
            _("Too many verification requests."),
            code="challenge_limit",
        )

    if recent.filter(
        created_at__gt=now - CHALLENGE_COOLDOWN
    ).exists():
        raise ValidationError(
            _("Please wait before requesting another code."),
            code="challenge_cooldown",
        )

    TwoFactorChallenge.objects.filter(
        user=user,
        purpose=purpose,
        used_at__isnull=True,
        revoked_at__isnull=True,
    ).update(
        revoked_at=now,
    )

    code = generate_two_factor_code()

    challenge = TwoFactorChallenge(
        user=user,
        purpose=purpose,
        session_binding_hash=session_binding,
        credential_binding_hash=get_credential_binding(
            user
        ),
        created_at=now,
        expires_at=now + CHALLENGE_TIMEOUT,
    )

    challenge.code_hash = hash_two_factor_code(
        user_id=user.pk,
        challenge_id=challenge.pk,
        code=code,
    )

    challenge.save(force_insert=True)

    return challenge, code


@transaction.atomic
def consume_two_factor_challenge(
    *,
    user,
    challenge_id,
    purpose,
    session_key,
    code,
):
    if purpose not in TwoFactorChallenge.Purpose.values:
        return False

    if not isinstance(session_key, str) or not session_key:
        return False

    user = User.objects.select_for_update().get(
        pk=user.pk
    )

    if not user.is_active or user.email_verified_at is None:
        return False

    try:
        challenge = (
            TwoFactorChallenge.objects
            .select_for_update()
            .filter(
                pk=challenge_id,
                user=user,
                purpose=purpose,
                used_at__isnull=True,
                revoked_at__isnull=True,
            )
            .first()
        )

    except (ValidationError, ValueError, TypeError):
        return False

    now = timezone.now()

    if (
        challenge is None
        or challenge.expires_at <= now
        or challenge.failed_attempts >= MAX_ATTEMPTS
    ):
        return False

    if not hmac.compare_digest(
        challenge.session_binding_hash,
        get_session_binding(session_key),
    ):
        return False

    if not hmac.compare_digest(
        challenge.credential_binding_hash,
        get_credential_binding(user),
    ):
        return False

    valid = verify_two_factor_code(
        user_id=user.pk,
        challenge_id=challenge.pk,
        code=code,
        expected_hash=challenge.code_hash,
    )

    if not valid:
        challenge.failed_attempts += 1

        if challenge.failed_attempts >= MAX_ATTEMPTS:
            challenge.revoked_at = now

        challenge.save(
            update_fields=[
                "failed_attempts",
                "revoked_at",
            ]
        )

        return False

    challenge.used_at = now

    challenge.save(
        update_fields=["used_at"]
    )

    return True
