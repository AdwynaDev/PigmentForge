from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .lifecycle_forms import HoldForm, RestoreConfirmForm, RestoreRequestForm
from .lifecycle_services import place_hold, request_restore_code, restore_account
from .session_policy import is_privileged_user
from .two_factor_navigation import redirect_for_step_up


def private(response):
    response["Referrer-Policy"] = "same-origin"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@sensitive_post_parameters("current_password")
@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
@login_required(login_url="accounts:login", redirect_field_name=None)
def account_hold(request, action):
    if is_privileged_user(request.user):
        raise PermissionDenied
    challenge = redirect_for_step_up(request=request, action=action)
    if challenge:
        return private(challenge)

    deletion = action == "delete_account"
    form = HoldForm(request.POST if request.method == "POST" else None, deletion=deletion)
    if request.method == "POST" and form.is_valid():
        try:
            place_hold(
                request=request,
                action=action,
                password=form.cleaned_data["current_password"],
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            logout(request)
            messages.success(
                request,
                _("Deletion requested. You have 30 days to cancel.")
                if deletion else _("Your account has been deactivated."),
            )
            return private(redirect("accounts:restore_confirm"))

    return private(render(request, "accounts/account_hold.html", {
        "form": form, "deletion": deletion,
    }))


@sensitive_post_parameters("email")
@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def restore_request(request):
    if request.user.is_authenticated:
        return redirect("accounts:account_overview")
    form = RestoreRequestForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        request_restore_code(request=request, email=form.cleaned_data["email"])
        return private(redirect("accounts:restore_confirm"))

    return private(render(request, "accounts/restore_request.html", {"form": form}))


@sensitive_post_parameters("email", "password", "code")
@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def restore_confirm(request):
    if request.user.is_authenticated:
        return redirect("accounts:account_overview")
    form = RestoreConfirmForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        if restore_account(request=request, **form.cleaned_data):
            messages.success(request, _("Your account is active again. Please sign in."))
            return private(redirect("accounts:login"))
        form.add_error(None, _("Unable to reactivate this account. Check your details or request a new code."))

    return private(render(request, "accounts/restore_confirm.html", {"form": form}))
