import logging
from smtplib import SMTPException

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string


logger = logging.getLogger(__name__)


def send_login_security_email(*, email, language="en"):
    if language not in ("fr", "en"):
        language = "en"

    context = {
        "failed_attempts": 10,
        "lock_minutes": 15,
    }

    subject = render_to_string(
        f"accounts/emails/login_security_subject_{language}.txt",
        context,
    ).strip()

    message = render_to_string(
        f"accounts/emails/login_security_body_{language}.txt",
        context,
    )

    try:
        sent_count = send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )

    except (SMTPException, OSError):
        logger.warning(
            "Login security email delivery failed."
        )
        return False

    if sent_count != 1:
        logger.warning(
            "Login security email was not accepted for delivery."
        )
        return False

    return True
