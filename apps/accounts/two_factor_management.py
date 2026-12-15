from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .security_events import (
    EventType,
    Outcome,
    record_security_event,
)

from .email_change_security import revoke_pending_email_changes
from .reauthentication import (
    clear_reauthentication,
    has_valid_registered_session,
)
from .reauthentication_security import verify_current_password
from .session_policy import is_privileged_user
from .session_security import revoke_other_sessions
from .two_factor_challenges import (
    issue_two_factor_challenge,
    consume_two_factor_challenge,
)
from .two_factor_email import send_two_factor_email
from .two_factor_models import (
    TwoFactorSettings,
    TwoFactorChallenge,
)
from .two_factor_proof_models import TwoFactorActionProof
from .two_factor_recovery import (
    generate_recovery_codes,
    revoke_recovery_codes,
)


User = get_user_model()


def is_two_factor_enabled(user):
    return TwoFactorSettings.objects.filter(
        user_id=user.pk,
        enabled=True,
    ).exists()


def get_two_factor_language(request):
    language = getattr(
        request,
        "LANGUAGE_CODE",
        "en",
    ).split("-")[0].lower()

    return language if language in {"fr", "en"} else "en"


def validate_management_session(request):
    if not has_valid_registered_session(request):
        raise ValidationError(
            _("Your session is no longer valid."),
            code="invalid_session",
        )


def validate_management_purpose(user, purpose):
    enabled = is_two_factor_enabled(user)

    if purpose == TwoFactorChallenge.Purpose.ENABLE:
        if enabled:
            raise ValidationError(
                _("Two-factor authentication is already enabled."),
                code="already_enabled",
            )

    elif purpose == TwoFactorChallenge.Purpose.DISABLE:
        if not enabled:
            raise ValidationError(
                _("Two-factor authentication is not enabled."),
                code="already_disabled",
            )

        if is_privileged_user(user):
            raise ValidationError(
                _("Privileged accounts cannot disable this protection."),
                code="privileged_account",
            )

    else:
        raise ValidationError(
            _("Invalid verification purpose."),
            code="invalid_purpose",
        )


def invalidate_sensitive_authorizations(*, user):
    now = timezone.now()

    revoke_pending_email_changes(user=user)

    TwoFactorActionProof.objects.filter(
        challenge__user=user,
        consumed_at__isnull=True,
        expires_at__gt=now,
        created_at__lte=now,
    ).update(
        consumed_at=now,
    )


def initiate_two_factor_management(
    *,
    request,
    current_password,
    purpose,
):
    clear_reauthentication(request)

    validate_management_session(request)

    validate_management_purpose(
        request.user,
        purpose,
    )

    if not verify_current_password(
        user=request.user,
        password=current_password,
    ):
        raise ValidationError(
            _("Invalid password or temporarily restricted access."),
            code="invalid_current_password",
        )

    with transaction.atomic():
        user = User.objects.select_for_update().get(
            pk=request.user.pk
        )

        validate_management_session(request)
        validate_management_purpose(user, purpose)

        if not user.check_password(current_password):
            raise ValidationError(
                _("Your credentials have changed."),
                code="credentials_changed",
            )

        challenge, code = issue_two_factor_challenge(
            user=user,
            purpose=purpose,
            session_key=request.session.session_key,
        )

        email = user.email
        language = get_two_factor_language(request)

        transaction.on_commit(
            lambda: send_two_factor_email(
                email=email,
                code=code,
                language=language,
            ),
            robust=True,
        )

    return challenge


def complete_two_factor_management(
    *,
    request,
    challenge_id,
    purpose,
    code,
):
    validate_management_session(request)

    error = None
    recovery_codes = []

    with transaction.atomic():
        user = User.objects.select_for_update().get(
            pk=request.user.pk
        )

        validate_management_session(request)
        validate_management_purpose(user, purpose)

        verified = consume_two_factor_challenge(
            user=user,
            challenge_id=challenge_id,
            purpose=purpose,
            session_key=request.session.session_key,
            code=code,
        )

        record_security_event(
            user=user,
            request=request,
            event_type=EventType.TWO_FACTOR_VERIFICATION,
            outcome=(
                Outcome.SUCCESS
                if verified
                else Outcome.FAILURE
            ),
            metadata={
                "method": "email_otp",
                "purpose": purpose,
            },
        )

        if not verified:
            error = ValidationError(
                _("Invalid or expired verification code."),
                code="invalid_verification_code",
            )

        else:
            now = timezone.now()

            configuration, created = (
                TwoFactorSettings.objects
                .select_for_update()
                .get_or_create(user=user)
            )

            enabling = (
                purpose == TwoFactorChallenge.Purpose.ENABLE
            )

            configuration.enabled = enabling
            configuration.enabled_at = now if enabling else None

            configuration.save(
                update_fields=[
                    "enabled",
                    "enabled_at",
                    "updated_at",
                ]
            )

            if enabling:
                recovery_codes = generate_recovery_codes(
                    user=user,
                )

            else:
                revoke_recovery_codes(user=user)

            record_security_event(
                user=user,
                request=request,
                event_type=(
                    EventType.TWO_FACTOR_ENABLED
                    if enabling
                    else EventType.TWO_FACTOR_DISABLED
                ),
                outcome=Outcome.SUCCESS,
            )

            invalidate_sensitive_authorizations(
                user=user,
            )

            TwoFactorChallenge.objects.filter(
                user=user,
                used_at__isnull=True,
                revoked_at__isnull=True,
            ).update(
                revoked_at=now,
            )

            revoke_other_sessions(
                user=user,
                current_session_key=request.session.session_key,
            )

    if error is not None:
        raise error

    clear_reauthentication(request)

    # Local import prevents a circular dependency.
    from .two_factor_reauthentication import clear_step_up
    from .two_factor_session import clear_two_factor_proof

    clear_step_up(request)
    clear_two_factor_proof(request)

    return recovery_codes
