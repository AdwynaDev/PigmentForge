import logging
from datetime import UTC
from smtplib import SMTPException

from django.conf import settings
from django.core.mail import BadHeaderError, send_mail
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.timezone import is_naive
from django.views.decorators.debug import sensitive_variables


logger = logging.getLogger(__name__)

SUBJECTS = {
    "fr": {
        "deactivated": "Votre compte PigmentForge a été désactivé",
        "deletion_requested": "Demande de suppression de votre compte PigmentForge",
        "restore_code": "Votre code de réactivation PigmentForge",
        "reactivated": "Votre compte PigmentForge a été réactivé",
        "deletion_cancelled": "Suppression de votre compte PigmentForge annulée",
    },
    "en": {
        "deactivated": "Your PigmentForge account has been deactivated",
        "deletion_requested": "PigmentForge account deletion requested",
        "restore_code": "Your PigmentForge reactivation code",
        "reactivated": "Your PigmentForge account has been reactivated",
        "deletion_cancelled": "PigmentForge account deletion cancelled",
    },
}


@sensitive_variables("email", "code", "context", "body")
def send_lifecycle_email(*, email, language, event, code=None, deadline=None):
    language = "fr" if language == "fr" else "en"
    if event not in SUBJECTS[language]:
        raise ValueError("Invalid account lifecycle event.")

    context = {"event": event}
    if event in ("deactivated", "deletion_requested", "restore_code"):
        if not (
            isinstance(code, str)
            and len(code) == 8
            and code.isascii()
            and code.isdecimal()
        ):
            raise ValueError("Invalid account reactivation code.")

        base = settings.PUBLIC_BASE_URL.rstrip("/")
        context.update(
            code=code,
            confirm_url=base + reverse("accounts:restore_confirm"),
            request_url=base + reverse("accounts:restore_request"),
        )
        if deadline is not None:
            if is_naive(deadline):
                raise ValueError("A time zone is required for the account deadline.")
            pattern = "%d/%m/%Y %H:%M" if language == "fr" else "%Y-%m-%d %H:%M"
            context["deadline"] = deadline.astimezone(UTC).strftime(pattern + " UTC")

    body = render_to_string(
        f"accounts/emails/lifecycle_body_{language}.txt", context,
    ).strip()
    try:
        sent = send_mail(
            subject=SUBJECTS[language][event],
            message=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )
    except (BadHeaderError, SMTPException, OSError):
        logger.warning("Account status email delivery failed.")
        return False

    if sent != 1:
        logger.warning("Account status email was not accepted for delivery.")
        return False

    return True
