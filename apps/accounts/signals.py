from django.contrib.auth.signals import (
    user_logged_in,
    user_logged_out,
)
from django.db import transaction
from django.dispatch import receiver

from .session_models import UserSession
from .session_security import (
    create_user_session,
    get_effective_expiration,
    hash_session_key,
    is_session_valid,
    revoke_user_session,
)


@receiver(
    user_logged_in,
    dispatch_uid="accounts.register_user_session",
)
def register_user_session(
    sender,
    request,
    user,
    **kwargs,
):
    if request is None:
        return

    if request.session.session_key is None:
        request.session.save()

    remember_me = getattr(
        request,
        "pigmentforge_remember_me",
        False,
    )

    with transaction.atomic():
        session = (
            UserSession.objects
            .select_for_update()
            .filter(
                session_key_hash=hash_session_key(
                    request.session.session_key
                )
            )
            .first()
        )

        if session is not None:
            if not is_session_valid(session, user):
                raise ValueError(
                    "Existing session is invalid."
                )

        else:
            session = create_user_session(
                user=user,
                session_key=request.session.session_key,
                request=request,
                remember_me=remember_me,
            )

        request.session.set_expiry(
            get_effective_expiration(
                session,
                user,
            )
        )


@receiver(
    user_logged_out,
    dispatch_uid="accounts.revoke_user_session",
)
def unregister_user_session(
    sender,
    request,
    user,
    **kwargs,
):
    if request is None or user is None:
        return

    session_key = request.session.session_key

    if session_key:
        revoke_user_session(
            user=user,
            session_key=session_key,
        )
