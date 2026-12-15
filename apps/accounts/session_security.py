import hashlib
import hmac

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .login_ip_security import get_request_ip, hash_ip
from .session_models import UserSession
from .session_policy import get_session_policy


def hash_session_key(session_key):
    if not isinstance(session_key, str) or not session_key:
        raise ValueError("Invalid session key.")

    message = (
        "pigmentforge:session:" + session_key
    ).encode("utf-8")

    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()


def create_user_session(
    *,
    user,
    session_key,
    request=None,
    remember_me=False,
):
    if not user.is_authenticated or not user.is_active:
        raise ValueError("Invalid session user.")

    policy = get_session_policy(
        user,
        remember_me=remember_me,
    )

    now = timezone.now()

    source_ip = get_request_ip(request)

    user_agent = ""

    if request is not None:
        user_agent = str(
            request.META.get("HTTP_USER_AGENT", "")
        ).replace("\x00", "")[:512]

    return UserSession.objects.create(
        user=user,
        session_key_hash=hash_session_key(session_key),
        created_at=now,
        last_activity_at=now,
        absolute_expires_at=(
            now + policy.absolute_timeout
        ),
        remember_me=policy.remember_me,
        ip_hash=hash_ip(source_ip) if source_ip else "",
        user_agent=user_agent,
    )


def get_effective_expiration(session, user):
    policy = get_session_policy(
        user,
        remember_me=session.remember_me,
    )

    return min(
        session.absolute_expires_at,
        session.created_at + policy.absolute_timeout,
        session.last_activity_at + policy.idle_timeout,
    )


def is_session_valid(session, user, now=None):
    if now is None:
        now = timezone.now()

    if not user.is_authenticated or not user.is_active:
        return False

    if session.user_id != user.pk:
        return False

    if session.revoked_at is not None:
        return False

    if session.created_at > now:
        return False

    if session.last_activity_at > now:
        return False

    return now < get_effective_expiration(
        session,
        user,
    )


def validate_and_touch_session(*, user, session_key):
    if not session_key:
        return False

    with transaction.atomic():
        session = (
            UserSession.objects
            .select_for_update()
            .filter(
                user=user,
                session_key_hash=hash_session_key(
                    session_key
                ),
            )
            .first()
        )

        if session is None:
            return False

        now = timezone.now()

        if not is_session_valid(session, user, now):
            return False

        session.last_activity_at = now

        session.save(
            update_fields=["last_activity_at"]
        )

        return True


def revoke_user_session(*, user, session_key):
    if not session_key:
        return False

    updated = UserSession.objects.filter(
        user=user,
        session_key_hash=hash_session_key(session_key),
        revoked_at__isnull=True,
    ).update(
        revoked_at=timezone.now()
    )

    return updated == 1


def revoke_other_sessions(*, user, current_session_key):
    current_hash = hash_session_key(
        current_session_key
    )

    return (
        UserSession.objects
        .filter(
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


def revoke_all_sessions(*, user):
    return UserSession.objects.filter(
        user=user,
        revoked_at__isnull=True,
    ).update(
        revoked_at=timezone.now()
    )
