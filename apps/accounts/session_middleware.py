from django.contrib.auth import logout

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
                logout(request)

            elif (
                get_enabled_configuration(request.user)
                is not None
                and not has_verified_two_factor_session(
                    request
                )
            ):
                logout(request)

            else:
                session = UserSession.objects.filter(
                    user=request.user,
                    session_key_hash=hash_session_key(
                        session_key
                    ),
                    revoked_at__isnull=True,
                ).first()

                if session is None:
                    logout(request)

                else:
                    request.session.set_expiry(
                        get_effective_expiration(
                            session,
                            request.user,
                        )
                    )

        return self.get_response(request)
