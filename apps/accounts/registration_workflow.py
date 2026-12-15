import logging
from smtplib import SMTPException

from django.conf import settings
from django.db import transaction

from .security_events import (
    EventType,
    Outcome,
    record_security_event,
)

from .activation import issue_verification_token
from .activation_email import send_activation_email
from .registration import register_user


logger = logging.getLogger(__name__)


def deliver_activation_email(
    *,
    email,
    raw_token,
    language,
):
    try:
        sent_count = send_activation_email(
            email=email,
            raw_token=raw_token,
            base_url=settings.PUBLIC_BASE_URL,
            language=language,
        )

    except (SMTPException, OSError):
        logger.warning(
            "Activation email delivery failed."
        )

        return False

    if sent_count != 1:
        logger.warning(
            "Activation email was not accepted for delivery."
        )

        return False

    return True


def register_and_send_activation(**registration_data):
    with transaction.atomic():
        user = register_user(
            **registration_data
        )

        raw_token = issue_verification_token(
            user=user
        )

        record_security_event(
            user=user,
            event_type=EventType.ACCOUNT_REGISTERED,
            outcome=Outcome.SUCCESS,
        )

        email = user.email
        language = registration_data["language"]

        transaction.on_commit(
            lambda: deliver_activation_email(
                email=email,
                raw_token=raw_token,
                language=language,
            )
        )

    return user
