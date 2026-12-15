import hashlib
import hmac
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .login_ip_security import get_request_ip
from .password_reset_models import PasswordResetRequestState


RESET_WINDOW = timedelta(hours=1)
EMAIL_COOLDOWN = timedelta(seconds=60)

EMAIL_REQUEST_LIMIT = 5
IP_REQUEST_LIMIT = 20


def hash_reset_identifier(scope, identifier):
    normalized = identifier.strip().lower()

    message = (
        f"pigmentforge:password-reset:{scope}:{normalized}"
    ).encode("utf-8")

    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()


@transaction.atomic
def register_reset_request(
    *,
    scope,
    identifier,
    limit,
    cooldown=None,
):
    identifier_hash = hash_reset_identifier(
        scope,
        identifier,
    )

    state, _ = (
        PasswordResetRequestState.objects
        .select_for_update()
        .get_or_create(
            scope=scope,
            identifier_hash=identifier_hash,
        )
    )

    now = timezone.now()

    if now - state.window_started_at >= RESET_WINDOW:
        state.request_count = 0
        state.window_started_at = now
        state.last_request_at = None

    if state.request_count >= limit:
        return False

    if (
        cooldown is not None
        and state.last_request_at is not None
        and now - state.last_request_at < cooldown
    ):
        return False

    state.request_count += 1
    state.last_request_at = now

    state.save(
        update_fields=[
            "request_count",
            "window_started_at",
            "last_request_at",
            "updated_at",
        ]
    )

    return True


def allow_password_reset_request(*, request, email):
    if not isinstance(email, str):
        return False

    email = email.strip().lower()

    if not email or len(email) > 254:
        return False

    ip_address = get_request_ip(request)

    if not ip_address:
        return False

    ip_allowed = register_reset_request(
        scope=PasswordResetRequestState.Scope.IP,
        identifier=ip_address,
        limit=IP_REQUEST_LIMIT,
    )

    if not ip_allowed:
        return False

    return register_reset_request(
        scope=PasswordResetRequestState.Scope.EMAIL,
        identifier=email,
        limit=EMAIL_REQUEST_LIMIT,
        cooldown=EMAIL_COOLDOWN,
    )
