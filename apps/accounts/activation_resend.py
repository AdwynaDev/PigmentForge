from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from .activation import issue_verification_token
from .registration_workflow import deliver_activation_email


User = get_user_model()


def resend_activation_email(*, email, language="en"):
    normalized_email = User.objects.normalize_email(
        email
    )

    if language not in ("fr", "en"):
        language = "en"

    with transaction.atomic():
        user = (
            User.objects.select_for_update()
            .filter(
                email__iexact=normalized_email,
                is_active=False,
                email_verified_at__isnull=True,
                is_staff=False,
                is_superuser=False,
                age_confirmed_at__isnull=False,
            )
            .first()
        )

        if user is None:
            return

        try:
            raw_token = issue_verification_token(
                user=user
            )

        except ValidationError:
            return

        recipient = user.email

        transaction.on_commit(
            lambda: deliver_activation_email(
                email=recipient,
                raw_token=raw_token,
                language=language,
            )
        )
