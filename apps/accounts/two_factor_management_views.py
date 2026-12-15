from .security_events import record_two_factor_request_rejection

from .two_factor_session import mark_two_factor_verified

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import (
    require_http_methods,
    require_POST,
)

from .session_policy import is_privileged_user
from .two_factor_forms import (
    TwoFactorManagementForm,
    TwoFactorVerificationForm,
)
from .two_factor_management import (
    is_two_factor_enabled,
    initiate_two_factor_management,
    complete_two_factor_management,
)
from .two_factor_models import (
    TwoFactorChallenge,
    TwoFactorRecoveryCode,
)


MANAGEMENT_SESSION_KEY = "pigmentforge_2fa_management"


def secure_response(response):
    response["Referrer-Policy"] = "same-origin"
    response["X-Robots-Tag"] = "noindex, nofollow"

    return response


@sensitive_post_parameters("current_password")
@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def two_factor_settings(request):
    enabled = is_two_factor_enabled(request.user)
    privileged = is_privileged_user(request.user)

    purpose = (
        TwoFactorChallenge.Purpose.DISABLE
        if enabled
        else TwoFactorChallenge.Purpose.ENABLE
    )

    can_manage = not (enabled and privileged)

    if request.method == "POST":
        form = TwoFactorManagementForm(request.POST)

        if form.is_valid() and can_manage:
            try:
                challenge = initiate_two_factor_management(
                    request=request,
                    current_password=form.cleaned_data[
                        "current_password"
                    ],
                    purpose=purpose,
                )

            except ValidationError as error:
                record_two_factor_request_rejection(
                    request=request, user=request.user, purpose=purpose, error=error,
                )
                form.add_error(None, error)

            else:
                request.session[MANAGEMENT_SESSION_KEY] = {
                    "user_id": str(request.user.pk),
                    "challenge_id": str(challenge.pk),
                    "purpose": str(purpose),
                }

                return redirect(
                    "accounts:two_factor_manage_verify"
                )

    else:
        form = TwoFactorManagementForm()

    recovery_count = TwoFactorRecoveryCode.objects.filter(
        user=request.user,
        used_at__isnull=True,
        revoked_at__isnull=True,
    ).count()

    return secure_response(
        render(
            request,
            "accounts/two_factor_settings.html",
            {
                "form": form,
                "enabled": enabled,
                "privileged": privileged,
                "can_manage": can_manage,
                "recovery_count": recovery_count,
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
def two_factor_manage_verify(request):
    pending = request.session.get(
        MANAGEMENT_SESSION_KEY
    )

    if (
        not isinstance(pending, dict)
        or pending.get("user_id") != str(request.user.pk)
        or pending.get("purpose") not in {
            TwoFactorChallenge.Purpose.ENABLE,
            TwoFactorChallenge.Purpose.DISABLE,
        }
        or not isinstance(
            pending.get("challenge_id"), str
        )
    ):
        request.session.pop(
            MANAGEMENT_SESSION_KEY,
            None,
        )

        return redirect(
            "accounts:two_factor_settings"
        )

    if request.method == "POST":
        form = TwoFactorVerificationForm(request.POST)

        if form.is_valid():
            try:
                recovery_codes = (
                    complete_two_factor_management(
                        request=request,
                        challenge_id=pending["challenge_id"],
                        purpose=pending["purpose"],
                        code=form.cleaned_data["code"],
                    )
                )

            except ValidationError as error:
                form.add_error(None, error)

            else:
                request.session.pop(
                    MANAGEMENT_SESSION_KEY,
                    None,
                )

                if recovery_codes:
                    mark_two_factor_verified(request)
                    return secure_response(
                        render(
                            request,
                            "accounts/two_factor_recovery_codes.html",
                            {
                                "recovery_codes": recovery_codes,
                            },
                        )
                    )

                return redirect(
                    "accounts:two_factor_settings"
                )

    else:
        form = TwoFactorVerificationForm()

    return secure_response(
        render(
            request,
            "accounts/two_factor_manage_verify.html",
            {
                "form": form,
                "purpose": pending["purpose"],
            },
        )
    )


@never_cache
@csrf_protect
@require_POST
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def cancel_two_factor_management(request):
    request.session.pop(
        MANAGEMENT_SESSION_KEY,
        None,
    )

    return redirect(
        "accounts:two_factor_settings"
    )
