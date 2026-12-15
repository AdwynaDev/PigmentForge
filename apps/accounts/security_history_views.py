from datetime import timedelta
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .security_event_models import SecurityEvent


SECURITY_HISTORY_RETENTION_DAYS = 90
SECURITY_HISTORY_PAGE_SIZE = 25


@never_cache
@require_safe
@login_required(
    login_url="accounts:login",
    redirect_field_name=None,
)
def security_history(request):
    event_type = request.GET.get("event_type", "")
    outcome = request.GET.get("outcome", "")

    if event_type not in SecurityEvent.EventType.values:
        event_type = ""

    if outcome not in SecurityEvent.Outcome.values:
        outcome = ""

    cutoff = timezone.now() - timedelta(
        days=SECURITY_HISTORY_RETENTION_DAYS
    )

    events = SecurityEvent.objects.filter(
        user_id=request.user.pk,
        created_at__gte=cutoff,
    ).order_by(
        "-created_at",
        "-pk",
    )

    if event_type:
        events = events.filter(
            event_type=event_type
        )

    if outcome:
        events = events.filter(
            outcome=outcome
        )

    paginator = Paginator(
        events,
        getattr(getattr(request, "account_preferences", None), "page_size", SECURITY_HISTORY_PAGE_SIZE),
    )

    page_number = request.GET.get("page", "1")

    if (
        len(page_number) > 10
        or not page_number.isascii()
        or not page_number.isdecimal()
    ):
        page_number = "1"

    page_obj = paginator.get_page(page_number)

    filter_query = urlencode({
        "event_type": event_type,
        "outcome": outcome,
    })

    context = {
        "page_obj": page_obj,
        "event_types": SecurityEvent.EventType.choices,
        "outcomes": SecurityEvent.Outcome.choices,
        "selected_event_type": event_type,
        "selected_outcome": outcome,
        "filter_query": filter_query,
        "total_events": paginator.count,
        "retention_days": SECURITY_HISTORY_RETENTION_DAYS,
    }

    response = render(
        request,
        "accounts/security_history.html",
        context,
    )

    response["X-Robots-Tag"] = "noindex, nofollow"

    return response
