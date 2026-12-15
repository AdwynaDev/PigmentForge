from unittest.mock import patch

import pytest

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory
from django.utils import timezone

from .notification_models import Notification
from .security_event_models import SecurityEvent
from .security_events import (
    mask_ip,
    sanitize_user_agent,
    sanitize_metadata,
    record_security_event,
)


User = get_user_model()


@pytest.fixture
def security_user(db):
    return User.objects.create_user(
        username="SentinelPrivacy",
        email="privacy@example.com",
        password="Sentinel-Privacy-Password-2026!",
        is_active=True,
        email_verified_at=timezone.now(),
    )


# TEST-1006 - IPv4 masking

@pytest.mark.parametrize(
    "address, expected",
    [
        ("192.168.1.157", "192.168.1.0/24"),
        ("127.0.0.1", "127.0.0.0/24"),
        ("10.0.42.255", "10.0.42.0/24"),
        ("8.8.8.8", "8.8.8.0/24"),
        ("0.0.0.0", "0.0.0.0/24"),
        ("255.255.255.255", "255.255.255.0/24"),
        (" 192.168.1.42 ", "192.168.1.0/24"),
    ],
)
def test_ipv4_masking(address, expected):
    assert mask_ip(address) == expected


# TEST-1007 - IPv6 masking

@pytest.mark.parametrize(
    "address, expected",
    [
        (
            "2001:db8:abcd:1234::42",
            "2001:db8:abcd::/48",
        ),
        ("::1", "::/48"),
        ("::", "::/48"),
        ("fe80::1234", "fe80::/48"),
        (
            "2001:db8:ffff:ffff::1",
            "2001:db8:ffff::/48",
        ),
    ],
)
def test_ipv6_masking(address, expected):
    assert mask_ip(address) == expected


# TEST-1008 - IPv4-mapped IPv6

def test_ipv4_mapped_ipv6():
    assert mask_ip(
        "::ffff:192.168.1.42"
    ) == "192.168.1.0/24"


# TEST-1009 - Invalid IP addresses

@pytest.mark.parametrize(
    "address",
    [
        None,
        "",
        " ",
        "unknown",
        "999.999.999.999",
        "192.168.1.1/24",
        "192.168.1.1:8080",
        "fe80::1%eth0",
        "localhost",
        123,
        [],
        {},
    ],
)
def test_invalid_ip(address):
    assert mask_ip(address) == ""


# TEST-1010 - User agent sanitization

@pytest.mark.parametrize(
    "value, expected",
    [
        ("Firefox", "Firefox"),
        ("Mozilla\x00Firefox", "MozillaFirefox"),
        ("Firefox\nBrowser", "FirefoxBrowser"),
        ("Firefox\rBrowser", "FirefoxBrowser"),
        ("Firefox\tBrowser", "FirefoxBrowser"),
        ("Firefox\x1bBrowser", "FirefoxBrowser"),
        ("", ""),
        (None, ""),
        (123, ""),
        ([], ""),
    ],
)
def test_user_agent_sanitization(value, expected):
    assert sanitize_user_agent(value) == expected


# TEST-1011 - User agent maximum length

def test_user_agent_maximum_length():
    assert sanitize_user_agent("A" * 1000) == "A" * 512


# TEST-1012 - Empty metadata

@pytest.mark.parametrize("value", [None, {}])
def test_empty_metadata(value):
    assert sanitize_metadata(value) == {}


# TEST-1013 - Valid metadata

@pytest.mark.parametrize(
    "metadata",
    [
        {"reason": "invalid_credentials"},
        {"reason": "account_locked"},
        {"reason": "ip_locked"},
        {"reason": "expired"},
        {"reason": "user_requested"},
        {"method": "password"},
        {"method": "email_otp"},
        {"method": "recovery_code"},
        {"purpose": "login"},
        {"purpose": "enable"},
        {"purpose": "disable"},
        {"purpose": "reauth"},
        {"action": "change_password"},
        {"action": "change_email"},
        {"action": "change_username"},
        {"action": "export_data"},
        {"action": "deactivate_account"},
        {"action": "delete_account"},
        {"action": "regenerate_recovery_codes"},
        {"count": 0},
        {"count": 1},
        {"count": 1000000},
        {"remember_me": True},
        {"remember_me": False},
    ],
)
def test_valid_metadata(metadata):
    assert sanitize_metadata(metadata) == metadata


# TEST-1014 - Forbidden sensitive metadata

@pytest.mark.parametrize(
    "key",
    [
        "password",
        "current_password",
        "new_password",
        "email",
        "old_email",
        "new_email",
        "username",
        "token",
        "raw_token",
        "otp",
        "code",
        "recovery_code",
        "session_key",
        "session_hash",
        "secret",
        "ip_address",
        "authorization",
        "cookie",
    ],
)
def test_forbidden_metadata(key):
    with pytest.raises(ValueError):
        sanitize_metadata({
            key: "SensitiveTestValue",
        })


# TEST-1015 - Invalid metadata values

@pytest.mark.parametrize(
    "metadata",
    [
        {"reason": "unknown"},
        {"reason": None},
        {"reason": []},
        {"method": "unknown"},
        {"method": 123},
        {"action": "unknown"},
        {"purpose": "unknown"},
        {"count": -1},
        {"count": 1000001},
        {"count": True},
        {"count": 1.5},
        {"count": "1"},
        {"remember_me": 1},
        {"remember_me": "true"},
        {"remember_me": None},
    ],
)
def test_invalid_metadata_values(metadata):
    with pytest.raises(ValueError):
        sanitize_metadata(metadata)


