import hashlib
import hmac
from datetime import timedelta
from ipaddress import ip_address

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .login_ip_models import LoginIPState


IP_ATTEMPT_LIMIT = 50
IP_WINDOW = timedelta(minutes=5)
IP_LOCK_DURATION = timedelta(minutes=5)


def normalize_ip(value):
    if not isinstance(value, str):
        return None

    try:
        address = ip_address(value.strip())

    except ValueError:
        return None

    if getattr(address, "scope_id", None) is not None:
        return None

    mapped_address = getattr(
        address,
        "ipv4_mapped",
        None,
    )

    if mapped_address is not None:
        address = mapped_address

    return str(address)


def hash_ip(value):
    normalized = normalize_ip(value)

    if normalized is None:
        raise ValueError("Invalid IP address.")

    message = (
        "pigmentforge:login-ip:" + normalized
    ).encode("utf-8")

    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()


def get_request_ip(request):
    if request is None:
        return None

    return normalize_ip(
        request.META.get("REMOTE_ADDR")
    )


def register_ip_attempt(value):
    identifier_hash = hash_ip(value)

    with transaction.atomic():
        state, _ = (
            LoginIPState.objects
            .select_for_update()
            .get_or_create(
                ip_hash=identifier_hash,
                defaults={
                    "window_started_at": timezone.now(),
                },
            )
        )

        now = timezone.now()

        if state.locked_until is not None:
            if state.locked_until > now:
                return False

            state.attempt_count = 0
            state.window_started_at = now
            state.locked_until = None

        if now - state.window_started_at >= IP_WINDOW:
            state.attempt_count = 0
            state.window_started_at = now

        if state.attempt_count >= IP_ATTEMPT_LIMIT:
            state.locked_until = now + IP_LOCK_DURATION

            state.save(
                update_fields=[
                    "locked_until",
                    "updated_at",
                ]
            )

            return False

        state.attempt_count += 1

        state.save(
            update_fields=[
                "attempt_count",
                "window_started_at",
                "locked_until",
                "updated_at",
            ]
        )

        return True
