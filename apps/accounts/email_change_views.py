from .two_factor_navigation import redirect_for_step_up

from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .email_change_confirmation import get_pending_email_change
from .email_change_forms import EmailChangeForm
from .email_change_workflow import (
    initiate_email_change,
    complete_email_change,
)


EMAIL_CHANGE_SESSION_KEY = "pigmentforge_email_change"
EMAIL_CHANGE_COMPLETE_KEY = "pigmentforge_email_change_complete"
EMAIL_CHANGE_URL_TOKEN = "verify-email"


def secure_email_change_response(response):
    response["Referrer-Policy"] = "same-origin"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


def invalid_email_change_response(request):
    request.session.pop(
        EMAIL_CHANGE_SESSION_KEY,
        None,
    )

    return secure_email_change_response(
        render(
            request,
            "accounts/email_change_invalid.html",
            status=400,
        )
    )


@sensitive_post_parameters("current_password")
@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def change_email(request):
    verification_redirect = redirect_for_step_up(
        request=request,
        action="change_email",
    )

    if verification_redirect is not None:
        return verification_redirect

    if request.method == "POST":
        form = EmailChangeForm(request.POST)

        if form.is_valid():
            try:
                initiate_email_change(
                    request=request,
                    new_email=form.cleaned_data["new_email"],
                    current_password=form.cleaned_data[
                        "current_password"
                    ],
                )

            except ValidationError as error:
                form.add_error(None, error)

            else:
                request.session.pop(
                    EMAIL_CHANGE_SESSION_KEY,
                    None,
                )

                return redirect(
                    "accounts:email_change_sent"
                )

    else:
        form = EmailChangeForm()

    return secure_email_change_response(
        render(
            request,
            "accounts/email_change.html",
            {"form": form},
        )
    )


@never_cache
@require_http_methods(["GET", "HEAD"])
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def email_change_sent(request):
    return secure_email_change_response(
        render(
            request,
            "accounts/email_change_sent.html",
        )
    )


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def email_change_confirm(request, token):
    if token != EMAIL_CHANGE_URL_TOKEN:
        if request.method != "GET":
            return invalid_email_change_response(request)

        pending = get_pending_email_change(
            user=request.user,
            token=token,
        )

        if pending is None:
            return invalid_email_change_response(request)

        request.session[EMAIL_CHANGE_SESSION_KEY] = {
            "user_id": str(request.user.pk),
            "token": token,
        }

        return secure_email_change_response(
            redirect(
                "accounts:email_change_confirm",
                token=EMAIL_CHANGE_URL_TOKEN,
            )
        )

    data = request.session.get(
        EMAIL_CHANGE_SESSION_KEY
    )

    if (
        not isinstance(data, dict)
        or data.get("user_id") != str(request.user.pk)
        or not isinstance(data.get("token"), str)
    ):
        return invalid_email_change_response(request)

    secret_token = data["token"]

    pending = get_pending_email_change(
        user=request.user,
        token=secret_token,
    )

    if pending is None:
        return invalid_email_change_response(request)

    if request.method == "POST":
        try:
            result = complete_email_change(
                request=request,
                token=secret_token,
            )

        except ValidationError:
            return invalid_email_change_response(request)

        request.session.pop(
            EMAIL_CHANGE_SESSION_KEY,
            None,
        )

        if result["reauthentication_required"]:
            logout(request)

            return secure_email_change_response(
                render(
                    request,
                    "accounts/email_change_reconnect.html",
                )
            )

        request.session[EMAIL_CHANGE_COMPLETE_KEY] = str(
            request.user.pk
        )

        return secure_email_change_response(
            redirect(
                "accounts:email_change_complete"
            )
        )

    return secure_email_change_response(
        render(
            request,
            "accounts/email_change_confirm.html",
            {
                "new_email": pending.new_email,
            },
        )
    )


@never_cache
@require_http_methods(["GET", "HEAD"])
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def email_change_complete(request):
    completed_user = request.session.pop(
        EMAIL_CHANGE_COMPLETE_KEY,
        None,
    )

    if completed_user != str(request.user.pk):
        return redirect("accounts:account_overview")

    return secure_email_change_response(
        render(
            request,
            "accounts/email_change_complete.html",
        )
    )
