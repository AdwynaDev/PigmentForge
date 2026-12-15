import logging
from smtplib import SMTPException

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse


logger = logging.getLogger(__name__)


def send_new_device_email(
    *,
    email,
    masked_ip,
    user_agent,
    language="en",
):
    if language not in {"fr", "en"}:
        language = "en"

    context = {
        "masked_ip": masked_ip,
        "user_agent": user_agent,
        "security_url": (
            settings.PUBLIC_BASE_URL.rstrip("/")
            + reverse("accounts:security_history")
        ),
    }

    subject = render_to_string(
        f"accounts/emails/new_device_subject_{language}.txt",
        context,
    ).strip()

    body = render_to_string(
        f"accounts/emails/new_device_body_{language}.txt",
        context,
    )

    try:
        sent_count = send_mail(
            subject=subject,
            message=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )

    except (SMTPException, OSError):
        logger.warning(
            "New device security email delivery failed."
        )

        return False

    if sent_count != 1:
        logger.warning(
            "New device security email was not accepted."
        )

        return False

    return True
