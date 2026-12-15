import re
import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.urls import reverse

from .profile_forms import PROFILE_FIELDS, validate_profile_link
from .profile_models import UserProfile
from .reauthentication import has_valid_registered_session


class ProfileConflict(Exception):
    """The owner changed this profile in another tab or device."""


def profile_initials(username):
    parts = [part for part in re.split(r"[-_]+", username) if part]
    if not parts:
        return "?"
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    name = parts[0]
    for index in range(1, len(name)):
        if name[index - 1].islower() and name[index].isupper():
            return (name[0] + name[index]).upper()
    return name[:2].upper()


def get_private_profile(user):
    profile = (
        UserProfile.objects.select_related("avatar")
        .defer("avatar__png")
        .filter(user_id=user.pk)
        .first()
    )
    if profile is None:
        return UserProfile(user_id=user.pk)
    return profile


def initial_profile_data(profile):
    return {
        "revision": profile.revision,
        "bio": profile.bio,
        "country": profile.country,
        "website": profile.website,
        "visible": [
            field for field, _ in PROFILE_FIELDS
            if getattr(profile, "show_" + field)
        ],
    }


def shared_card(profile, username, *, public_id=None):
    """One explicit projection for both owner preview and shared pages."""
    card = {"username": username}
    avatar = getattr(profile, "avatar", None)
    if avatar is not None and avatar.is_visible:
        if public_id is None:
            card["avatar_url"] = reverse("accounts:avatar_image")
        else:
            card["avatar_url"] = reverse(
                "accounts:shared_avatar_image",
                kwargs={"public_id": public_id},
            )
    elif profile.show_initials:
        card["initials"] = profile_initials(username)
    if profile.show_bio and profile.bio:
        card["bio"] = profile.bio
    if profile.show_country and profile.country:
        card["country"] = profile.country
    if profile.show_website and profile.website:
        try:
            validate_profile_link(profile.website)
        except ValidationError:
            pass
        else:
            card["website"] = profile.website
    return card


def shared_profiles(public_id):
    if public_id is None:
        return UserProfile.objects.none()
    return UserProfile.objects.filter(
        public_id=public_id,
        user__is_active=True,
        user__email_verified_at__isnull=False,
    )


def get_shared_card(public_id):
    profile = (
        shared_profiles(public_id)
        .select_related("user", "avatar")
        .only(
            "user__username", "avatar__is_visible", "bio", "country", "website",
            "show_initials", "show_bio", "show_country", "show_website",
        )
        .first()
    )
    if profile is None:
        return None
    return shared_card(profile, profile.user.username, public_id=public_id)


def _locked_profile(request, revision):
    # Always lock the owner first, including the very first save (no row yet).
    owner = (
        get_user_model().objects.select_for_update()
        .filter(pk=request.user.pk, is_active=True)
        .first()
    )
    if owner is None or not has_valid_registered_session(request):
        raise PermissionDenied
    profile = get_private_profile(owner)
    if profile.revision != revision:
        raise ProfileConflict
    return owner, profile


@transaction.atomic
def update_profile(*, request, data):
    _, profile = _locked_profile(request, data["revision"])
    profile.bio = data["bio"]
    profile.country = data["country"]
    profile.website = data["website"]
    selected = set(data["visible"])
    profile.show_initials = "initials" in selected
    profile.show_bio = "bio" in selected
    profile.show_country = "country" in selected
    profile.show_website = "website" in selected
    profile.revision += 1
    profile.save()


@transaction.atomic
def change_profile_sharing(*, request, action, revision):
    owner, profile = _locked_profile(request, revision)
    if profile.pk is None:
        raise ProfileConflict
    if action == "publish":
        if owner.email_verified_at is None:
            raise PermissionDenied
        if profile.public_id is not None:
            raise ProfileConflict
        profile.public_id = uuid.uuid4()
    elif action == "unpublish":
        if profile.public_id is None:
            raise ProfileConflict
        profile.public_id = None
    else:
        raise ValueError("Invalid sharing action.")
    profile.revision += 1
    profile.save(update_fields=["public_id", "revision"])
