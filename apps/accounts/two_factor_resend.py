from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import gettext_lazy as _

from .preference_services import recipient_language
from .two_factor_challenges import issue_two_factor_challenge
from .two_factor_email import send_two_factor_email
from .two_factor_login import (
    PENDING_LOGIN_KEY,
    get_pending_login,
)
from .two_factor_management import get_two_factor_language
from .two_factor_models import TwoFactorChallenge


@transaction.atomic
def resend_login_code(*, request):
    pending = get_pending_login(request)

    if pending is None:
        raise ValidationError(
            _("Your verification request is invalid or expired."),
            code="invalid_pending_login",
        )

    user = pending["user"]

    user = type(user).objects.select_for_update().get(
        pk=user.pk
    )

    pending = get_pending_login(request)

    if pending is None:
        raise ValidationError(
            _("Your verification request is invalid or expired."),
            code="invalid_pending_login",
        )

    challenge, code = issue_two_factor_challenge(
        user=user,
        purpose=TwoFactorChallenge.Purpose.LOGIN,
        session_key=request.session.session_key,
    )

    request.session[PENDING_LOGIN_KEY] = {
        "user_id": str(user.pk),
        "challenge_id": str(challenge.pk),
        "remember_me": pending["remember_me"],
        "backend": pending["backend"],
    }

    email = user.email
    language = get_two_factor_language(request)

    transaction.on_commit(
        lambda: send_two_factor_email(
            email=email,
            code=code,
            language=recipient_language(user, language),
        ),
        robust=True,
    )

    return challenge