# TEST-1016 - Invalid metadata containers

@pytest.mark.parametrize(
    "metadata",
    ["password", [], 123, True, 1.5],
)
def test_invalid_metadata_container(metadata):
    with pytest.raises(ValueError):
        sanitize_metadata(metadata)


# TEST-1017 - Metadata copied independently

def test_metadata_is_copied():
    original = {
        "reason": "expired",
    }

    sanitized = sanitize_metadata(original)

    original["reason"] = "revoked"

    assert sanitized["reason"] == "expired"


# TEST-1018 - Security event persistence

def test_record_security_event(security_user):
    request = RequestFactory().get(
        "/",
        REMOTE_ADDR="192.168.1.157",
        HTTP_USER_AGENT="Firefox",
    )

    event = record_security_event(
        user=security_user,
        request=request,
        event_type=SecurityEvent.EventType.LOGIN,
        outcome=SecurityEvent.Outcome.SUCCESS,
        metadata={"remember_me": True},
    )

    event.refresh_from_db()

    assert event.user_id == security_user.pk
    assert event.masked_ip == "192.168.1.0/24"
    assert event.user_agent == "Firefox"
    assert event.metadata == {"remember_me": True}


# TEST-1019 - Anonymous event

@pytest.mark.django_db
def test_record_anonymous_event():
    event = record_security_event(
        event_type="login",
        outcome="failure",
        metadata={"reason": "invalid_credentials"},
    )

    assert event.user_id is None
    assert event.masked_ip == ""
    assert event.user_agent == ""


# TEST-1020 - Forwarded IP headers ignored

def test_forwarded_ip_is_ignored(security_user):
    request = RequestFactory().get(
        "/",
        REMOTE_ADDR="192.168.1.157",
        HTTP_X_FORWARDED_FOR="8.8.8.8",
        HTTP_X_REAL_IP="9.9.9.9",
    )

    event = record_security_event(
        user=security_user,
        request=request,
        event_type="login",
        outcome="success",
    )

    assert event.masked_ip == "192.168.1.0/24"


# TEST-1021 - Invalid event type

@pytest.mark.django_db
def test_record_invalid_event_type():
    with pytest.raises(ValueError):
        record_security_event(
            event_type="unknown",
            outcome="success",
        )

    assert SecurityEvent.objects.count() == 0


# TEST-1022 - Invalid outcome

@pytest.mark.django_db
def test_record_invalid_outcome():
    with pytest.raises(ValueError):
        record_security_event(
            event_type="login",
            outcome="unknown",
        )

    assert SecurityEvent.objects.count() == 0


# TEST-1023 - Unsaved user rejected

@pytest.mark.django_db
def test_unsaved_user_rejected():
    with pytest.raises(ValueError):
        record_security_event(
            user=User(),
            event_type="login",
            outcome="success",
        )

    assert SecurityEvent.objects.count() == 0


# TEST-1024 - AnonymousUser object rejected

@pytest.mark.django_db
def test_anonymous_user_object_rejected():
    with pytest.raises(ValueError):
        record_security_event(
            user=AnonymousUser(),
            event_type="login",
            outcome="success",
        )


# TEST-1025 - Invalid metadata prevents persistence

def test_invalid_metadata_prevents_creation(security_user):
    with pytest.raises(ValueError):
        record_security_event(
            user=security_user,
            event_type="password_changed",
            outcome="success",
            metadata={"password": "Secret"},
        )

    assert not SecurityEvent.objects.filter(
        user=security_user,
    ).exists()

    assert not Notification.objects.filter(
        user=security_user,
    ).exists()


# TEST-1026 - Automatic notification creation

def test_automatic_notification(security_user):
    event = record_security_event(
        user=security_user,
        event_type="password_changed",
        outcome="success",
    )

    notification = Notification.objects.get(
        security_event=event,
    )

    assert notification.user_id == security_user.pk
    assert notification.severity == "warning"
    assert notification.category == "security"


# TEST-1027 - Normal login generates no notification

def test_normal_login_has_no_notification(security_user):
    event = record_security_event(
        user=security_user,
        event_type="login",
        outcome="success",
    )

    assert not Notification.objects.filter(
        security_event=event,
    ).exists()


# TEST-1028 - Atomic rollback on notification failure

def test_notification_failure_rolls_back_event(security_user):
    with patch(
        "apps.accounts.security_events.create_security_notification",
        side_effect=RuntimeError("Simulated failure"),
    ):
        with pytest.raises(RuntimeError):
            record_security_event(
                user=security_user,
                event_type="password_changed",
                outcome="success",
            )

    assert not SecurityEvent.objects.filter(
        user=security_user,
    ).exists()

    assert not Notification.objects.filter(
        user=security_user,
    ).exists()


# TEST-1029 - Failed sensitive action generates no alert

def test_failed_sensitive_action(security_user):
    event = record_security_event(
        user=security_user,
        event_type="password_changed",
        outcome="failure",
    )

    assert not Notification.objects.filter(
        security_event=event,
    ).exists()


# TEST-1030 - Multiple metadata fields

def test_combined_metadata():
    metadata = {
        "method": "email_otp",
        "purpose": "login",
        "reason": "invalid_code",
        "remember_me": False,
        "count": 1,
    }

    assert sanitize_metadata(metadata) == metadata
