from .security_events import record_two_factor_request_rejection

from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from .two_factor_forms import TwoFactorLoginForm
from .two_factor_login import (
    clear_pending_login,
    get_pending_login,
)
from .two_factor_resend import resend_login_code


@never_cache
@csrf_protect
@require_POST
def resend_two_factor_login(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")

    pending = get_pending_login(request)
    if pending is None:
        clear_pending_login(request)
        return redirect("accounts:login")

    try:
        resend_login_code(request=request)

    except ValidationError as error:
        record_two_factor_request_rejection(
            request=request, user=pending["user"], purpose="login", error=error,
        )
        if get_pending_login(request) is None:
            clear_pending_login(request)
            return redirect("accounts:login")

        response = render(
            request,
            "accounts/two_factor_login.html",
            {
                "form": TwoFactorLoginForm(),
                "resend_error": error.messages[0],
            },
        )

    else:
        response = render(
            request,
            "accounts/two_factor_login.html",
            {
                "form": TwoFactorLoginForm(),
                "resend_success": _(
                    "A new verification code has been requested."
                ),
            },
        )

    response["Referrer-Policy"] = "same-origin"
    response["X-Robots-Tag"] = "noindex, nofollow"

    return response
