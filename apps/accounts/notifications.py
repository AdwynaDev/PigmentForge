from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from .notification_models import Notification
from .security_event_models import SecurityEvent


EventType = SecurityEvent.EventType
Outcome = SecurityEvent.Outcome
Severity = Notification.Severity


SECURITY_NOTIFICATION_RULES = {
    EventType.NEW_DEVICE: Severity.WARNING,
    EventType.PASSWORD_CHANGED: Severity.WARNING,
    EventType.PASSWORD_RESET_REQUESTED: Severity.WARNING,
    EventType.PASSWORD_RESET_COMPLETED: Severity.CRITICAL,
    EventType.EMAIL_CHANGE_REQUESTED: Severity.WARNING,
    EventType.EMAIL_CHANGED: Severity.CRITICAL,
    EventType.USERNAME_CHANGED: Severity.INFO,
    EventType.TWO_FACTOR_ENABLED: Severity.INFO,
    EventType.TWO_FACTOR_DISABLED: Severity.CRITICAL,
    EventType.RECOVERY_CODE_USED: Severity.WARNING,
    EventType.RECOVERY_CODES_REGENERATED: Severity.WARNING,
    EventType.ROLE_CHANGED: Severity.WARNING,
    EventType.SESSIONS_REVOKED: Severity.INFO,
    EventType.ACCOUNT_DEACTIVATED: Severity.WARNING,
    EventType.ACCOUNT_REACTIVATED: Severity.INFO,
    EventType.ACCOUNT_DELETION_REQUESTED: Severity.CRITICAL,
    EventType.ACCOUNT_DELETION_CANCELLED: Severity.INFO,
    EventType.DATA_EXPORT_REQUESTED: Severity.WARNING,
    EventType.ACCOUNT_SUSPENDED: Severity.CRITICAL,
    EventType.ACCOUNT_UNSUSPENDED: Severity.INFO,
}


def get_security_notification_severity(event):
    if event.user_id is None:
        return None

    if event.event_type == EventType.LOGIN:
        if (
            event.outcome == Outcome.BLOCKED
            and event.metadata.get("reason") == "account_locked"
        ):
            return Severity.WARNING

        return None

    if event.outcome != Outcome.SUCCESS:
        return None

    if event.event_type == EventType.SESSION_REVOKED:
        if event.metadata.get("reason") == "user_requested":
            return Severity.INFO

        return None

    return SECURITY_NOTIFICATION_RULES.get(
        event.event_type
    )


ACCOUNT_LOCK_NOTIFICATION_COOLDOWN = timedelta(minutes=30)


@transaction.atomic
def create_security_notification(*, event):
    if (
        not isinstance(event, SecurityEvent)
        or event.pk is None
        or event._state.adding
    ):
        raise ValueError("Invalid security event.")

    severity = get_security_notification_severity(event)

    if severity is None:
        return None

    if event.event_type == EventType.LOGIN:
        # Preserve every blocked event, but avoid flooding the inbox.
        get_user_model().objects.select_for_update(no_key=True).get(
            pk=event.user_id
        )
        existing = Notification.objects.filter(security_event=event).first()
        if existing is not None:
            if existing.user_id != event.user_id:
                raise ValueError("Notification ownership mismatch.")
            return existing

        if Notification.objects.filter(
            user_id=event.user_id,
            security_event__event_type=EventType.LOGIN,
            security_event__outcome=Outcome.BLOCKED,
            security_event__metadata__reason="account_locked",
            created_at__gte=timezone.now() - ACCOUNT_LOCK_NOTIFICATION_COOLDOWN,
        ).exists():
            return None

    notification, created = (
        Notification.objects.get_or_create(
            security_event=event,
            defaults={
                "user_id": event.user_id,
                "category": Notification.Category.SECURITY,
                "severity": severity,
                "notification_type": event.event_type,
            },
        )
    )

    if notification.user_id != event.user_id:
        raise ValueError("Notification ownership mismatch.")

    return notification


def notifications_for_user(user):
    """Filter on both owners as defense in depth."""
    return Notification.objects.filter(user=user).filter(
        Q(security_event__isnull=True)
        | Q(security_event__user_id=F("user_id"))
    )


def get_unread_notification_count(*, user):
    if not user.is_authenticated or not user.is_active:
        return 0

    return notifications_for_user(user).filter(
        read_at__isnull=True,
    ).count()


def mark_notification_as_read(*, user, notification_id):
    if not user.is_authenticated or not user.is_active:
        return False

    if type(notification_id) is not int:
        return False

    if not 1 <= notification_id <= 9223372036854775807:
        return False

    now = timezone.now()

    updated = notifications_for_user(user).filter(
        pk=notification_id,
        read_at__isnull=True,
        created_at__lte=now,
    ).update(
        read_at=now,
    )

    return updated == 1


def mark_all_notifications_as_read(*, user):
    if not user.is_authenticated or not user.is_active:
        return 0

    now = timezone.now()

    return notifications_for_user(user).filter(
        read_at__isnull=True,
        created_at__lte=now,
    ).update(
        read_at=now,
    )


def mark_notification_as_unread(*, user, notification_id):
    if not user.is_authenticated or not user.is_active:
        return False

    if type(notification_id) is not int:
        return False

    if not 1 <= notification_id <= 9223372036854775807:
        return False

    updated = notifications_for_user(user).filter(
        pk=notification_id,
        read_at__isnull=False,
    ).update(
        read_at=None,
    )

    return updated == 1
