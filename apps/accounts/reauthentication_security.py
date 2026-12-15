from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection, transaction

from .security_events import EventType, Outcome, record_security_event

from .login_security import (
    hash_identifier,
    is_login_locked,
    register_failed_attempt,
    reset_login_attempts,
)


User = get_user_model()


def get_reauthentication_identifier(user):
    if not user.is_authenticated or user.pk is None:
        raise ValueError("Invalid authentication user.")

    return f"reauthentication:{user.pk}"


def lock_reauthentication_identifier(identifier):
    identifier_hash = hash_identifier(identifier)

    lock_key = int.from_bytes(
        bytes.fromhex(identifier_hash[:16]),
        byteorder="big",
        signed=True,
    )

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(%s)",
            [lock_key],
        )


@transaction.atomic
def verify_current_password(*, user, password):
    if not user.is_authenticated or not user.is_active:
        return False

    if not isinstance(password, str):
        return False

    if not password or len(password) > settings.PASSWORD_MAX_LENGTH:
        return False

    identifier = get_reauthentication_identifier(user)

    lock_reauthentication_identifier(identifier)

    if is_login_locked(identifier):
        record_security_event(
            user=user, event_type=EventType.SENSITIVE_ACTION_VERIFICATION,
            outcome=Outcome.BLOCKED,
            metadata={"method": "password", "reason": "account_locked"},
        )
        return False

    current_user = User.objects.filter(
        pk=user.pk,
        is_active=True,
        email_verified_at__isnull=False,
    ).first()

    if current_user is None:
        return False

    if not current_user.check_password(password):
        register_failed_attempt(identifier)
        record_security_event(
            user=current_user, event_type=EventType.SENSITIVE_ACTION_VERIFICATION,
            outcome=Outcome.FAILURE,
            metadata={"method": "password", "reason": "invalid_credentials"},
        )
        return False

    reset_login_attempts(identifier)

    return True
