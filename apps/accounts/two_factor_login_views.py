from .two_factor_session import mark_two_factor_verified

from django.contrib.auth import login
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import (
    require_http_methods,
    require_POST,
)

from .two_factor_forms import TwoFactorLoginForm
from .two_factor_login import (
    clear_pending_login,
    get_pending_login,
    verify_pending_login,
)


@sensitive_post_parameters("code")
@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def two_factor_login(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")

    pending = get_pending_login(request)

    if pending is None:
        clear_pending_login(request)
        return redirect("accounts:login")

    if request.method == "POST":
        form = TwoFactorLoginForm(request.POST)

        if form.is_valid():
            result = verify_pending_login(
                request=request,
                code=form.cleaned_data["code"],
            )

            if result is not None:
                request.pigmentforge_remember_me = (
                    result["remember_me"]
                )

                login(
                    request,
                    result["user"],
                    backend=result["backend"],
                )

                mark_two_factor_verified(request)

                return redirect("accounts:dashboard")

            if get_pending_login(request) is None:
                clear_pending_login(request)
                return redirect("accounts:login")

            form.add_error(
                None,
                _("Invalid or expired verification code."),
            )

    else:
        form = TwoFactorLoginForm()

    response = render(
        request,
        "accounts/two_factor_login.html",
        {"form": form},
    )

    response["Referrer-Policy"] = "same-origin"
    response["X-Robots-Tag"] = "noindex, nofollow"

    return response


@never_cache
@csrf_protect
@require_POST
def cancel_two_factor_login(request):
    clear_pending_login(request)

    return redirect("accounts:login")
