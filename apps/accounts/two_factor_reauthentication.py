from datetime import timedelta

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

from .reauthentication import has_valid_registered_session
from .two_factor_challenges import (
    get_credential_binding,
    get_session_binding,
    issue_two_factor_challenge,
    consume_two_factor_challenge,
)
from .two_factor_email import send_two_factor_email
from .two_factor_management import get_two_factor_language
from .two_factor_models import TwoFactorChallenge
from .two_factor_proof_models import TwoFactorActionProof
from .two_factor_session import (
    get_enabled_configuration,
    has_verified_two_factor_session,
)


User = get_user_model()

STEP_UP_PENDING_KEY = "pigmentforge_step_up_pending"
STEP_UP_PROOF_KEY = "pigmentforge_step_up_proof"

STEP_UP_TIMEOUT = timedelta(minutes=5)

ALLOWED_ACTIONS = frozenset({
    "change_password",
    "change_email",
    "change_username",
    "export_data",
    "deactivate_account",
    "delete_account",
    "regenerate_recovery_codes",
})


def parse_step_up_proof_id(value):
    if not isinstance(value, str):
        return None

    if not value.isascii() or not value.isdigit():
        return None

    if len(value) > 19:
        return None

    proof_id = int(value)

    if not 0 < proof_id <= 9223372036854775807:
        return None

    return proof_id



def clear_step_up(request):
    request.session.pop(STEP_UP_PENDING_KEY, None)
    request.session.pop(STEP_UP_PROOF_KEY, None)


def validate_step_up_session(request):
    if not has_valid_registered_session(request):
        raise ValidationError(
            _("Your session is no longer valid."),
            code="invalid_session",
        )

    if not has_verified_two_factor_session(request):
        raise ValidationError(
            _("Two-factor verification is required."),
            code="two_factor_required",
        )


@transaction.atomic
def initiate_step_up(*, request, action):
    if action not in ALLOWED_ACTIONS:
        raise ValueError("Invalid sensitive action.")

    validate_step_up_session(request)

    user = User.objects.select_for_update().get(
        pk=request.user.pk
    )

    request.user = user

    validate_step_up_session(request)

    clear_step_up(request)

    now = timezone.now()

    TwoFactorActionProof.objects.filter(
        challenge__user=user,
        challenge__session_binding_hash=get_session_binding(
            request.session.session_key
        ),
        consumed_at__isnull=True,
        expires_at__gt=now,
    ).update(
        consumed_at=now,
    )

    challenge, code = issue_two_factor_challenge(
        user=user,
        purpose=TwoFactorChallenge.Purpose.REAUTH,
        session_key=request.session.session_key,
    )

    request.session[STEP_UP_PENDING_KEY] = {
        "user_id": str(user.pk),
        "challenge_id": str(challenge.pk),
        "action": action,
    }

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


@transaction.atomic
def complete_step_up(*, request, code):
    validate_step_up_session(request)

    pending = request.session.get(
        STEP_UP_PENDING_KEY
    )

    if not isinstance(pending, dict):
        return False

    if pending.get("user_id") != str(request.user.pk):
        return False

    action = pending.get("action")

    if action not in ALLOWED_ACTIONS:
        return False

    user = User.objects.select_for_update().get(
        pk=request.user.pk
    )

    request.user = user

    validate_step_up_session(request)

    challenge_id = pending.get("challenge_id")

    verified = consume_two_factor_challenge(
        user=user,
        challenge_id=challenge_id,
        purpose=TwoFactorChallenge.Purpose.REAUTH,
        session_key=request.session.session_key,
        code=code,
    )

    if not verified:
        record_security_event(
            user=user,
            request=request,
            event_type=EventType.SENSITIVE_ACTION_VERIFICATION,
            outcome=Outcome.FAILURE,
            metadata={
                "method": "email_otp",
                "action": action,
            },
        )

        return False

    configuration = get_enabled_configuration(user)

    if configuration is None:
        clear_step_up(request)
        return False

    now = timezone.now()

    proof = TwoFactorActionProof.objects.create(
        challenge_id=challenge_id,
        action=action,
        created_at=now,
        expires_at=now + STEP_UP_TIMEOUT,
    )

    request.session.pop(
        STEP_UP_PENDING_KEY,
        None,
    )

    request.session[STEP_UP_PROOF_KEY] = {
        "proof_id": str(proof.pk),
        "user_id": str(user.pk),
        "action": action,
        "enabled_at": configuration.enabled_at.isoformat(),
    }

    record_security_event(
        user=user,
        request=request,
        event_type=EventType.SENSITIVE_ACTION_VERIFICATION,
        outcome=Outcome.SUCCESS,
        metadata={
            "method": "email_otp",
            "action": action,
        },
    )

    return True


@transaction.atomic
def consume_step_up_proof(*, request, action):
    if action not in ALLOWED_ACTIONS:
        return False

    if not has_valid_registered_session(request):
        return False

    if not has_verified_two_factor_session(request):
        return False

    data = request.session.pop(
        STEP_UP_PROOF_KEY,
        None,
    )

    if not isinstance(data, dict):
        return False

    user = User.objects.select_for_update().get(
        pk=request.user.pk
    )

    request.user = user

    if not has_valid_registered_session(request):
        return False

    if not has_verified_two_factor_session(request):
        return False

    configuration = get_enabled_configuration(user)

    if configuration is None:
        return False

    if data.get("user_id") != str(user.pk):
        return False

    if data.get("action") != action:
        return False

    if data.get("enabled_at") != (
        configuration.enabled_at.isoformat()
    ):
        return False

    proof_id = parse_step_up_proof_id(
        data.get("proof_id")
    )

    if proof_id is None:
        return False

    try:
        proof = (
            TwoFactorActionProof.objects
            .select_for_update()
            .select_related("challenge")
            .filter(
                pk=proof_id,
                action=action,
                challenge__user=user,
                challenge__purpose=(
                    TwoFactorChallenge.Purpose.REAUTH
                ),
                challenge__used_at__isnull=False,
                challenge__revoked_at__isnull=True,
                consumed_at__isnull=True,
            )
            .first()
        )

    except (
        ValidationError,
        ValueError,
        TypeError,
        OverflowError,
    ):
        return False

    now = timezone.now()

    if proof is None or proof.expires_at <= now:
        return False

    if proof.challenge.session_binding_hash != (
        get_session_binding(request.session.session_key)
    ):
        return False

    if proof.challenge.credential_binding_hash != (
        get_credential_binding(user)
    ):
        return False

    proof.consumed_at = now

    proof.save(
        update_fields=["consumed_at"]
    )

    return True
