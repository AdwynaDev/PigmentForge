from .legal_services import pending_reviews
from .notifications import get_unread_notification_count
from .preference_models import AccountPreferences


# Display important changes on every possible landing page, including Notifications.
ENTRY_PAGES = frozenset(
    "accounts:" + page for page, _ in AccountPreferences._meta.get_field("start_page").choices
)


def notification_context(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"unread_notification_count": 0}

    context = {"unread_notification_count": get_unread_notification_count(user=user)}
    match = getattr(request, "resolver_match", None)
    if getattr(match, "view_name", None) in ENTRY_PAGES:
        context["legal_updates_pending"] = bool(
            pending_reviews(user, getattr(request, "LANGUAGE_CODE", "en"))
        )
    return context
