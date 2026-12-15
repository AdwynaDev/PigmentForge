from django.contrib.auth import logout
from django.db import transaction
from django.utils import timezone

from .security_events import (
    EventType,
    Outcome,
    record_security_event,
)
from .session_models import UserSession
from .session_security import (
    get_effective_expiration,
    hash_session_key,
    validate_and_touch_session,
)
from .two_factor_session import (
    get_enabled_configuration,
    has_verified_two_factor_session,
)


def terminate_security_session(
    *,
    request,
    reason,
    event_type=EventType.SESSION_REVOKED,
):
    with transaction.atomic():
        record_security_event(
            user=request.user,
            request=request,
            event_type=event_type,
            outcome=Outcome.SUCCESS,
            metadata={
                "reason": reason,
            },
        )

        logout(request)


class SessionSecurityMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            session_key = request.session.session_key

            valid = validate_and_touch_session(
                user=request.user,
                session_key=session_key,
            )

            if not valid:
                session = None

                if session_key:
                    session = UserSession.objects.filter(
                        user=request.user,
                        session_key_hash=hash_session_key(
                            session_key
                        ),
                    ).first()

                reason = "invalid_session"
                event_type = EventType.SESSION_REVOKED

                if session is not None:
                    if session.revoked_at is not None:
                        reason = "revoked"

                    elif (
                        get_effective_expiration(
                            session,
                            request.user,
                        ) <= timezone.now()
                    ):
                        reason = "expired"
                        event_type = EventType.SESSION_EXPIRED

                terminate_security_session(
                    request=request,
                    reason=reason,
                    event_type=event_type,
                )

            elif (
                get_enabled_configuration(request.user)
                is not None
                and not has_verified_two_factor_session(
                    request
                )
            ):
                terminate_security_session(
                    request=request,
                    reason="verification_required",
                )

            else:
                session = UserSession.objects.filter(
                    user=request.user,
                    session_key_hash=hash_session_key(
                        session_key
                    ),
                    revoked_at__isnull=True,
                ).first()

                if session is None:
                    terminate_security_session(
                        request=request,
                        reason="invalid_session",
                    )

                else:
                    request.session.set_expiry(
                        get_effective_expiration(
                            session,
                            request.user,
                        )
                    )

        return self.get_response(request)
