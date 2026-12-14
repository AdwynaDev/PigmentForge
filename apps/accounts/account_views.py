from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe


@never_cache
@require_safe
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def account_overview(request):
    return render(
        request,
        "accounts/account_overview.html",
    )
