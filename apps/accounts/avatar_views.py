from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_safe

from .avatar_forms import AvatarForm, PRESETS
from .avatar_presets import PRESET_KEYS, preset_png
from .avatar_services import update_avatar
from .profile_models import ProfileAvatar
from .profile_services import (
    ProfileConflict,
    get_private_profile,
    profile_initials,
    shared_profiles,
)
from .profile_views import conflict_response, profile_response


@sensitive_post_parameters()
@never_cache
@csrf_protect
@require_http_methods(["GET", "HEAD", "POST"])
@login_required(login_url="accounts:login", redirect_field_name=None)
def avatar_settings(request):
    if request.method == "POST":
        form = AvatarForm(request.POST, request.FILES)
        if form.is_valid():
            data = form.cleaned_data
            try:
                update_avatar(
                    request=request,
                    revision=data["revision"],
                    action=data["action"],
                    png=data.get("png"),
                )
            except ProfileConflict:
                return conflict_response(request)
            feedback = {
                "upload": _("Avatar saved. It is private."),
                "preset": _("Gallery avatar saved. It is private."),
                "remove": _("Avatar removed. Your initials are back."),
                "show": _("Your avatar will appear whenever your profile is shared."),
                "hide": _("Avatar hidden from your shared profile."),
            }
            messages.success(request, feedback[data["action"]])
            return profile_response(redirect("accounts:avatar_settings"))
    else:
        form = AvatarForm()

    profile = get_private_profile(request.user)
    return profile_response(render(
        request,
        "accounts/avatar_settings.html",
        {
            "form": form,
            "profile": profile,
            "initials": profile_initials(request.user.username),
            "presets": PRESETS,
        },
        status=400 if form.is_bound else 200,
    ))


def _png_response(png):
    if png is None:
        response = HttpResponse(status=404)
    else:
        response = HttpResponse(bytes(png), content_type="image/png")
        response["Content-Disposition"] = 'inline; filename="avatar.png"'
    response["X-Content-Type-Options"] = "nosniff"
    response["Cross-Origin-Resource-Policy"] = "same-origin"
    return profile_response(response)


@never_cache
@require_safe
@login_required(login_url="accounts:login", redirect_field_name=None)
def avatar_image(request):
    png = ProfileAvatar.objects.filter(
        profile__user=request.user,
    ).values_list("png", flat=True).first()
    return _png_response(png)


@never_cache
@require_safe
@login_required(login_url="accounts:login", redirect_field_name=None)
def avatar_preset(request, key):
    return _png_response(preset_png(key) if key in PRESET_KEYS else None)


@never_cache
@require_safe
def shared_avatar_image(request, public_id):
    # Recheck the live share, user eligibility and field visibility even if
    # someone has kept a direct image URL from an older profile page.
    png = ProfileAvatar.objects.filter(
        profile__in=shared_profiles(public_id),
        is_visible=True,
    ).values_list("png", flat=True).first()
    return _png_response(png)
