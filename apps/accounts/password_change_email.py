import logging
from smtplib import SMTPException

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string


logger = logging.getLogger(__name__)


def send_password_change_email(*, email, language="en"):
    if language not in {"fr", "en"}:
        language = "en"

    subject = render_to_string(
        f"accounts/emails/password_changed_subject_{language}.txt"
    ).strip()

    message = render_to_string(
        f"accounts/emails/password_changed_body_{language}.txt"
    )

    try:
        sent = send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )

    except (SMTPException, OSError):
        logger.warning(
            "Password change notification delivery failed."
        )
        return False

    if sent != 1:
        logger.warning(
            "Password change notification was not delivered."
        )
        return False

    return True
