import hashlib
import hmac
import re
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from .two_factor_models import (
    TwoFactorRecoveryCode,
    TwoFactorSettings,
)


User = get_user_model()

RECOVERY_CODE_COUNT = 10

RECOVERY_CODE_PATTERN = re.compile(
    r"\A[A-F0-9]{4}(?:-[A-F0-9]{4}){3}\Z"
)


def generate_recovery_code():
    raw = secrets.token_hex(8).upper()

    return "-".join(
        raw[index:index + 4]
        for index in range(0, 16, 4)
    )


def normalize_recovery_code(code):
    if not isinstance(code, str) or len(code) > 64:
        return None

    normalized = code.strip().upper()

    if RECOVERY_CODE_PATTERN.fullmatch(normalized) is None:
        return None

    return normalized


def hash_recovery_code(*, user_id, code):
    normalized = normalize_recovery_code(code)

    if normalized is None:
        raise ValueError("Invalid recovery code.")

    message = (
        f"pigmentforge:recovery:{user_id}:{normalized}"
    ).encode("utf-8")

    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()


@transaction.atomic
def revoke_recovery_codes(*, user):
    User.objects.select_for_update().get(pk=user.pk)

    return TwoFactorRecoveryCode.objects.filter(
        user_id=user.pk,
        used_at__isnull=True,
        revoked_at__isnull=True,
    ).update(
        revoked_at=timezone.now(),
    )


@transaction.atomic
def generate_recovery_codes(*, user):
    locked_user = User.objects.select_for_update().get(
        pk=user.pk
    )

    if not locked_user.is_active:
        raise ValueError("Inactive account.")

    if not TwoFactorSettings.objects.filter(
        user=locked_user,
        enabled=True,
    ).exists():
        raise ValueError("Two-factor authentication is disabled.")

    revoke_recovery_codes(user=locked_user)

    codes = set()

    while len(codes) < RECOVERY_CODE_COUNT:
        codes.add(generate_recovery_code())

    codes = sorted(codes)

    TwoFactorRecoveryCode.objects.bulk_create([
        TwoFactorRecoveryCode(
            user=locked_user,
            code_hash=hash_recovery_code(
                user_id=locked_user.pk,
                code=code,
            ),
        )
        for code in codes
    ])

    return codes


@transaction.atomic
def consume_recovery_code(*, user, code):
    normalized = normalize_recovery_code(code)

    if normalized is None:
        return False

    locked_user = User.objects.select_for_update().get(
        pk=user.pk
    )

    if not locked_user.is_active:
        return False

    if not TwoFactorSettings.objects.filter(
        user=locked_user,
        enabled=True,
    ).exists():
        return False

    code_hash = hash_recovery_code(
        user_id=locked_user.pk,
        code=normalized,
    )

    recovery_code = (
        TwoFactorRecoveryCode.objects
        .select_for_update()
        .filter(
            user=locked_user,
            code_hash=code_hash,
            used_at__isnull=True,
            revoked_at__isnull=True,
        )
        .first()
    )

    if recovery_code is None:
        return False

    recovery_code.used_at = timezone.now()

    recovery_code.save(
        update_fields=["used_at"]
    )

    return True
