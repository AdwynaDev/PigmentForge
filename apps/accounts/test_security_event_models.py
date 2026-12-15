from datetime import timedelta

import pytest

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from .notification_models import Notification
from .security_event_models import SecurityEvent


pytestmark = pytest.mark.django_db

User = get_user_model()


@pytest.fixture
def security_user():
    return User.objects.create_user(
        username="SentinelTester",
        email="sentinel@example.com",
        password="Sentinel-Testing-Password-2026!",
        is_active=True,
        email_verified_at=timezone.now(),
    )


@pytest.fixture
def security_event(security_user):
    return SecurityEvent.objects.create(
        user=security_user,
        event_type=SecurityEvent.EventType.LOGIN,
        outcome=SecurityEvent.Outcome.SUCCESS,
    )


@pytest.fixture
def notification(security_user, security_event):
    return Notification.objects.create(
        user=security_user,
        category=Notification.Category.SECURITY,
        severity=Notification.Severity.INFO,
        notification_type="login",
        security_event=security_event,
    )


# TEST-977 - Supported security event types

@pytest.mark.parametrize(
    "event_type",
    SecurityEvent.EventType.values,
)
def test_supported_event_types(security_user, event_type):
    event = SecurityEvent.objects.create(
        user=security_user,
        event_type=event_type,
        outcome=SecurityEvent.Outcome.SUCCESS,
    )

    assert event.pk is not None
    assert event.event_type == event_type


# TEST-978 - Supported outcomes

@pytest.mark.parametrize(
    "outcome",
    SecurityEvent.Outcome.values,
)
def test_supported_outcomes(security_user, outcome):
    event = SecurityEvent.objects.create(
        user=security_user,
        event_type=SecurityEvent.EventType.LOGIN,
        outcome=outcome,
    )

    assert event.outcome == outcome


# TEST-979 - Invalid event types rejected by PostgreSQL

@pytest.mark.parametrize(
    "event_type",
    ["", "unknown", "LOGIN", "password"],
)
def test_invalid_event_type(security_user, event_type):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            SecurityEvent.objects.create(
                user=security_user,
                event_type=event_type,
                outcome=SecurityEvent.Outcome.SUCCESS,
            )


# TEST-980 - Invalid outcomes rejected by PostgreSQL

@pytest.mark.parametrize(
    "outcome",
    ["", "unknown", "SUCCESS", "pending"],
)
def test_invalid_outcome(security_user, outcome):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            SecurityEvent.objects.create(
                user=security_user,
                event_type=SecurityEvent.EventType.LOGIN,
                outcome=outcome,
            )


# TEST-981 - Anonymous security event

def test_anonymous_security_event():
    event = SecurityEvent.objects.create(
        event_type=SecurityEvent.EventType.LOGIN,
        outcome=SecurityEvent.Outcome.FAILURE,
    )

    assert event.user_id is None


# TEST-982 - Safe default values

def test_security_event_defaults(security_event):
    assert security_event.masked_ip == ""
    assert security_event.user_agent == ""
    assert security_event.metadata == {}
    assert timezone.is_aware(security_event.created_at)


# TEST-983 - Independent metadata dictionaries

def test_metadata_defaults_are_independent():
    first = SecurityEvent()
    second = SecurityEvent()

    first.metadata["reason"] = "expired"

    assert second.metadata == {}


# TEST-984 - Security history ordering

def test_security_event_ordering(security_user):
    now = timezone.now()

    older = SecurityEvent.objects.create(
        user=security_user,
        event_type="login",
        outcome="success",
        created_at=now - timedelta(minutes=5),
    )

    newer = SecurityEvent.objects.create(
        user=security_user,
        event_type="logout",
        outcome="success",
        created_at=now,
    )

    assert list(
        SecurityEvent.objects.filter(user=security_user)
    ) == [newer, older]


# TEST-985 - Deterministic ordering for identical dates

def test_security_event_ordering_same_date(security_user):
    now = timezone.now()

    first = SecurityEvent.objects.create(
        user=security_user,
        event_type="login",
        outcome="success",
        created_at=now,
    )

    second = SecurityEvent.objects.create(
        user=security_user,
        event_type="logout",
        outcome="success",
        created_at=now,
    )

    assert list(
        SecurityEvent.objects.filter(user=security_user)
    ) == [second, first]


# TEST-986 - History retained after account deletion

def test_security_event_survives_user_deletion(
    security_user,
    security_event,
):
    security_user.delete()

    security_event.refresh_from_db()

    assert security_event.user_id is None


# TEST-987 - Supported notification categories

@pytest.mark.parametrize(
    "category",
    Notification.Category.values,
)
def test_supported_notification_categories(
    security_user,
    security_event,
    category,
):
    event = (
        security_event
        if category == Notification.Category.SECURITY
        else None
    )

    notification = Notification.objects.create(
        user=security_user,
        category=category,
        notification_type="test_notification",
        security_event=event,
    )

    assert notification.category == category


# TEST-988 - Supported severity levels

@pytest.mark.parametrize(
    "severity",
    Notification.Severity.values,
)
def test_supported_notification_severities(
    security_user,
    severity,
):
    notification = Notification.objects.create(
        user=security_user,
        category=Notification.Category.SYSTEM,
        severity=severity,
        notification_type="test_notification",
    )

    assert notification.severity == severity


# TEST-989 - Invalid notification categories

