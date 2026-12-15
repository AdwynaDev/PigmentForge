from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST, require_safe

from .notifications import (
    notifications_for_user,
    mark_notification_as_read,
    mark_notification_as_unread,
    mark_all_notifications_as_read,
)


NOTIFICATION_PAGE_SIZE = 25


@never_cache
@require_safe
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def notification_center(request):
    prefs = getattr(request, "account_preferences", None)
    selected_status = request.GET.get("status", getattr(prefs, "notification_filter", "all"))

    if selected_status not in {"all", "read", "unread"}:
        selected_status = "all"

    notifications = notifications_for_user(request.user).select_related(
        "security_event",
    ).order_by(
        "-created_at",
        "-pk",
    )

    if selected_status == "unread":
        notifications = notifications.filter(
            read_at__isnull=True,
        )

    elif selected_status == "read":
        notifications = notifications.filter(
            read_at__isnull=False,
        )

    paginator = Paginator(
        notifications,
        getattr(prefs, "page_size", NOTIFICATION_PAGE_SIZE),
    )

    page_number = request.GET.get("page", "1")

    if (
        len(page_number) > 10
        or not page_number.isascii()
        or not page_number.isdecimal()
    ):
        page_number = "1"

    response = render(
        request,
        "accounts/notifications.html",
        {
            "page_obj": paginator.get_page(page_number),
            "selected_status": selected_status,
            "total_notifications": paginator.count,
        },
    )

    response["X-Robots-Tag"] = "noindex, nofollow"

    return response


@never_cache
@csrf_protect
@require_POST
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def notification_read(request, notification_id):
    mark_notification_as_read(
        user=request.user,
        notification_id=notification_id,
    )

    return redirect("accounts:notifications")


@never_cache
@csrf_protect
@require_POST
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def notification_unread(request, notification_id):
    mark_notification_as_unread(
        user=request.user,
        notification_id=notification_id,
    )

    return redirect("accounts:notifications")


@never_cache
@csrf_protect
@require_POST
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def notifications_read_all(request):
    mark_all_notifications_as_read(
        user=request.user,
    )

    return redirect("accounts:notifications")
