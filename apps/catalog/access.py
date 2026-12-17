"""Common staff checks for independent catalogue permissions."""

from apps.accounts.reauthentication import has_valid_registered_session
from apps.accounts.two_factor_session import has_verified_two_factor_session


def staff_has_permission(request, permission, user=None):
    user = request.user if user is None else user
    return (
        user.is_authenticated
        and user.pk == request.user.pk
        and user.is_active
        and user.is_staff
        and user.email_verified_at is not None
        and user.has_perm(permission)
        and has_valid_registered_session(request)
        and has_verified_two_factor_session(request)
    )


def can_manage(request, user=None):
    return staff_has_permission(request, "catalog.manage_catalog", user)


def can_merge(request, user=None):
    return staff_has_permission(request, "catalog.merge_paints", user)
