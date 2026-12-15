from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST, require_safe

from .security_event_models import SecurityEvent
from .security_events import (
    EventType,
    Outcome,
    record_security_event,
)
from .session_management import (
    get_active_sessions,
    revoke_session_by_id,
)
from .session_security import (
    hash_session_key,
    revoke_other_sessions,
)


@never_cache
@require_safe
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def connected_devices(request):
    current_hash = hash_session_key(
        request.session.session_key
    )

    sessions = get_active_sessions(user=request.user)
    # Fetch only this account's successful logins, in one query.
    networks = dict(
        SecurityEvent.objects.filter(
            user=request.user,
            pk__in=[s.login_event_id for s in sessions if s.login_event_id],
            event_type=EventType.LOGIN,
            outcome=Outcome.SUCCESS,
        ).values_list("pk", "masked_ip")
    )

    devices = [
        {
            "id": session.pk,
            "is_current": (
                session.session_key_hash == current_hash
            ),
            "created_at": session.created_at,
            "last_activity_at": session.last_activity_at,
            "user_agent": session.user_agent,
            "masked_ip": networks.get(session.login_event_id, ""),
            "remember_me": session.remember_me,
        }
        for session in sessions
    ]

    return render(
        request,
        "accounts/connected_devices.html",
        {"devices": devices},
    )


@never_cache
@csrf_protect
@require_POST
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def disconnect_device(request, session_id):
    with transaction.atomic():
        revoked = revoke_session_by_id(
            user=request.user,
            session_id=session_id,
            current_session_key=request.session.session_key,
        )

        if revoked:
            record_security_event(
                user=request.user,
                request=request,
                event_type=EventType.SESSION_REVOKED,
                outcome=Outcome.SUCCESS,
                metadata={
                    "reason": "user_requested",
                    "count": 1,
                },
            )

        else:
            record_security_event(
                user=request.user,
                request=request,
                event_type=EventType.SESSION_REVOKED,
                outcome=Outcome.FAILURE,
                metadata={
                    "reason": "invalid_session",
                },
            )

    return redirect("accounts:connected_devices")


@never_cache
@csrf_protect
@require_POST
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def disconnect_other_devices(request):
    with transaction.atomic():
        revoked_count = revoke_other_sessions(
            user=request.user,
            current_session_key=request.session.session_key,
        )

        if revoked_count > 0:
            record_security_event(
                user=request.user,
                request=request,
                event_type=EventType.SESSIONS_REVOKED,
                outcome=Outcome.SUCCESS,
                metadata={
                    "reason": "user_requested",
                    "count": revoked_count,
                },
            )

    return redirect("accounts:connected_devices")
