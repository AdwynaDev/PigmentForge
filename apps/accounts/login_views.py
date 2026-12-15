from .security_events import record_two_factor_request_rejection

from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import (
    require_http_methods,
    require_POST,
    require_safe,
)

from .administration import administration_sections
from .login_forms import LoginForm
from .preference_services import landing_route
from .session_management import get_active_sessions
from .session_policy import is_privileged_user
from .two_factor_login import (
    clear_pending_login,
    initiate_two_factor_login,
)
from .two_factor_management import is_two_factor_enabled


@sensitive_post_parameters("password")
@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def sign_in(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")

    if request.method == "POST":
        clear_pending_login(request)

        form = LoginForm(
            request=request,
            data=request.POST,
        )

        if form.is_valid():
            user = form.get_user()

            remember_me = (
                form.cleaned_data["remember_me"]
            )

            if is_two_factor_enabled(user):
                try:
                    initiate_two_factor_login(
                        request=request,
                        user=user,
                        remember_me=remember_me,
                    )

                except ValidationError as error:
                    record_two_factor_request_rejection(
                        request=request, user=user, purpose="login", error=error,
                    )
                    form.add_error(None, error)

                else:
                    return redirect(
                        "accounts:two_factor_login"
                    )

            else:
                request.pigmentforge_remember_me = (
                    remember_me
                )

                login(request, user)

                return redirect(landing_route(user))

    else:
        form = LoginForm(request=request)

    return render(
        request,
        "accounts/login.html",
        {"form": form},
    )


@never_cache
@csrf_protect
@require_POST
def sign_out(request):
    request.pigmentforge_voluntary_logout = True

    logout(request)

    return redirect("accounts:login")


@never_cache
@require_safe
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def dashboard(request):
    active_sessions = get_active_sessions(
        user=request.user
    )

    context = {
        "active_session_count": len(active_sessions),
        "show_administration": bool(administration_sections(request)),
        "email_verified": (
            request.user.email_verified_at is not None
        ),
        "is_privileged_account": is_privileged_user(
            request.user
        ),
    }

    return render(
        request,
        "accounts/dashboard.html",
        context,
    )
