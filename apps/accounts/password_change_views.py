from .two_factor_navigation import redirect_for_step_up

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .password_change import change_account_password
from .password_change_forms import SecurePasswordChangeForm


@sensitive_post_parameters(
    "current_password",
    "new_password",
    "new_password_confirmation",
)
@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def change_password(request):
    verification_redirect = redirect_for_step_up(
        request=request,
        action="change_password",
    )

    if verification_redirect is not None:
        return verification_redirect

    if request.method == "POST":
        form = SecurePasswordChangeForm(request.POST)

        if form.is_valid():
            try:
                session_preserved = change_account_password(
                    request=request,
                    current_password=form.cleaned_data[
                        "current_password"
                    ],
                    new_password=form.cleaned_data[
                        "new_password"
                    ],
                )

            except ValidationError as error:
                form.add_error(None, error)

            else:
                if not session_preserved:
                    return redirect("accounts:login")

                return redirect(
                    "accounts:password_change_complete"
                )

    else:
        form = SecurePasswordChangeForm()

    return render(
        request,
        "accounts/password_change.html",
        {"form": form},
    )


@never_cache
@require_http_methods(["GET", "HEAD"])
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def password_change_complete(request):
    return render(
        request,
        "accounts/password_change_complete.html",
    )
