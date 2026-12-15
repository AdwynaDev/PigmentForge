from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST, require_safe

from .account_roles import account_role_labels
from .inactivity_models import InactivityState
from .inactivity_services import confirm_retention
from .session_policy import is_privileged_user


@never_cache
@require_safe
@login_required(login_url="accounts:login", redirect_field_name=None)
def account_overview(request):
    allowed = not is_privileged_user(request.user)
    last_confirmation = None
    if allowed:
        last_confirmation = InactivityState.objects.filter(
            user=request.user,
        ).values_list("confirmed_at", flat=True).first()
    return render(
        request,
        "accounts/account_overview.html",
        {
            "allow_account_hold": allowed,
            "last_confirmation": last_confirmation,
            "role_labels": account_role_labels(request.user),
        },
    )


@never_cache
@csrf_protect
@require_POST
@login_required(login_url="accounts:login", redirect_field_name=None)
def keep_account(request):
    confirm_retention(request)
    messages.success(request, _("You confirmed that you want to keep your account."))
    return redirect("accounts:account_overview")
