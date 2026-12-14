from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .session_models import UserSession
from .session_security import (
    hash_session_key,
    revoke_all_sessions,
    revoke_other_sessions,
)


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="HttpGuardian",
        email="httpguardian@example.com",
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
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:dashboard")

    return UserSession.objects.get(
        session_key_hash=hash_session_key(
            client.session.session_key
        )
    )


def assert_dashboard_denied(client):
    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")


# TEST-535
def test_http_login_creates_session_registry(client, user):
    session = sign_in(client, user)

    assert session.user == user
    assert session.revoked_at is None


# TEST-536
def test_standard_http_session_duration(client, user):
    session = sign_in(client, user)

    assert session.remember_me is False

    assert (
        session.absolute_expires_at - session.created_at
        == timedelta(days=7)
    )


# TEST-537
def test_remembered_http_session_duration(client, user):
    session = sign_in(
        client,
        user,
        remember_me=True,
    )

    assert session.remember_me is True

    assert (
        session.absolute_expires_at - session.created_at
        == timedelta(days=30)
    )


# TEST-538
def test_privileged_http_session_rejects_remember_me(
    client,
    user,
):
    user.is_staff = True
    user.save(update_fields=["is_staff"])

    session = sign_in(
        client,
        user,
        remember_me=True,
    )

    assert session.remember_me is False

    assert (
        session.absolute_expires_at - session.created_at
        == timedelta(hours=12)
    )


# TEST-539
def test_valid_session_can_access_dashboard(client, user):
    sign_in(client, user)

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 200


# TEST-540
def test_http_request_updates_session_activity(client, user):
    session = sign_in(client, user)

    previous_activity = session.last_activity_at

    client.get(reverse("accounts:dashboard"))

    session.refresh_from_db()

    assert session.last_activity_at > previous_activity


# TEST-541
def test_http_logout_revokes_session(client, user):
    session = sign_in(client, user)

    client.post(reverse("accounts:logout"))

    session.refresh_from_db()

    assert session.revoked_at is not None

    assert_dashboard_denied(client)


# TEST-542
def test_remotely_revoked_session_is_denied(client, user):
    sign_in(client, user)

    assert revoke_all_sessions(user=user) == 1

    assert_dashboard_denied(client)

    assert "_auth_user_id" not in client.session


# TEST-543
def test_missing_registry_session_is_denied(client, user):
    session = sign_in(client, user)

    session.delete()

    assert_dashboard_denied(client)


# TEST-544
def test_standard_idle_expiration_http(client, user):
    session = sign_in(client, user)

    now = timezone.now()

    UserSession.objects.filter(pk=session.pk).update(
        created_at=now - timedelta(days=2),
        last_activity_at=now - timedelta(hours=25),
        absolute_expires_at=now + timedelta(days=5),
    )

    assert_dashboard_denied(client)


# TEST-545
def test_absolute_expiration_http(client, user):
    session = sign_in(client, user)

    now = timezone.now()

    UserSession.objects.filter(pk=session.pk).update(
        created_at=now - timedelta(days=8),
        last_activity_at=now - timedelta(minutes=1),
        absolute_expires_at=now - timedelta(days=1),
    )

    assert_dashboard_denied(client)


# TEST-546
def test_remembered_idle_expiration_http(client, user):
    session = sign_in(
        client,
        user,
        remember_me=True,
    )

    now = timezone.now()

    UserSession.objects.filter(pk=session.pk).update(
        created_at=now - timedelta(days=9),
        last_activity_at=now - timedelta(days=8),
        absolute_expires_at=now + timedelta(days=21),
    )

    assert_dashboard_denied(client)


# TEST-547
def test_privileged_idle_expiration_http(client, user):
    user.is_staff = True
    user.save(update_fields=["is_staff"])

    session = sign_in(client, user)

    now = timezone.now()

    UserSession.objects.filter(pk=session.pk).update(
        created_at=now - timedelta(hours=1),
        last_activity_at=now - timedelta(minutes=31),
        absolute_expires_at=now + timedelta(hours=11),
    )

    assert_dashboard_denied(client)


# TEST-548
def test_multiple_browser_sessions_are_independent(user):
    first_browser = Client()
    second_browser = Client()

    first_session = sign_in(first_browser, user)
    second_session = sign_in(second_browser, user)

    assert first_session.pk != second_session.pk

    assert first_browser.get(
        reverse("accounts:dashboard")
    ).status_code == 200

    assert second_browser.get(
        reverse("accounts:dashboard")
    ).status_code == 200


# TEST-549
def test_remote_logout_preserves_current_browser(user):
    first_browser = Client()
    second_browser = Client()

    sign_in(first_browser, user)
    sign_in(second_browser, user)

    assert revoke_other_sessions(
        user=user,
        current_session_key=first_browser.session.session_key,
    ) == 1

    assert first_browser.get(
        reverse("accounts:dashboard")
    ).status_code == 200

    assert_dashboard_denied(second_browser)


# TEST-550
def test_logout_does_not_disconnect_other_browser(user):
    first_browser = Client()
    second_browser = Client()

    sign_in(first_browser, user)
    sign_in(second_browser, user)

    first_browser.post(reverse("accounts:logout"))

    assert_dashboard_denied(first_browser)

    assert second_browser.get(
        reverse("accounts:dashboard")
    ).status_code == 200