@pytest.mark.parametrize(
    "category",
    ["", "unknown", "SECURITY"],
)
def test_invalid_notification_category(
    security_user,
    category,
):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Notification.objects.create(
                user=security_user,
                category=category,
                notification_type="test_notification",
            )


# TEST-990 - Invalid notification severities

@pytest.mark.parametrize(
    "severity",
    ["", "unknown", "danger", "WARNING"],
)
def test_invalid_notification_severity(
    security_user,
    severity,
):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Notification.objects.create(
                user=security_user,
                category=Notification.Category.SYSTEM,
                severity=severity,
                notification_type="test_notification",
            )


# TEST-991 - Valid notification identifiers

@pytest.mark.parametrize(
    "notification_type",
    [
        "a",
        "login",
        "stock_low",
        "security_alert_2",
        "a" * 64,
    ],
)
def test_valid_notification_type(
    security_user,
    notification_type,
):
    notification = Notification.objects.create(
        user=security_user,
        category=Notification.Category.SYSTEM,
        notification_type=notification_type,
    )

    assert notification.notification_type == notification_type


# TEST-992 - Invalid notification identifiers

@pytest.mark.parametrize(
    "notification_type",
    [
        "",
        "LOGIN",
        "2login",
        "_login",
        "login-alert",
        "login alert",
        "login.alert",
        "login/alert",
    ],
)
def test_invalid_notification_type(
    security_user,
    notification_type,
):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Notification.objects.create(
                user=security_user,
                category=Notification.Category.SYSTEM,
                notification_type=notification_type,
            )


# TEST-993 - Security notification requires an event

def test_security_notification_requires_event(security_user):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Notification.objects.create(
                user=security_user,
                category=Notification.Category.SECURITY,
                notification_type="login",
            )


# TEST-994 - Other categories cannot reference security events

@pytest.mark.parametrize(
    "category",
    [
        Notification.Category.ACCOUNT,
        Notification.Category.STOCK,
        Notification.Category.COLLABORATION,
        Notification.Category.SYSTEM,
    ],
)
def test_non_security_notification_rejects_event(
    security_user,
    security_event,
    category,
):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Notification.objects.create(
                user=security_user,
                category=category,
                notification_type="test_notification",
                security_event=security_event,
            )


# TEST-995 - One notification per security event

def test_duplicate_security_notification_rejected(
    security_user,
    security_event,
    notification,
):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Notification.objects.create(
                user=security_user,
                category=Notification.Category.SECURITY,
                notification_type="login",
                security_event=security_event,
            )


# TEST-996 - Notifications unread by default

def test_notification_unread_by_default(notification):
    assert notification.read_at is None
    assert notification.is_read is False


# TEST-997 - Read status property

def test_notification_read_property(notification):
    notification.read_at = timezone.now()
    notification.save(update_fields=["read_at"])

    notification.refresh_from_db()

    assert notification.is_read is True


# TEST-998 - Read date cannot precede creation

def test_notification_invalid_read_date(notification):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Notification.objects.filter(
                pk=notification.pk,
            ).update(
                read_at=(
                    notification.created_at
                    - timedelta(seconds=1)
                ),
            )


# TEST-999 - Read date can equal creation date

def test_notification_read_at_creation(notification):
    notification.read_at = notification.created_at
    notification.save(update_fields=["read_at"])

    notification.refresh_from_db()

    assert notification.is_read is True


# TEST-1000 - Cascade deletion of linked notification

def test_event_deletion_removes_notification(
    security_event,
    notification,
):
    notification_id = notification.pk

    security_event.delete()

    assert not Notification.objects.filter(
        pk=notification_id,
    ).exists()


# TEST-1001 - Notification removed after user deletion

def test_user_deletion_removes_notification(
    security_user,
    notification,
):
    notification_id = notification.pk

    security_user.delete()

    assert not Notification.objects.filter(
        pk=notification_id,
    ).exists()


# TEST-1002 - Default notification severity

def test_notification_default_severity(security_user):
    notification = Notification.objects.create(
        user=security_user,
        category=Notification.Category.SYSTEM,
        notification_type="test_notification",
    )

    assert notification.severity == Notification.Severity.INFO


# TEST-1003 - Notification ordering

def test_notification_ordering(security_user):
    now = timezone.now()

    older = Notification.objects.create(
        user=security_user,
        category=Notification.Category.SYSTEM,
        notification_type="older",
        created_at=now - timedelta(minutes=5),
    )

    newer = Notification.objects.create(
        user=security_user,
        category=Notification.Category.SYSTEM,
        notification_type="newer",
        created_at=now,
    )

    assert list(
        Notification.objects.filter(user=security_user)
    ) == [newer, older]


# TEST-1004 - Deterministic notification ordering

def test_notification_ordering_same_date(security_user):
    now = timezone.now()

    first = Notification.objects.create(
        user=security_user,
        category=Notification.Category.SYSTEM,
        notification_type="first",
        created_at=now,
    )

    second = Notification.objects.create(
        user=security_user,
        category=Notification.Category.SYSTEM,
        notification_type="second",
        created_at=now,
    )

    assert list(
        Notification.objects.filter(user=security_user)
    ) == [second, first]


# TEST-1005 - Restricted default model permissions

@pytest.mark.parametrize(
    "model",
    [SecurityEvent, Notification],
)
def test_restricted_default_permissions(model):
    assert model._meta.default_permissions == ("view",)
