from ipaddress import ip_address, ip_network

from django.db import transaction

from .login_ip_security import (
    get_request_ip,
    normalize_ip,
)
from .notifications import create_security_notification
from .security_event_models import SecurityEvent


EventType = SecurityEvent.EventType
Outcome = SecurityEvent.Outcome


ALLOWED_REASONS = frozenset({
    "invalid_credentials",
    "invalid_code",
    "invalid_session",
    "invalid_token",
    "account_inactive",
    "email_unverified",
    "rate_limited",
    "account_locked",
    "ip_locked",
    "expired",
    "revoked",
    "permission_denied",
    "verification_required",
    "user_requested",
    "security_policy",
})


ALLOWED_METHODS = frozenset({
    "password",
    "email_otp",
    "recovery_code",
})


ALLOWED_ACTIONS = frozenset({
    "change_password",
    "change_email",
    "change_username",
    "export_data",
    "deactivate_account",
    "delete_account",
    "regenerate_recovery_codes",
})


ALLOWED_PURPOSES = frozenset({
    "login",
    "enable",
    "disable",
    "reauth",
})


METADATA_RULES = {
    "reason": ALLOWED_REASONS,
    "method": ALLOWED_METHODS,
    "action": ALLOWED_ACTIONS,
    "purpose": ALLOWED_PURPOSES,
}


def mask_ip(value):
    normalized = normalize_ip(value)

    if normalized is None:
        return ""

    address = ip_address(normalized)

    prefix = 24 if address.version == 4 else 48

    network = ip_network(
        f"{address}/{prefix}",
        strict=False,
    )

    return str(network)


def sanitize_user_agent(value):
    if not isinstance(value, str):
        return ""

    return "".join(
        character
        for character in value[:512]
        if character.isprintable()
    )


def sanitize_metadata(metadata):
    if metadata is None:
        return {}

    if not isinstance(metadata, dict):
        raise ValueError("Invalid security metadata.")

    sanitized = {}

    for key, value in metadata.items():
        if key in METADATA_RULES:
            if (
                not isinstance(value, str)
                or value not in METADATA_RULES[key]
            ):
                raise ValueError(
                    "Invalid security metadata value."
                )

            sanitized[key] = value

        elif key == "count":
            if (
                type(value) is not int
                or not 0 <= value <= 1000000
            ):
                raise ValueError(
                    "Invalid security metadata count."
                )

            sanitized[key] = value

        elif key == "remember_me":
            if type(value) is not bool:
                raise ValueError(
                    "Invalid security metadata boolean."
                )

            sanitized[key] = value

        else:
            raise ValueError(
                "Unsupported security metadata field."
            )

    return sanitized


@transaction.atomic
def record_security_event(
    *,
    event_type,
    outcome,
    user=None,
    request=None,
    metadata=None,
):
    if event_type not in EventType.values:
        raise ValueError("Invalid security event type.")

    if outcome not in Outcome.values:
        raise ValueError("Invalid security event outcome.")

    if user is not None:
        if (
            not user.is_authenticated
            or user.pk is None
            or user._state.adding
        ):
            raise ValueError("Invalid security event user.")

    masked_ip = ""
    user_agent = ""

    if request is not None:
        masked_ip = mask_ip(
            get_request_ip(request)
        )

        user_agent = sanitize_user_agent(
            request.META.get(
                "HTTP_USER_AGENT",
                "",
            )
        )

    event = SecurityEvent.objects.create(
        user=user,
        event_type=event_type,
        outcome=outcome,
        masked_ip=masked_ip,
        user_agent=user_agent,
        metadata=sanitize_metadata(metadata),
    )

    create_security_notification(
        event=event,
    )

    return event


def record_two_factor_request_rejection(*, request, user, purpose, error, action=None):
    """Record a quota refusal after the challenge transaction rolled back."""
    if getattr(error, "code", None) not in {"challenge_cooldown", "challenge_limit"}:
        return None

    metadata = {"reason": "rate_limited", "method": "email_otp", "purpose": str(purpose)}
    if action is not None:
        metadata["action"] = action

    return record_security_event(
        user=user,
        request=request,
        event_type=EventType.TWO_FACTOR_VERIFICATION,
        outcome=Outcome.BLOCKED,
        metadata=metadata,
    )
