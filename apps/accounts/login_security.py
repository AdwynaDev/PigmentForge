import hashlib
import hmac
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .login_security_models import LoginAttemptState


FAILURE_RESET_WINDOW = timedelta(hours=24)

FIRST_LOCK_THRESHOLD = 5
SECOND_LOCK_THRESHOLD = 10
THIRD_LOCK_THRESHOLD = 15

NOTIFICATION_THRESHOLD = 10

FIRST_LOCK_DURATION = timedelta(minutes=1)
SECOND_LOCK_DURATION = timedelta(minutes=15)
THIRD_LOCK_DURATION = timedelta(minutes=30)


def hash_identifier(identifier):
    normalized = identifier.strip().lower()

    message = (
        "pigmentforge:login-attempt:" + normalized
    ).encode("utf-8")

    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()


def get_lock_duration(failed_attempts):
    if failed_attempts >= THIRD_LOCK_THRESHOLD:
        return THIRD_LOCK_DURATION

    if failed_attempts == SECOND_LOCK_THRESHOLD:
        return SECOND_LOCK_DURATION

    if failed_attempts == FIRST_LOCK_THRESHOLD:
        return FIRST_LOCK_DURATION

    return timedelta(0)


def is_login_locked(identifier):
    return LoginAttemptState.objects.filter(
        identifier_hash=hash_identifier(identifier),
        locked_until__gt=timezone.now(),
    ).exists()


def register_failed_attempt(identifier):
    identifier_hash = hash_identifier(identifier)

    with transaction.atomic():
        state, _ = (
            LoginAttemptState.objects
            .select_for_update()
            .get_or_create(
                identifier_hash=identifier_hash,
            )
        )

        now = timezone.now()

        if (
            state.locked_until is not None
            and state.locked_until > now
        ):
            return False

        if (
            state.last_failed_at is not None
            and now - state.last_failed_at
            >= FAILURE_RESET_WINDOW
        ):
            state.failed_attempts = 0

        state.failed_attempts += 1
        state.last_failed_at = now

        duration = get_lock_duration(
            state.failed_attempts
        )

        if duration > timedelta(0):
            state.locked_until = now + duration

        else:
            state.locked_until = None

        state.save(
            update_fields=[
                "failed_attempts",
                "last_failed_at",
                "locked_until",
                "updated_at",
            ]
        )

        return (
            state.failed_attempts
            == NOTIFICATION_THRESHOLD
        )


def reset_login_attempts(identifier):
    with transaction.atomic():
        LoginAttemptState.objects.filter(
            identifier_hash=hash_identifier(identifier),
        ).delete()
