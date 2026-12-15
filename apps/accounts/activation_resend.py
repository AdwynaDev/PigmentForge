from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from .security_events import (
    EventType,
    Outcome,
    record_security_event,
)

from .activation import issue_verification_token
from .registration_workflow import deliver_activation_email
from .session_policy import is_privileged_user


User = get_user_model()


def resend_activation_email(*, email, language="en"):
    normalized_email = User.objects.normalize_email(
        email
    )

    if language not in ("fr", "en"):
        language = "en"

    with transaction.atomic():
        user = (
            User.objects.select_for_update()
            .filter(
                email__iexact=normalized_email,
                is_active=False,
                email_verified_at__isnull=True,
                is_staff=False,
                is_superuser=False,
                age_confirmed_at__isnull=False,
            )
            .first()
        )

        if user is None or is_privileged_user(user):
            return

        try:
            raw_token = issue_verification_token(
                user=user
            )

        except ValidationError:
            return

        record_security_event(
            user=user,
            event_type=EventType.ACTIVATION_RESENT,
            outcome=Outcome.SUCCESS,
        )

        recipient = user.email

        transaction.on_commit(
            lambda: deliver_activation_email(
                email=recipient,
                raw_token=raw_token,
                language=language,
            )
        )
