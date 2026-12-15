from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, transaction

from .preference_models import AccountPreferences
from .reauthentication import has_valid_registered_session


class PreferenceConflict(Exception):
    """An older settings form must not overwrite more recent changes."""


def preferences_for(user):
    if user.is_authenticated and user.pk is not None:
        stored = AccountPreferences.objects.filter(user_id=user.pk).first()
        if stored is not None:
            return stored
    return AccountPreferences()


def _language_for(fallback, **lookup):
    try:
        language = AccountPreferences.objects.filter(**lookup).values_list(
            "language", flat=True,
        ).first()
    except DatabaseError:
        # A failed preference lookup must not suppress a security message.
        return fallback
    return language if language in ("fr", "en") else fallback


def recipient_language(user, fallback):
    if not isinstance(user, get_user_model()) or user.pk is None or user._state.adding:
        return fallback
    return _language_for(fallback, user_id=user.pk)


def recipient_email_language(email, fallback):
    return _language_for(fallback, user__email=email)


def landing_route(user):
    # Only named local destinations can be selected, never arbitrary URLs.
    page = preferences_for(user).start_page
    allowed = dict(AccountPreferences._meta.get_field("start_page").choices)
    return "accounts:" + (page if page in allowed else "dashboard")


@transaction.atomic
def save_preferences(request, form, *, reset=False):
    owner = get_user_model().objects.select_for_update().filter(
        pk=request.user.pk, is_active=True,
    ).first()
    if owner is None or not has_valid_registered_session(request):
        raise PermissionDenied
    current = preferences_for(owner)
    if current.revision != form.cleaned_data["revision"]:
        raise PreferenceConflict

    if reset:
        # Keep a versioned row, so a stale tab cannot undo the reset.
        values = AccountPreferences(user=owner)
    else:
        values = current
        values.user = owner
        for field in form.Meta.fields:
            setattr(values, field, form.cleaned_data[field])

    values.revision = current.revision + 1
    values.save()
    return values
