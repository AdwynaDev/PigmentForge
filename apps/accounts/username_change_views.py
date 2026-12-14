from .two_factor_navigation import redirect_for_step_up

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .username_change import (
    change_account_username,
    can_change_username,
    get_next_username_change_date,
)
from .username_change_forms import UsernameChangeForm


@sensitive_post_parameters("current_password")
@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def change_username(request):
    verification_redirect = redirect_for_step_up(
        request=request,
        action="change_username",
    )

    if verification_redirect is not None:
        return verification_redirect

    if request.method == "POST":
        form = UsernameChangeForm(request.POST)

        if form.is_valid():
            try:
                change_account_username(
                    request=request,
                    new_username=form.cleaned_data[
                        "new_username"
                    ],
                    current_password=form.cleaned_data[
                        "current_password"
                    ],
                )

            except ValidationError as error:
                form.add_error(None, error)

            else:
                return redirect(
                    "accounts:account_overview"
                )

    else:
        form = UsernameChangeForm()

    return render(
        request,
        "accounts/username_change.html",
        {
            "form": form,
            "can_change": can_change_username(
                request.user
            ),
            "next_change_date": get_next_username_change_date(
                request.user
            ),
        },
    )
