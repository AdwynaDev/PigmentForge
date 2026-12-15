from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from .two_factor_reauthentication import (
    ALLOWED_ACTIONS,
    consume_step_up_proof,
)
from .two_factor_session import (
    get_enabled_configuration,
    has_verified_two_factor_session,
)


def require_two_factor_confirmation(*, request, action):
    if action not in ALLOWED_ACTIONS:
        raise ValueError("Invalid sensitive action.")

    user = request.user

    if not user.is_authenticated or not user.is_active:
        raise ValidationError(
            _("Authentication is required."),
            code="authentication_required",
        )

    if get_enabled_configuration(user) is None:
        return

    if not has_verified_two_factor_session(request):
        raise ValidationError(
            _("Your two-factor session is invalid."),
            code="invalid_two_factor_session",
        )

    if not consume_step_up_proof(
        request=request,
        action=action,
    ):
        raise ValidationError(
            _("Additional identity verification is required."),
            code="step_up_required",
        )
