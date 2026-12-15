from django.contrib.auth import get_user_model
from django.contrib.auth.signals import (
    user_logged_in,
    user_logged_out,
)
from django.db import transaction
from django.dispatch import receiver

from .device_detection import detect_new_device
from .inactivity_services import clear_inactivity_cycle
from .security_events import (
    EventType,
    Outcome,
    record_security_event,
)
from .two_factor_session import get_enabled_configuration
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
        # Lock order: account before session, consistent with account changes.
        get_user_model().objects.select_for_update(no_key=True).get(pk=user.pk)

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

        created = session is None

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

        if (
            created
            and not getattr(request, "pigmentforge_defer_login_event", False)
            and get_enabled_configuration(user) is None
        ):
            clear_inactivity_cycle(user)
            detect_new_device(
                user=user,
                request=request,
            )

            session.login_event = record_security_event(
                user=user,
                request=request,
                event_type=EventType.LOGIN,
                outcome=Outcome.SUCCESS,
                metadata={
                    "remember_me": session.remember_me,
                },
            )
            session.save(update_fields=["login_event"])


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

    with transaction.atomic():
        if session_key:
            revoke_user_session(
                user=user,
                session_key=session_key,
            )

        if getattr(
            request,
            "pigmentforge_voluntary_logout",
            False,
        ) is True:
            record_security_event(
                user=user,
                request=request,
                event_type=EventType.LOGOUT,
                outcome=Outcome.SUCCESS,
                metadata={
                    "reason": "user_requested",
                },
            )
