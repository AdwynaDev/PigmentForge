import logging
from smtplib import SMTPException

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse


logger = logging.getLogger(__name__)


def send_email_change_notification(
    *,
    email,
    template_name,
    language="en",
    context=None,
):
    if language not in {"fr", "en"}:
        language = "en"

    context = context or {}

    subject = render_to_string(
        f"accounts/emails/{template_name}_subject_{language}.txt",
        context,
    ).strip()

    body = render_to_string(
        f"accounts/emails/{template_name}_body_{language}.txt",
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
            "Email change notification failed."
        )
        return False

    if sent != 1:
        logger.warning(
            "Email change notification was not delivered."
        )
        return False

    return True


def send_email_change_verification(
    *,
    email,
    token,
    language="en",
):
    path = reverse(
        "accounts:email_change_confirm",
        kwargs={"token": token},
    )

    verification_url = (
        settings.PUBLIC_BASE_URL.rstrip("/")
        + path
    )

    return send_email_change_notification(
        email=email,
        template_name="email_change_verify",
        language=language,
        context={
            "verification_url": verification_url,
        },
    )


def send_email_change_warning(
    *,
    email,
    language="en",
):
    return send_email_change_notification(
        email=email,
        template_name="email_change_warning",
        language=language,
    )


def send_email_change_complete(
    *,
    email,
    language="en",
):
    return send_email_change_notification(
        email=email,
        template_name="email_change_complete",
        language=language,
    )
