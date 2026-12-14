from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .session_management import get_active_sessions
from .session_policy import get_session_policy
from .session_security import hash_session_key
from .two_factor_management import is_two_factor_enabled
from .two_factor_models import TwoFactorRecoveryCode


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

    two_factor_enabled = is_two_factor_enabled(
        request.user
    )

    recovery_count = TwoFactorRecoveryCode.objects.filter(
        user=request.user,
        used_at__isnull=True,
        revoked_at__isnull=True,
    ).count()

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
        "two_factor_enabled": two_factor_enabled,
        "recovery_count": recovery_count,
    }

    return render(
        request,
        "accounts/security_settings.html",
        context,
    )
