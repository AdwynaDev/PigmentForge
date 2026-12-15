from django.db import transaction

from .profile_models import ProfileAvatar
from .profile_services import ProfileConflict, _locked_profile


@transaction.atomic
def update_avatar(*, request, revision, action, png=None):
    """Serialize with profile edits and link changes, including the first upload."""
    _, profile = _locked_profile(request, revision)
    if action in ("upload", "preset"):
        if not png:
            raise ValueError("A processed image is required.")
        if profile.pk is None:
            profile.save()
        # A previous sharing decision never applies to a replacement image.
        ProfileAvatar.objects.update_or_create(
            profile=profile,
            defaults={"png": png, "is_visible": False},
        )
    else:
        if profile.pk is None:
            raise ProfileConflict
        avatar = ProfileAvatar.objects.filter(profile=profile)
        if action == "remove":
            changed, _details = avatar.delete()
        elif action in ("show", "hide"):
            visible = action == "show"
            changed = avatar.filter(is_visible=not visible).update(is_visible=visible)
        else:
            raise ValueError("Unknown avatar action.")
        if not changed:
            raise ProfileConflict
    profile.revision += 1
    profile.save(update_fields=["revision"])
