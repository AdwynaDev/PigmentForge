from django.shortcuts import redirect
from django.utils import timezone

from .two_factor_challenges import (
    get_credential_binding,
    get_session_binding,
)
from .two_factor_models import TwoFactorChallenge
from .two_factor_proof_models import TwoFactorActionProof
from .two_factor_reauthentication import (
    ALLOWED_ACTIONS,
    STEP_UP_PROOF_KEY,
)
from .two_factor_session import (
    get_enabled_configuration,
    has_verified_two_factor_session,
)


def has_available_step_up_proof(*, request, action):
    if action not in ALLOWED_ACTIONS:
        return False

    user = request.user

    if not has_verified_two_factor_session(request):
        return False

    configuration = get_enabled_configuration(user)

    if configuration is None:
        return False

    data = request.session.get(STEP_UP_PROOF_KEY)

    if not isinstance(data, dict):
        return False

    if data.get("user_id") != str(user.pk):
        return False

    if data.get("action") != action:
        return False

    if data.get("enabled_at") != (
        configuration.enabled_at.isoformat()
    ):
        return False

    proof_id = data.get("proof_id")

    if not isinstance(proof_id, str):
        return False

    if not proof_id.isascii() or not proof_id.isdigit():
        return False

    if len(proof_id) > 19:
        return False

    proof_id = int(proof_id)

    if not 0 < proof_id <= 9223372036854775807:
        return False

    return TwoFactorActionProof.objects.filter(
        pk=proof_id,
        action=action,
        consumed_at__isnull=True,
        expires_at__gt=timezone.now(),
        challenge__user=user,
        challenge__purpose=TwoFactorChallenge.Purpose.REAUTH,
        challenge__used_at__isnull=False,
        challenge__revoked_at__isnull=True,
        challenge__session_binding_hash=get_session_binding(
            request.session.session_key
        ),
        challenge__credential_binding_hash=get_credential_binding(
            user
        ),
    ).exists()


def redirect_for_step_up(*, request, action):
    if action not in ALLOWED_ACTIONS:
        raise ValueError("Invalid sensitive action.")

    if get_enabled_configuration(request.user) is None:
        return None

    if has_available_step_up_proof(
        request=request,
        action=action,
    ):
        return None

    return redirect(
        "accounts:step_up_request",
        action=action,
    )
