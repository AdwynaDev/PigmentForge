from django.db import transaction
from django.utils import timezone

from .session_models import UserSession
from .session_security import (
    hash_session_key,
    is_session_valid,
)


@transaction.atomic
def rotate_registered_session(
    *,
    user,
    old_session_key,
    new_session_key,
):
    if not user.is_authenticated or not user.is_active:
        return False

    if not isinstance(old_session_key, str):
        return False

    if not isinstance(new_session_key, str):
        return False

    if not old_session_key or not new_session_key:
        return False

    if old_session_key == new_session_key:
        return False

    old_hash = hash_session_key(old_session_key)
    new_hash = hash_session_key(new_session_key)

    session = (
        UserSession.objects
        .select_for_update()
        .filter(
            user=user,
            session_key_hash=old_hash,
        )
        .first()
    )

    if session is None:
        return False

    if not is_session_valid(
        session,
        user,
        timezone.now(),
    ):
        return False

    if UserSession.objects.filter(
        session_key_hash=new_hash
    ).exists():
        return False

    session.session_key_hash = new_hash

    session.save(
        update_fields=["session_key_hash"]
    )

    return True
