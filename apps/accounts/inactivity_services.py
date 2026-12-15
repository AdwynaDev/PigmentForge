"""Non-destructive reminders. All writes lock the account before its notice state."""

from calendar import monthrange
from datetime import UTC, timedelta
from functools import partial
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .inactivity_email import send_inactivity_email
from .inactivity_models import InactivityState
from .lifecycle_models import AccountHold
from .notification_models import Notification
from .preference_services import preferences_for
from .reauthentication import has_valid_registered_session
from .session_models import UserSession
from .session_policy import is_privileged_user

User = get_user_model()

NOTICE_STAGES = (36, 24, 12)
REVIEW_DELAY = timedelta(days=30)
CLAIM_LIFETIME = timedelta(minutes=30)
CLEAR_CYCLE = {
    "activity_at": None, "months": 0, "sent_at": None, "review_after": None,
    "claim_id": None, "claimed_at": None,
}


def clear_inactivity_cycle(user, *, confirmed=False):
    """Call while the account is locked. Do not write a row for each new login."""
    if confirmed:
        InactivityState.objects.update_or_create(
            user=user, defaults={**CLEAR_CYCLE, "confirmed_at": timezone.now()},
        )
    else:
        InactivityState.objects.filter(user=user).filter(
            Q(months__gt=0) | Q(claim_id__isnull=False),
        ).update(**CLEAR_CYCLE)


def _eligible(user):
    return (
        user is not None and user.is_active and user.email_verified_at is not None
        and not is_privileged_user(user)
        and not AccountHold.objects.filter(user=user).exists()
    )


@transaction.atomic
def confirm_retention(request):
    user = User.objects.select_for_update().filter(pk=request.user.pk).first()
    if not _eligible(user) or not has_valid_registered_session(request):
        raise PermissionDenied
    clear_inactivity_cycle(user, confirmed=True)


def _anniversary(start, months):
    # All stages are whole years. A leap-day anniversary falls on February 28.
    start = start.astimezone(UTC)
    year = start.year + months // 12
    if year > 9999:
        return None
    day = min(start.day, monthrange(year, start.month)[1])
    return start.replace(year=year, day=day)


def _activity(user, state):
    last_use = (
        UserSession.objects.filter(user=user)
        .order_by("-last_activity_at").values_list("last_activity_at", flat=True).first()
    )
    dates = (
        user.date_joined, user.email_verified_at, user.last_login, last_use,
        state.confirmed_at, state.activity_at,
    )
    return max(value for value in dates if value is not None)


def _decision(user, state, now):
    """Return one stage only, with the most recent known activity as a cycle key."""
    anchor = _activity(user, state)
    for months in NOTICE_STAGES:
        target = _anniversary(anchor, months)
        if target is None or now < target:
            continue
        if state.activity_at == anchor and state.months >= months:
            if state.review_after is not None and state.review_after <= now:
                return "review", anchor
            break
        if months == 12 and not preferences_for(user).inactivity_reminder:
            break
        return months, anchor
    return None, anchor


def candidates(now):
    # This coarse filter limits the scan. Use the actual calendar anniversary
    # after locking each candidate, including for arrivals on 29 February.
    cutoff = now - timedelta(days=365)
    return (
        User.objects.filter(
            is_active=True, is_staff=False, is_superuser=False,
            email_verified_at__lte=cutoff, date_joined__lte=cutoff,
        )
        .filter(Q(last_login__isnull=True) | Q(last_login__lte=cutoff))
        .order_by("pk")
        .values_list("pk", flat=True)
        .iterator(chunk_size=250)
    )


def _release(user_id, claim):
    InactivityState.objects.filter(
        user_id=user_id, claim_id=claim,
    ).update(claim_id=None, claimed_at=None)


def _deliver(user_id, claim, stage, anchor):
    # A committed reservation prevents a second worker sending the same notice.
    # Re-check eligibility after commit and again when recording delivery.
    user = User.objects.filter(pk=user_id).first()
    state = InactivityState.objects.filter(user_id=user_id, claim_id=claim).first()
    now = timezone.now()
    if (
        state is None or not _eligible(user) or now >= state.claimed_at + CLAIM_LIFETIME
        or _decision(user, state, now) != (stage, anchor)
    ):
        _release(user_id, claim)
        return
    language = preferences_for(user).language
    if language not in {"fr", "en"}:
        language = settings.LANGUAGE_CODE.split("-")[0]
    deadline = now + REVIEW_DELAY if stage == 36 else None
    if not send_inactivity_email(
        email=user.email, language=language, months=stage, deadline=deadline,
    ):
        _release(user_id, claim)
        return

    with transaction.atomic():
        owner = User.objects.select_for_update().filter(pk=user_id).first()
        state = InactivityState.objects.select_for_update().filter(
            user_id=user_id, claim_id=claim,
        ).first()
        if (
            state is None or not _eligible(owner) or owner.email != user.email
            or _decision(owner, state, timezone.now()) != (stage, anchor)
        ):
            _release(user_id, claim)
            return
        state.activity_at = anchor
        state.months = stage
        state.sent_at = now
        state.review_after = deadline
        state.claim_id = state.claimed_at = None
        state.save()
        Notification.objects.create(
            user=owner, category=Notification.Category.ACCOUNT,
            notification_type=f"inactivity_{stage}",
            severity=Notification.Severity.INFO if stage == 12 else Notification.Severity.WARNING,
        )


@transaction.atomic
def evaluate_account(user_id, *, send=False):
    users = User.objects.select_for_update() if send else User.objects
    user = users.filter(pk=user_id).first()
    if not _eligible(user):
        return None
    states = InactivityState.objects.select_for_update() if send else InactivityState.objects
    state = states.filter(user=user).first() or InactivityState(user=user)
    now = timezone.now()
    if state.claimed_at and now < state.claimed_at + CLAIM_LIFETIME:
        return None
    stage, anchor = _decision(user, state, now)
    if send and stage in NOTICE_STAGES:
        state.claimed_at = now
        state.claim_id = uuid4()
        state.save()
        transaction.on_commit(partial(_deliver, user_id, state.claim_id, stage, anchor))
    return stage
