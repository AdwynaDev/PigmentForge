from django.utils import timezone

from .session_models import UserSession
from .session_security import (
    hash_session_key,
    is_session_valid,
)


def get_active_sessions(*, user):
    if not user.is_authenticated or not user.is_active:
        return []

    now = timezone.now()

    sessions = UserSession.objects.filter(
        user=user,
        revoked_at__isnull=True,
        absolute_expires_at__gt=now,
    ).order_by("-last_activity_at")

    return [
        session
        for session in sessions
        if is_session_valid(session, user, now)
    ]


def revoke_session_by_id(
    *,
    user,
    session_id,
    current_session_key,
):
    if not user.is_authenticated or not user.is_active:
        return False

    if type(session_id) is not int:
        return False

    if session_id <= 0 or session_id > 2**63 - 1:
        return False

    if not current_session_key:
        return False

    current_hash = hash_session_key(
        current_session_key
    )

    updated = (
        UserSession.objects
        .filter(
            pk=session_id,
            user=user,
            revoked_at__isnull=True,
        )
        .exclude(
            session_key_hash=current_hash
        )
        .update(
            revoked_at=timezone.now()
        )
    )

    return updated == 1
