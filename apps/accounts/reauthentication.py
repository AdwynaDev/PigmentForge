from datetime import timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .session_models import UserSession
from .session_native import rotate_current_session
from .session_security import (
    hash_session_key,
    is_session_valid,
)


REAUTHENTICATION_TIMEOUT = timedelta(minutes=5)

REAUTHENTICATION_SESSION_KEY = (
    "pigmentforge_reauthentication"
)


def clear_reauthentication(request):
    request.session.pop(
        REAUTHENTICATION_SESSION_KEY,
        None,
    )


def has_valid_registered_session(request):
    user = request.user

    if not user.is_authenticated or not user.is_active:
        return False

    session_key = request.session.session_key

    if not isinstance(session_key, str) or not session_key:
        return False

    session = UserSession.objects.filter(
        user=user,
        session_key_hash=hash_session_key(session_key),
        revoked_at__isnull=True,
    ).first()

    if session is None:
        return False

    return is_session_valid(session, user)


def has_recent_reauthentication(request):
    user = request.user

    if not user.is_authenticated or not user.is_active:
        return False

    session_key = request.session.session_key

    if not isinstance(session_key, str) or not session_key:
        return False

    proof = request.session.get(
        REAUTHENTICATION_SESSION_KEY
    )

    if not isinstance(proof, dict):
        return False

    if set(proof) != {
        "user_id",
        "session_hash",
        "confirmed_at",
    }:
        return False

    if proof.get("user_id") != str(user.pk):
        return False

    if proof.get("session_hash") != hash_session_key(
        session_key
    ):
        return False

    timestamp = proof.get("confirmed_at")

    if not isinstance(timestamp, str):
        return False

    if not timestamp or len(timestamp) > 64:
        return False

    try:
        confirmed_at = parse_datetime(timestamp)

        if confirmed_at is None:
            return False

        if timezone.is_naive(confirmed_at):
            return False

        elapsed = timezone.now() - confirmed_at

    except (ValueError, TypeError, OverflowError):
        return False

    if not (
        timedelta(0)
        <= elapsed
        < REAUTHENTICATION_TIMEOUT
    ):
        return False

    return has_valid_registered_session(request)


def confirm_identity(request, password):
    clear_reauthentication(request)

    if not has_valid_registered_session(request):
        return False

    user = request.user

    if not isinstance(password, str):
        return False

    if not password or len(password) > 128:
        return False

    if not user.check_password(password):
        return False

    if not rotate_current_session(request):
        return False

    request.session[
        REAUTHENTICATION_SESSION_KEY
    ] = {
        "user_id": str(user.pk),
        "session_hash": hash_session_key(
            request.session.session_key
        ),
        "confirmed_at": timezone.now().isoformat(),
    }

    return True
