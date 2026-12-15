from .notifications import get_unread_notification_count


def notification_context(request):
    user = getattr(request, "user", None)

    unread_count = 0

    if user is not None and user.is_authenticated:
        unread_count = get_unread_notification_count(
            user=user,
        )

    return {
        "unread_notification_count": unread_count,
    }
