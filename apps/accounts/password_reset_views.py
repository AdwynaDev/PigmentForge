from django.contrib.auth import logout
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .password_reset_confirmation import get_reset_user
from .password_reset_forms import (
    PasswordResetRequestForm,
    PasswordResetConfirmForm,
)
from .password_reset_workflow import (
    initiate_password_recovery,
    complete_password_recovery,
)


RESET_SESSION_KEY = "pigmentforge_password_reset"
RESET_URL_TOKEN = "set-password"


def secure_reset_response(response):
    response["Referrer-Policy"] = "same-origin"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


def invalid_reset_response(request):
    request.session.pop(RESET_SESSION_KEY, None)

    return secure_reset_response(
        render(
            request,
            "accounts/password_reset_invalid.html",
            status=400,
        )
    )


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def password_reset_request(request):
    if request.method == "POST":
        form = PasswordResetRequestForm(request.POST)

        if form.is_valid():
            initiate_password_recovery(
                request=request,
                email=form.cleaned_data["email"],
            )

            return secure_reset_response(
                redirect("accounts:password_reset_sent")
            )

    else:
        form = PasswordResetRequestForm()

    return secure_reset_response(
        render(
            request,
            "accounts/password_reset_request.html",
            {"form": form},
        )
    )


@never_cache
@require_http_methods(["GET", "HEAD"])
def password_reset_sent(request):
    return secure_reset_response(
        render(
            request,
            "accounts/password_reset_sent.html",
        )
    )


@sensitive_post_parameters(
    "new_password",
    "new_password_confirmation",
)
@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def password_reset_confirm(request, uidb64, token):
    if token != RESET_URL_TOKEN:
        if request.method != "GET":
            return invalid_reset_response(request)

        user = get_reset_user(
            uid=uidb64,
            token=token,
        )

        if user is None:
            return invalid_reset_response(request)

        if request.user.is_authenticated:
            logout(request)

        request.session.cycle_key()

        request.session[RESET_SESSION_KEY] = {
            "uid": uidb64,
            "token": token,
        }

        return secure_reset_response(
            redirect(
                "accounts:password_reset_confirm",
                uidb64=uidb64,
                token=RESET_URL_TOKEN,
            )
        )

    reset_data = request.session.get(
        RESET_SESSION_KEY
    )

    if (
        not isinstance(reset_data, dict)
        or reset_data.get("uid") != uidb64
        or not isinstance(reset_data.get("token"), str)
    ):
        return invalid_reset_response(request)

    secret_token = reset_data["token"]

    user = get_reset_user(
        uid=uidb64,
        token=secret_token,
    )

    if user is None:
        return invalid_reset_response(request)

    if request.method == "POST":
        form = PasswordResetConfirmForm(request.POST)

        if form.is_valid():
            try:
                complete_password_recovery(
                    request=request,
                    uid=uidb64,
                    token=secret_token,
                    new_password=form.cleaned_data[
                        "new_password"
                    ],
                )

            except ValidationError as error:
                # Password validators can return a list of errors without a top-level code.
                if getattr(error, "code", None) == "invalid_reset_token":
                    return invalid_reset_response(request)

                form.add_error(None, error)

            else:
                request.session.pop(
                    RESET_SESSION_KEY,
                    None,
                )

                logout(request)

                return secure_reset_response(
                    redirect(
                        "accounts:password_reset_complete"
                    )
                )

    else:
        form = PasswordResetConfirmForm()

    return secure_reset_response(
        render(
            request,
            "accounts/password_reset_confirm.html",
            {"form": form},
        )
    )


@never_cache
@require_http_methods(["GET", "HEAD"])
def password_reset_complete(request):
    return secure_reset_response(
        render(
            request,
            "accounts/password_reset_complete.html",
        )
    )
