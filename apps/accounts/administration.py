"""Read-only, separately authorized sections of the in-site account overview."""

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .lifecycle_models import AccountHold
from .reauthentication import has_valid_registered_session
from .two_factor_session import has_verified_two_factor_session


ACCOUNT_METRICS = "accounts.view_account_metrics"
LIFECYCLE_METRICS = "accounts.view_lifecycle_metrics"


def administration_sections(request):
    """Check the same server-side policy for the link and direct requests."""
    user = request.user
    if not (
        user.is_authenticated and user.is_active and user.is_staff
        and user.email_verified_at is not None
        and has_valid_registered_session(request)
        and has_verified_two_factor_session(request)
    ):
        return frozenset()
    return frozenset(
        permission for permission in (ACCOUNT_METRICS, LIFECYCLE_METRICS)
        if user.has_perm(permission)
    )


def _account_counts():
    verified = Q(is_active=True, email_verified_at__isnull=False)
    return get_user_model().objects.aggregate(
        total=Count("pk"),
        verified_active=Count("pk", filter=verified),
        unverified_inactive=Count(
            "pk", filter=Q(is_active=False, email_verified_at__isnull=True),
        ),
        with_two_factor=Count("pk", filter=verified & Q(two_factor_settings__enabled=True)),
    )


def _lifecycle_counts(now):
    requested = Q(kind=AccountHold.Kind.DELETION_REQUESTED)
    return AccountHold.objects.aggregate(
        deactivated=Count("pk", filter=Q(kind=AccountHold.Kind.DEACTIVATED)),
        cancellable=Count("pk", filter=requested & Q(delete_after__gt=now)),
        awaiting_review=Count("pk", filter=requested & Q(delete_after__lte=now)),
    )


@never_cache
@require_safe
@login_required(login_url="accounts:login", redirect_field_name=None)
def administration(request):
    sections = administration_sections(request)
    if not sections:
        raise PermissionDenied
    now = timezone.now()
    # Do not fetch a section at all when the viewer lacks its permission.
    context = {
        "as_of": now,
        "account_metrics": _account_counts() if ACCOUNT_METRICS in sections else None,
        "lifecycle_metrics": _lifecycle_counts(now) if LIFECYCLE_METRICS in sections else None,
    }
    response = render(request, "accounts/administration.html", context)
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Referrer-Policy"] = "same-origin"
    return response
