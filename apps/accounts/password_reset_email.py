import logging
from smtplib import SMTPException

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse


logger = logging.getLogger(__name__)


def send_reset_notification(
    *,
    email,
    template_name,
    language,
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
            "Password recovery notification failed."
        )
        return False

    if sent != 1:
        logger.warning(
            "Password recovery notification was not delivered."
        )
        return False

    return True


def send_password_reset_email(
    *,
    email,
    uid,
    token,
    language="en",
):
    path = reverse(
        "accounts:password_reset_confirm",
        kwargs={
            "uidb64": uid,
            "token": token,
        },
    )

    reset_url = (
        settings.PUBLIC_BASE_URL.rstrip("/")
        + path
    )

    return send_reset_notification(
        email=email,
        template_name="password_reset",
        language=language,
        context={
            "reset_url": reset_url,
        },
    )


def send_password_reset_complete_email(
    *,
    email,
    language="en",
):
    return send_reset_notification(
        email=email,
        template_name="password_reset_complete",
        language=language,
    )
