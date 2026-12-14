from django.contrib.auth import login, logout
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .login_forms import LoginForm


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
@require_http_methods(["POST"])
def sign_out(request):
    logout(request)

    return redirect("accounts:login")


@never_cache
@require_http_methods(["GET"])
def dashboard(request):
    if not request.user.is_authenticated:
        return redirect("accounts:login")

    return render(
        request,
        "accounts/dashboard.html",
    )
