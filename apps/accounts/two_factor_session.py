import hmac

from .session_security import hash_session_key
from .two_factor_challenges import get_credential_binding
from .two_factor_models import TwoFactorSettings


TWO_FACTOR_SESSION_KEY = "pigmentforge_two_factor_proof"


def get_enabled_configuration(user):
    if not user.is_authenticated or not user.is_active:
        return None

    return TwoFactorSettings.objects.filter(
        user_id=user.pk,
        enabled=True,
    ).first()


def clear_two_factor_proof(request):
    request.session.pop(
        TWO_FACTOR_SESSION_KEY,
        None,
    )


def mark_two_factor_verified(request):
    clear_two_factor_proof(request)

    user = request.user
    session_key = request.session.session_key

    configuration = get_enabled_configuration(user)

    if configuration is None:
        return False

    if not isinstance(session_key, str) or not session_key:
        return False

    request.session[TWO_FACTOR_SESSION_KEY] = {
        "user_id": str(user.pk),
        "session_hash": hash_session_key(session_key),
        "credential_hash": get_credential_binding(user),
        "enabled_at": configuration.enabled_at.isoformat(),
    }

    return True


def has_verified_two_factor_session(request):
    user = request.user

    if not user.is_authenticated or not user.is_active:
        return False

    configuration = get_enabled_configuration(user)

    if configuration is None:
        return False

    session_key = request.session.session_key

    if not isinstance(session_key, str) or not session_key:
        return False

    proof = request.session.get(
        TWO_FACTOR_SESSION_KEY
    )

    if not isinstance(proof, dict):
        return False

    expected = {
        "user_id": str(user.pk),
        "session_hash": hash_session_key(session_key),
        "credential_hash": get_credential_binding(user),
        "enabled_at": configuration.enabled_at.isoformat(),
    }

    if set(proof) != set(expected):
        return False

    for key, value in expected.items():
        stored = proof.get(key)

        if not isinstance(stored, str):
            return False

        if not hmac.compare_digest(stored, value):
            return False

    return True
