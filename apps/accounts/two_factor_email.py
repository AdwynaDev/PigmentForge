import logging
from smtplib import SMTPException

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string

from .two_factor_tokens import is_valid_two_factor_code


logger = logging.getLogger(__name__)


def send_two_factor_email(
    *,
    email,
    code,
    language="en",
):
    if not is_valid_two_factor_code(code):
        raise ValueError("Invalid verification code.")

    if language not in {"fr", "en"}:
        language = "en"

    context = {
        "code": code,
        "expiration_minutes": 5,
    }

    subject = render_to_string(
        f"accounts/emails/two_factor_subject_{language}.txt",
        context,
    ).strip()

    body = render_to_string(
        f"accounts/emails/two_factor_body_{language}.txt",
        context,
    )

    try:
        sent = send_mail(
            subject=subject,
            message=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )

    except (SMTPException, OSError):
        logger.warning(
            "Two-factor notification failed."
        )
        return False

    if sent != 1:
        logger.warning(
            "Two-factor notification was not delivered."
        )
        return False

    return True
