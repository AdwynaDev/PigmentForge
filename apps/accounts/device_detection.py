from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from .device_detection_email import send_new_device_email
from .login_ip_security import get_request_ip
from .preference_services import recipient_language
from .security_events import (
    EventType,
    Outcome,
    mask_ip,
    sanitize_user_agent,
    record_security_event,
)
from .security_event_models import SecurityEvent


DEVICE_HISTORY_DAYS = 90


@transaction.atomic
def detect_new_device(*, user, request):
    if request is None:
        return None

    if not user.is_authenticated or not user.is_active:
        return None

    # Serialize detection per account, including direct service calls.
    user = get_user_model().objects.select_for_update(no_key=True).get(pk=user.pk)
    if not user.is_active:
        return None

    masked_ip = mask_ip(
        get_request_ip(request)
    )

    user_agent = sanitize_user_agent(
        request.META.get(
            "HTTP_USER_AGENT",
            "",
        )
    )

    if not masked_ip or not user_agent:
        return None

    cutoff = timezone.now() - timedelta(
        days=DEVICE_HISTORY_DAYS
    )

    previous_logins = SecurityEvent.objects.filter(
        user=user,
        event_type=EventType.LOGIN,
        outcome=Outcome.SUCCESS,
        created_at__gte=cutoff,
    ).exclude(
        masked_ip=""
    ).exclude(
        user_agent=""
    )

    if not previous_logins.exists():
        return None

    if previous_logins.filter(
        masked_ip=masked_ip,
        user_agent=user_agent,
    ).exists():
        return None

    if SecurityEvent.objects.filter(
        user=user,
        event_type=EventType.NEW_DEVICE,
        outcome=Outcome.SUCCESS,
        created_at__gte=cutoff,
        masked_ip=masked_ip,
        user_agent=user_agent,
    ).exists():
        return None

    event = record_security_event(
        user=user,
        request=request,
        event_type=EventType.NEW_DEVICE,
        outcome=Outcome.SUCCESS,
    )

    if user.email_verified_at is not None and user.email:
        email = user.email

        language = getattr(
            request,
            "LANGUAGE_CODE",
            "en",
        ).split("-")[0].lower()

        if language not in {"fr", "en"}:
            language = "en"

        transaction.on_commit(
            lambda: send_new_device_email(
                email=email,
                masked_ip=masked_ip,
                user_agent=user_agent,
                language=recipient_language(user, language),
            ),
            robust=True,
        )

    return event
