from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .session_management import get_active_sessions
from .session_policy import get_session_policy
from .session_security import hash_session_key


@never_cache
@require_safe
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def security_settings(request):
    sessions = get_active_sessions(
        user=request.user
    )

    current_hash = hash_session_key(
        request.session.session_key
    )

    current_session = next(
        (
            session
            for session in sessions
            if session.session_key_hash == current_hash
        ),
        None,
    )

    policy = get_session_policy(
        request.user,
        remember_me=(
            current_session.remember_me
            if current_session
            else False
        ),
    )

    context = {
        "active_session_count": len(sessions),
        "current_session": current_session,
        "remember_me_enabled": policy.remember_me,
        "idle_timeout_minutes": int(
            policy.idle_timeout.total_seconds() / 60
        ),
        "absolute_timeout_hours": int(
            policy.absolute_timeout.total_seconds() / 3600
        ),
    }

    return render(
        request,
        "accounts/security_settings.html",
        context,
    )
