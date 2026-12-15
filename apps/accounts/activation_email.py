from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import translation

from .activation import validate_token_format


def send_activation_email(
    *,
    email,
    raw_token,
    base_url,
    language="en",
):
    validate_token_format(raw_token)

    if language not in ("fr", "en"):
        language = "en"

    activation_path = reverse(
        "accounts:activate",
        kwargs={"token": raw_token},
    )

    activation_url = (
        base_url.rstrip("/") + activation_path
    )

    context = {
        "activation_url": activation_url,
        "validity_hours": 24,
    }

    with translation.override(language):
        subject = render_to_string(
            f"accounts/emails/activation_subject_{language}.txt",
            context,
        ).strip()

        message = render_to_string(
            f"accounts/emails/activation_body_{language}.txt",
            context,
        )

        return send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )
