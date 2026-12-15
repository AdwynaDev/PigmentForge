from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .profile_forms import ProfileForm, SharingForm
from .profile_services import (
    ProfileConflict,
    change_profile_sharing,
    get_private_profile,
    get_shared_card,
    initial_profile_data,
    profile_initials,
    shared_card,
    update_profile,
)


def profile_response(response):
    response["X-Robots-Tag"] = "noindex, nofollow"
    # Keep the same-origin referrer for Django's HTTPS CSRF checks.
    response["Referrer-Policy"] = "same-origin"
    return response


def conflict_response(request):
    return profile_response(render(
        request, "accounts/profile_conflict.html", status=409,
    ))


@sensitive_post_parameters()
@never_cache
@csrf_protect
@require_http_methods(["GET", "HEAD", "POST"])
@login_required(login_url="accounts:login", redirect_field_name=None)
def profile_edit(request):
    profile = get_private_profile(request.user)
    form = ProfileForm(
        request.POST if request.method == "POST" else None,
        initial=initial_profile_data(profile),
    )
    if request.method == "POST" and form.is_valid():
        try:
            update_profile(request=request, data=form.cleaned_data)
        except ProfileConflict:
            return conflict_response(request)
        messages.success(request, _("Profile saved."))
        return profile_response(redirect("accounts:profile_edit"))

    return profile_response(render(
        request,
        "accounts/profile_edit.html",
        {
            "form": form,
            "profile": profile,
            "initials": profile_initials(request.user.username),
            "card": shared_card(profile, request.user.username),
        },
    ))


@never_cache
@csrf_protect
@require_POST
@login_required(login_url="accounts:login", redirect_field_name=None)
def profile_sharing(request):
    form = SharingForm(request.POST)
    if not form.is_valid():
        return profile_response(render(
            request, "accounts/profile_conflict.html", status=400,
        ))
    try:
        change_profile_sharing(request=request, **form.cleaned_data)
    except ProfileConflict:
        return conflict_response(request)
    if form.cleaned_data["action"] == "publish":
        messages.success(request, _("Sharing is on. Anyone with the link can see the preview."))
    else:
        messages.success(request, _("Sharing is off. The old link no longer works."))
    return profile_response(redirect("accounts:profile_edit"))


@never_cache
@require_safe
def shared_profile(request, public_id):
    card = get_shared_card(public_id)
    return profile_response(render(
        request,
        "accounts/shared_profile.html",
        {"card": card},
        status=200 if card is not None else 404,
    ))
