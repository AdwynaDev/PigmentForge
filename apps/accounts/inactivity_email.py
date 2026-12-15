import logging
from datetime import UTC, datetime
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
        12: "Votre compte PigmentForge après 12 mois d’inactivité",
        24: "Confirmez que vous souhaitez conserver votre compte PigmentForge",
        36: "Dernier rappel avant examen de votre compte PigmentForge",
    },
    "en": {
        12: "Your PigmentForge account after 12 months of inactivity",
        24: "Confirm you want to keep your PigmentForge account",
        36: "Final reminder before your PigmentForge account is flagged for review",
    },
}


@sensitive_variables("email", "body")
def send_inactivity_email(*, email, language, months, deadline=None):
    language = "fr" if language == "fr" else "en"
    if not isinstance(months, int) or months not in SUBJECTS[language]:
        return False

    base = settings.PUBLIC_BASE_URL.rstrip("/")
    context = {
        "months": months,
        "login_url": base + reverse("accounts:login"),
        "account_url": base + reverse("accounts:account_overview"),
    }
    if months == 36:
        if not isinstance(deadline, datetime) or is_naive(deadline):
            return False
        pattern = "%d/%m/%Y %H:%M" if language == "fr" else "%Y-%m-%d %H:%M"
        context["deadline"] = deadline.astimezone(UTC).strftime(pattern + " UTC")

    body = render_to_string(
        f"accounts/emails/inactivity_body_{language}.txt", context,
    ).strip()
    try:
        sent = send_mail(
            subject=SUBJECTS[language][months],
            message=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )
    except (BadHeaderError, SMTPException, OSError):
        logger.warning("Account inactivity email delivery failed.")
        return False

    if sent != 1:
        logger.warning("Account inactivity email was not accepted for delivery.")
        return False

    return True
