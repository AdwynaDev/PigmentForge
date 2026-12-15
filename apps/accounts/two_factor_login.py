import hmac
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .preference_services import recipient_language
from .security_events import (
    EventType,
    Outcome,
    record_security_event,
)

from .two_factor_challenges import (
    get_credential_binding,
    get_session_binding,
    issue_two_factor_challenge,
    consume_two_factor_challenge,
)
from .two_factor_email import send_two_factor_email
from .two_factor_management import (
    is_two_factor_enabled,
    get_two_factor_language,
)
from .two_factor_models import TwoFactorChallenge
from .two_factor_recovery import (
    consume_recovery_code,
    normalize_recovery_code,
)


User = get_user_model()

PENDING_LOGIN_KEY = "pigmentforge_pending_login"

PENDING_LOGIN_TIMEOUT = timedelta(minutes=5)


class RecoveryChallengeExpired(Exception):
    pass


def is_allowed_backend(backend):
    return (
        isinstance(backend, str)
        and backend in settings.AUTHENTICATION_BACKENDS
    )


def clear_pending_login(request):
    request.session.pop(
        PENDING_LOGIN_KEY,
        None,
    )


def initiate_two_factor_login(
    *,
    request,
    user,
    remember_me=False,
):
    if request.user.is_authenticated:
        raise ValidationError(
            _("An authenticated session already exists."),
            code="already_authenticated",
        )

    clear_pending_login(request)

    backend = getattr(user, "backend", None)

    if not is_allowed_backend(backend):
        raise ValidationError(
            _("Unable to initiate verification."),
            code="invalid_backend",
        )

    request.session.cycle_key()

    if not request.session.session_key:
        request.session.create()

    with transaction.atomic():
        locked_user = User.objects.select_for_update().get(
            pk=user.pk
        )

        if (
            not locked_user.is_active
            or locked_user.email_verified_at is None
            or not is_two_factor_enabled(locked_user)
            or not hmac.compare_digest(
                get_credential_binding(user),
                get_credential_binding(locked_user),
            )
        ):
            raise ValidationError(
                _("Unable to initiate verification."),
                code="invalid_account",
            )

        challenge, code = issue_two_factor_challenge(
            user=locked_user,
            purpose=TwoFactorChallenge.Purpose.LOGIN,
            session_key=request.session.session_key,
        )

        request.session[PENDING_LOGIN_KEY] = {
            "user_id": str(locked_user.pk),
            "challenge_id": str(challenge.pk),
            "remember_me": remember_me is True,
            "backend": backend,
        }

        email = locked_user.email
        language = get_two_factor_language(request)

        transaction.on_commit(
            lambda: send_two_factor_email(
                email=email,
                code=code,
                language=recipient_language(locked_user, language),
            ),
            robust=True,
        )


def get_pending_login(request):
    data = request.session.get(PENDING_LOGIN_KEY)

    if not isinstance(data, dict):
        return None

    required_keys = {
        "user_id",
        "challenge_id",
        "remember_me",
        "backend",
    }

    if set(data) != required_keys:
        return None

    if not is_allowed_backend(data["backend"]):
        return None

    if not isinstance(data["remember_me"], bool):
        return None

    if request.user.is_authenticated:
        return None

    if not request.session.session_key:
        return None

    try:
        challenge = (
            TwoFactorChallenge.objects
            .select_related("user")
            .filter(
                pk=data["challenge_id"],
                user_id=data["user_id"],
                purpose=TwoFactorChallenge.Purpose.LOGIN,
                used_at__isnull=True,
                revoked_at__isnull=True,
                expires_at__gt=timezone.now(),
                failed_attempts__lt=5,
            )
            .first()
        )

    except (
        ValidationError,
        ValueError,
        TypeError,
        OverflowError,
    ):
        return None

    if challenge is None:
        return None

    user = challenge.user

    if (
        not user.is_active
        or user.email_verified_at is None
        or not is_two_factor_enabled(user)
    ):
        return None

    if not hmac.compare_digest(
        challenge.session_binding_hash,
        get_session_binding(
            request.session.session_key
        ),
    ):
        return None

    if not hmac.compare_digest(
        challenge.credential_binding_hash,
        get_credential_binding(user),
    ):
        return None

    return {
        "user": user,
        "challenge": challenge,
        "remember_me": data["remember_me"],
        "backend": data["backend"],
    }


@transaction.atomic
def verify_pending_login(*, request, code):
    pending = get_pending_login(request)

    if pending is None:
        return None

    user = User.objects.select_for_update().get(
        pk=pending["user"].pk
    )

    pending = get_pending_login(request)

    if pending is None:
        return None

    challenge = (
        TwoFactorChallenge.objects
        .select_for_update()
        .get(pk=pending["challenge"].pk)
    )

    if normalize_recovery_code(code) is not None:
        if challenge.expires_at <= timezone.now():
            return None

        try:
            with transaction.atomic():
                verified = consume_recovery_code(
                    user=user,
                    code=code,
                )

                now = timezone.now()

                if challenge.expires_at <= now:
                    raise RecoveryChallengeExpired()

                if verified:
                    challenge.used_at = now

                    challenge.save(
                        update_fields=["used_at"]
                    )

                else:
                    challenge.failed_attempts += 1

                    if challenge.failed_attempts >= 5:
                        challenge.revoked_at = now

                    challenge.save(
                        update_fields=[
                            "failed_attempts",
                            "revoked_at",
                        ]
                    )

        except RecoveryChallengeExpired:
            return None

    else:
        verified = consume_two_factor_challenge(
            user=user,
            challenge_id=challenge.pk,
            purpose=TwoFactorChallenge.Purpose.LOGIN,
            session_key=request.session.session_key,
            code=code,
        )

    recovery_method = normalize_recovery_code(code) is not None

    record_security_event(
        user=user,
        request=request,
        event_type=(
            EventType.RECOVERY_CODE_USED
            if recovery_method
            else EventType.TWO_FACTOR_VERIFICATION
        ),
        outcome=(
            Outcome.SUCCESS
            if verified
            else Outcome.FAILURE
        ),
        metadata={
            "method": (
                "recovery_code"
                if recovery_method
                else "email_otp"
            ),
            "purpose": "login",
        },
    )

    if not verified:
        return None

    clear_pending_login(request)

    return {
        "user": user,
        "remember_me": pending["remember_me"],
        "backend": pending["backend"],
    }
