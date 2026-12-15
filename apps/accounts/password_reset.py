from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .security_events import (
    EventType,
    Outcome,
    record_security_event,
)

from .password_reset_security import (
    allow_password_reset_request,
)
from .password_reset_tokens import (
    password_reset_token_generator,
)


User = get_user_model()


def is_reset_eligible(user):
    return (
        user.is_active
        and user.email_verified_at is not None
        and user.has_usable_password()
    )


def request_password_reset(*, request, email):
    if not isinstance(email, str):
        return None

    email = email.strip().lower()

    if not allow_password_reset_request(
        request=request,
        email=email,
    ):
        return None

    with transaction.atomic():
        user = (
            User.objects
            .select_for_update()
            .filter(email__iexact=email)
            .first()
        )

        if user is None:
            return None

        if not is_reset_eligible(user):
            return None

        user.password_reset_version += 1

        user.save(
            update_fields=[
                "password_reset_version",
            ]
        )

        uid = urlsafe_base64_encode(
            force_bytes(user.pk)
        )

        token = (
            password_reset_token_generator
            .make_token(user)
        )

        record_security_event(
            user=user,
            event_type=EventType.PASSWORD_RESET_REQUESTED,
            outcome=Outcome.SUCCESS,
            request=request,
        )

        return {
            "email": user.email,
            "uid": uid,
            "token": token,
        }
