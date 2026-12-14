from django.contrib.auth import logout
from django.db import DatabaseError, transaction
from django.utils import timezone

from .session_models import UserSession
from .session_rotation import rotate_registered_session
from .session_security import (
    get_effective_expiration,
    hash_session_key,
    is_session_valid,
)


class SessionRotationError(Exception):
    pass


def invalidate_failed_rotation(request, user, old_key):
    with transaction.atomic():
        UserSession.objects.filter(
            user=user,
            session_key_hash=hash_session_key(old_key),
            revoked_at__isnull=True,
        ).update(
            revoked_at=timezone.now()
        )

        request.session.delete(old_key)

        logout(request)


def rotate_current_session(request):
    user = request.user

    if not user.is_authenticated:
        return False

    old_key = request.session.session_key

    if not old_key:
        logout(request)
        return False

    try:
        with transaction.atomic():
            session = (
                UserSession.objects
                .select_for_update()
                .filter(
                    user=user,
                    session_key_hash=hash_session_key(
                        old_key
                    ),
                )
                .first()
            )

            if session is None:
                raise SessionRotationError()

            if not is_session_valid(session, user):
                raise SessionRotationError()

            request.session.cycle_key()

            new_key = request.session.session_key

            if not rotate_registered_session(
                user=user,
                old_session_key=old_key,
                new_session_key=new_key,
            ):
                raise SessionRotationError()

            request.session.set_expiry(
                get_effective_expiration(
                    session,
                    user,
                )
            )

            request.session.save()

    except (SessionRotationError, DatabaseError):
        invalidate_failed_rotation(
            request,
            user,
            old_key,
        )

        return False

    return True
