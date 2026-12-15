from .security_events import record_two_factor_request_rejection

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .two_factor_forms import TwoFactorVerificationForm
from .two_factor_reauthentication import (
    STEP_UP_PENDING_KEY,
    clear_step_up,
    initiate_step_up,
    complete_step_up,
)


ACTION_ROUTES = {
    "deactivate_account": "accounts:deactivate_account",
    "delete_account": "accounts:delete_account",
    "change_password": "accounts:change_password",
    "change_email": "accounts:change_email",
    "change_username": "accounts:change_username",
}


def secure_response(response):
    response["Referrer-Policy"] = "same-origin"
    response["X-Robots-Tag"] = "noindex, nofollow"

    return response


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def request_step_up(request, action):
    if action not in ACTION_ROUTES:
        return redirect("accounts:security_settings")

    error = None

    if request.method == "POST":
        try:
            initiate_step_up(
                request=request,
                action=action,
            )

        except ValidationError as exc:
            record_two_factor_request_rejection(
                request=request, user=request.user, purpose="reauth",
                action=action, error=exc,
            )
            error = exc.messages[0]

        else:
            return redirect(
                "accounts:step_up_verify"
            )

    return secure_response(
        render(
            request,
            "accounts/two_factor_step_up_request.html",
            {
                "action": action,
                "error": error,
                "return_route": ACTION_ROUTES[action],
            },
        )
    )


@sensitive_post_parameters("code")
@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def verify_step_up(request):
    pending = request.session.get(
        STEP_UP_PENDING_KEY
    )

    if not isinstance(pending, dict):
        return redirect("accounts:security_settings")

    action = pending.get("action")

    if (
        action not in ACTION_ROUTES
        or pending.get("user_id") != str(request.user.pk)
    ):
        clear_step_up(request)

        return redirect("accounts:security_settings")

    if request.method == "POST":
        form = TwoFactorVerificationForm(request.POST)

        if form.is_valid():
            try:
                verified = complete_step_up(
                    request=request,
                    code=form.cleaned_data["code"],
                )

            except ValidationError as error:
                form.add_error(None, error)

            else:
                if verified:
                    return redirect(
                        ACTION_ROUTES[action]
                    )

                form.add_error(
                    None,
                    _("Invalid or expired verification code."),
                )

    else:
        form = TwoFactorVerificationForm()

    return secure_response(
        render(
            request,
            "accounts/two_factor_step_up_verify.html",
            {
                "form": form,
                "action": action,
            },
        )
    )
