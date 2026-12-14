from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import (
    require_http_methods,
    require_POST,
    require_safe,
)

from .login_forms import LoginForm
from .session_management import get_active_sessions
from .session_policy import is_privileged_user


@sensitive_post_parameters("password")
@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def sign_in(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")

    if request.method == "POST":
        form = LoginForm(
            request=request,
            data=request.POST,
        )

        if form.is_valid():
            request.pigmentforge_remember_me = (
                form.cleaned_data["remember_me"]
            )

            login(
                request,
                form.get_user(),
            )

            return redirect("accounts:dashboard")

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
