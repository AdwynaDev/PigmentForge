from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST, require_safe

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

    devices = [
        {
            "id": session.pk,
            "is_current": (
                session.session_key_hash == current_hash
            ),
            "created_at": session.created_at,
            "last_activity_at": session.last_activity_at,
            "user_agent": session.user_agent,
            "remember_me": session.remember_me,
        }
        for session in get_active_sessions(
            user=request.user
        )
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
    revoke_session_by_id(
        user=request.user,
        session_id=session_id,
        current_session_key=request.session.session_key,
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
    revoke_other_sessions(
        user=request.user,
        current_session_key=request.session.session_key,
    )

    return redirect("accounts:connected_devices")
