from datetime import timedelta

import pytest

from django.contrib.auth import authenticate, get_user_model
from django.test import Client, RequestFactory
from django.urls import reverse
from django.utils import timezone

from .login_ip_security import register_ip_attempt
from .notification_models import Notification
from .security_event_models import SecurityEvent
from .session_models import UserSession
from .session_security import (
    hash_session_key,
    revoke_all_sessions,
)


pytestmark = pytest.mark.django_db

User = get_user_model()

EventType = SecurityEvent.EventType
Outcome = SecurityEvent.Outcome

PASSWORD = "the forge awakens beneath distant stars"
IP = "192.0.2.42"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="SentinelGuardian",
        email="guardian@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def other_user():
    return User.objects.create_user(
        username="SentinelOther",
        email="other@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


def sign_in(client, user, remember_me=False):
    data = {
        "username": user.username,
        "password": PASSWORD,
    }

    if remember_me:
        data["remember_me"] = "on"

    response = client.post(
        reverse("accounts:login"),
        data,
        REMOTE_ADDR=IP,
        HTTP_USER_AGENT="Sentinel Test Browser",
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:dashboard")

    return UserSession.objects.get(
        session_key_hash=hash_session_key(
            client.session.session_key
        )
    )


def get_events(user, event_type, outcome=None):
    events = SecurityEvent.objects.filter(
        user=user,
        event_type=event_type,
    )

    if outcome is not None:
        events = events.filter(outcome=outcome)

    return events


# TEST-1031 - Successful HTTP login audit

def test_successful_login_event(client, user):
    sign_in(client, user)

    event = get_events(
        user,
        EventType.LOGIN,
        Outcome.SUCCESS,
    ).get()

    assert event.masked_ip == "192.0.2.0/24"
    assert event.user_agent == "Sentinel Test Browser"
    assert event.metadata == {"remember_me": False}


# TEST-1032 - Remember me audit

@pytest.mark.parametrize("remember_me", [True, False])
def test_remember_me_audit(client, user, remember_me):
    sign_in(client, user, remember_me)

    event = get_events(
        user,
        EventType.LOGIN,
        Outcome.SUCCESS,
    ).get()

    assert event.metadata["remember_me"] is remember_me


# TEST-1033 - Password validation alone is not a login

def test_authentication_without_session(user):
    assert authenticate(
        username=user.username,
        password=PASSWORD,
    ) == user

    assert not get_events(
        user,
        EventType.LOGIN,
        Outcome.SUCCESS,
    ).exists()


# TEST-1034 - Failed login audit

def test_failed_login_event(client, user):
    response = client.post(
        reverse("accounts:login"),
        {
            "username": user.username,
            "password": "incorrect password",
        },
        REMOTE_ADDR=IP,
    )

    assert response.status_code == 200

    event = get_events(
        user,
        EventType.LOGIN,
        Outcome.FAILURE,
    ).get()

    assert event.metadata["reason"] == "invalid_credentials"
    assert event.metadata["method"] == "password"
    assert event.masked_ip == "192.0.2.0/24"

    assert not get_events(
        user,
        EventType.LOGIN,
        Outcome.SUCCESS,
    ).exists()


# TEST-1035 - Unknown account audit

def test_unknown_account_event(client):
    client.post(
        reverse("accounts:login"),
        {
            "username": "UnknownSentinel",
            "password": PASSWORD,
        },
        REMOTE_ADDR=IP,
    )

    event = SecurityEvent.objects.get(
        event_type=EventType.LOGIN,
        outcome=Outcome.FAILURE,
    )

    assert event.user_id is None
    assert event.metadata["reason"] == "invalid_credentials"
    assert "UnknownSentinel" not in str(event.metadata)


# TEST-1036 - Inactive account audit

def test_inactive_account_event(user):
    user.is_active = False
    user.save(update_fields=["is_active"])

    assert authenticate(
        username=user.username,
        password=PASSWORD,
    ) is None

    event = get_events(
        user,
        EventType.LOGIN,
        Outcome.FAILURE,
    ).get()

    assert event.metadata["reason"] == "account_inactive"


# TEST-1037 - Unverified account audit

def test_unverified_account_event(user):
    user.email_verified_at = None
    user.save(update_fields=["email_verified_at"])

    assert authenticate(
        username=user.username,
        password=PASSWORD,
    ) is None

    event = get_events(
        user,
        EventType.LOGIN,
        Outcome.FAILURE,
    ).get()

    assert event.metadata["reason"] == "email_unverified"


# TEST-1038 - Locked account audit

def test_locked_account_event(user):
    for _ in range(5):
        assert authenticate(
            username=user.username,
            password="incorrect password",
        ) is None

    assert authenticate(
        username=user.username,
        password=PASSWORD,
    ) is None

    event = get_events(
        user,
        EventType.LOGIN,
        Outcome.BLOCKED,
    ).get()

    assert event.metadata["reason"] == "account_locked"

    assert get_events(
        user,
        EventType.LOGIN,
        Outcome.FAILURE,
    ).count() == 5

    assert not get_events(
        user,
        EventType.LOGIN,
        Outcome.SUCCESS,
    ).exists()


# TEST-1039 - Locked account notification

def test_locked_account_notification(user):
    for _ in range(5):
        authenticate(
            username=user.username,
            password="incorrect password",
        )

    authenticate(
        username=user.username,
        password=PASSWORD,
    )

    notification = Notification.objects.get(
        user=user,
        notification_type="login",
    )

    assert notification.severity == "warning"
    assert notification.security_event.outcome == "blocked"


# TEST-1040 - IP rate limiting audit

def test_ip_block_event(user):
    for _ in range(50):
        assert register_ip_attempt(IP) is True

    request = RequestFactory().post(
        "/accounts/login/",
        REMOTE_ADDR=IP,
    )

    assert authenticate(
        request=request,
        username=user.username,
        password=PASSWORD,
    ) is None

    event = SecurityEvent.objects.get(
        event_type=EventType.LOGIN,
        outcome=Outcome.BLOCKED,
    )

    assert event.user_id is None
    assert event.metadata["reason"] == "ip_locked"
    assert event.masked_ip == "192.0.2.0/24"


# TEST-1041 - Invalid source IP audit

def test_invalid_ip_event(user):
    request = RequestFactory().post(
        "/accounts/login/",
        REMOTE_ADDR="invalid",
    )

    assert authenticate(
        request=request,
        username=user.username,
        password=PASSWORD,
    ) is None

    event = SecurityEvent.objects.get(
        event_type=EventType.LOGIN,
        outcome=Outcome.BLOCKED,
    )

    assert event.user_id is None
    assert event.masked_ip == ""
    assert event.metadata["reason"] == "security_policy"


# TEST-1042 - Voluntary logout audit

def test_voluntary_logout_event(client, user):
    sign_in(client, user)

    response = client.post(
        reverse("accounts:logout")
    )

    assert response.status_code == 302

    event = get_events(
        user,
        EventType.LOGOUT,
        Outcome.SUCCESS,
    ).get()

    assert event.metadata["reason"] == "user_requested"


# TEST-1043 - GET logout must not create an event

def test_get_logout_creates_no_event(client, user):
    sign_in(client, user)

    response = client.get(
        reverse("accounts:logout")
    )

    assert response.status_code == 405

    assert not get_events(
        user,
        EventType.LOGOUT,
    ).exists()


# TEST-1044 - Anonymous logout creates no event

def test_anonymous_logout(client):
    client.post(reverse("accounts:logout"))

    assert not SecurityEvent.objects.filter(
        event_type=EventType.LOGOUT,
    ).exists()


# TEST-1045 - Forced revocation audit

def test_forced_revocation_event(client, user):
    sign_in(client, user)

    assert revoke_all_sessions(user=user) == 1

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 302

    event = get_events(
        user,
        EventType.SESSION_REVOKED,
        Outcome.SUCCESS,
    ).get()

    assert event.metadata["reason"] == "revoked"

    assert not get_events(
        user,
        EventType.LOGOUT,
    ).exists()


# TEST-1046 - Missing session registry audit

def test_missing_session_event(client, user):
    session = sign_in(client, user)
    session.delete()

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 302

    event = get_events(
        user,
        EventType.SESSION_REVOKED,
        Outcome.SUCCESS,
    ).get()

    assert event.metadata["reason"] == "invalid_session"


# TEST-1047 - Session expiration audit

@pytest.mark.parametrize(
    "expiration_type",
    ["idle", "absolute"],
)
def test_session_expiration_event(
    client,
    user,
    expiration_type,
):
    session = sign_in(client, user)
    now = timezone.now()

    if expiration_type == "idle":
        values = {
            "created_at": now - timedelta(days=2),
            "last_activity_at": now - timedelta(hours=25),
            "absolute_expires_at": now + timedelta(days=5),
        }

    else:
        values = {
            "created_at": now - timedelta(days=8),
            "last_activity_at": now - timedelta(minutes=1),
            "absolute_expires_at": now - timedelta(days=1),
        }

    UserSession.objects.filter(
        pk=session.pk,
    ).update(**values)

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 302

    event = get_events(
        user,
        EventType.SESSION_EXPIRED,
        Outcome.SUCCESS,
    ).get()

    assert event.metadata["reason"] == "expired"

    assert not get_events(
        user,
        EventType.LOGOUT,
    ).exists()


# TEST-1048 - Voluntary remote revocation audit

def test_remote_device_revocation_event(client, user):
    sign_in(client, user)

    target = sign_in(Client(), user)

    response = client.post(
        reverse(
            "accounts:disconnect_device",
            args=[target.pk],
        )
    )

    assert response.status_code == 302

    event = get_events(
        user,
        EventType.SESSION_REVOKED,
        Outcome.SUCCESS,
    ).get()

    assert event.metadata == {
        "reason": "user_requested",
        "count": 1,
    }


# TEST-1049 - Current session revocation rejected

def test_current_session_revocation_failure(client, user):
    session = sign_in(client, user)

    client.post(
        reverse(
            "accounts:disconnect_device",
            args=[session.pk],
        )
    )

    event = get_events(
        user,
        EventType.SESSION_REVOKED,
        Outcome.FAILURE,
    ).get()

    assert event.metadata["reason"] == "invalid_session"

    session.refresh_from_db()

    assert session.revoked_at is None


# TEST-1050 - Cross-account revocation audit isolation

def test_foreign_session_revocation_event(
    client,
    user,
    other_user,
):
    sign_in(client, user)

    target = sign_in(Client(), other_user)

    client.post(
        reverse(
            "accounts:disconnect_device",
            args=[target.pk],
        )
    )

    assert get_events(
        user,
        EventType.SESSION_REVOKED,
        Outcome.FAILURE,
    ).count() == 1

    assert not get_events(
        other_user,
        EventType.SESSION_REVOKED,
    ).exists()

    target.refresh_from_db()

    assert target.revoked_at is None


# TEST-1051 - Multiple session revocation audit

def test_multiple_session_revocation_event(client, user):
    current = sign_in(client, user)
    sign_in(Client(), user)
    sign_in(Client(), user)

    response = client.post(
        reverse("accounts:disconnect_other_devices")
    )

    assert response.status_code == 302

    event = get_events(
        user,
        EventType.SESSIONS_REVOKED,
        Outcome.SUCCESS,
    ).get()

    assert event.metadata == {
        "reason": "user_requested",
        "count": 2,
    }

    current.refresh_from_db()

    assert current.revoked_at is None


# TEST-1052 - No false bulk revocation event

def test_empty_bulk_revocation(client, user):
    sign_in(client, user)

    client.post(
        reverse("accounts:disconnect_other_devices")
    )

    assert not get_events(
        user,
        EventType.SESSIONS_REVOKED,
    ).exists()


# TEST-1053 - CSRF rejection creates no revocation event

def test_csrf_rejection_creates_no_event(user):
    browser = Client(enforce_csrf_checks=True)

    browser.force_login(user)

    target = sign_in(Client(), user)

    response = browser.post(
        reverse(
            "accounts:disconnect_device",
            args=[target.pk],
        )
    )

    assert response.status_code == 403

    assert not get_events(
        user,
        EventType.SESSION_REVOKED,
    ).exists()


# TEST-1054 - Session secrets excluded from audit

def test_session_secrets_not_recorded(client, user):
    session = sign_in(client, user)

    event = get_events(
        user,
        EventType.LOGIN,
        Outcome.SUCCESS,
    ).get()

    stored = str({
        "metadata": event.metadata,
        "masked_ip": event.masked_ip,
        "user_agent": event.user_agent,
    })

    assert PASSWORD not in stored
    assert client.session.session_key not in stored
    assert session.session_key_hash not in stored
    assert session.ip_hash not in stored
    assert IP not in stored


# TEST-1055 - Normal activity creates no extra login event

def test_dashboard_creates_no_extra_login_event(client, user):
    sign_in(client, user)

    for _ in range(3):
        response = client.get(
            reverse("accounts:dashboard")
        )

        assert response.status_code == 200

    assert get_events(
        user,
        EventType.LOGIN,
        Outcome.SUCCESS,
    ).count() == 1


# TEST-1056 - Anonymous navigation creates no security event

def test_anonymous_navigation(client):
    client.get(reverse("accounts:login"))

    assert SecurityEvent.objects.count() == 0
