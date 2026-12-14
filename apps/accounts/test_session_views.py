import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .session_models import UserSession
from .session_security import hash_session_key


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="InterfaceCustodes",
        email="interface@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def other_user():
    return User.objects.create_user(
        username="OtherInterface",
        email="otherinterface@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


def sign_in(client, user):
    response = client.post(
        reverse("accounts:login"),
        {
            "username": user.username,
            "password": PASSWORD,
        },
        HTTP_USER_AGENT="PigmentForge Test Browser",
    )

    assert response.status_code == 302

    return UserSession.objects.get(
        session_key_hash=hash_session_key(
            client.session.session_key
        )
    )


# TEST-575
def test_devices_page_requires_authentication(client):
    response = client.get(
        reverse("accounts:connected_devices")
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")


# TEST-576
def test_devices_page_accessible(client, user):
    sign_in(client, user)

    response = client.get(
        reverse("accounts:connected_devices")
    )

    assert response.status_code == 200
    assert b"Connected devices" in response.content


# TEST-577
def test_current_device_is_identified(client, user):
    session = sign_in(client, user)

    response = client.get(
        reverse("accounts:connected_devices")
    )

    devices = response.context["devices"]

    assert len(devices) == 1
    assert devices[0]["id"] == session.pk
    assert devices[0]["is_current"] is True


# TEST-578
def test_multiple_devices_are_displayed(client, user):
    sign_in(client, user)
    sign_in(Client(), user)

    response = client.get(
        reverse("accounts:connected_devices")
    )

    assert len(response.context["devices"]) == 2

    assert sum(
        device["is_current"]
        for device in response.context["devices"]
    ) == 1


# TEST-579
def test_devices_page_isolates_users(
    client,
    user,
    other_user,
):
    current = sign_in(client, user)
    sign_in(Client(), other_user)

    response = client.get(
        reverse("accounts:connected_devices")
    )

    devices = response.context["devices"]

    assert len(devices) == 1
    assert devices[0]["id"] == current.pk


# TEST-580
def test_session_secrets_not_exposed(client, user):
    session = sign_in(client, user)

    raw_key = client.session.session_key

    response = client.get(
        reverse("accounts:connected_devices")
    )

    assert raw_key.encode() not in response.content

    assert (
        session.session_key_hash.encode()
        not in response.content
    )

    assert (
        session.ip_hash.encode()
        not in response.content
    )


# TEST-581
def test_disconnect_device_requires_post(client, user):
    sign_in(client, user)
    second = sign_in(Client(), user)

    response = client.get(
        reverse(
            "accounts:disconnect_device",
            args=[second.pk],
        )
    )

    assert response.status_code == 405

    second.refresh_from_db()

    assert second.revoked_at is None


# TEST-582
def test_disconnect_other_devices_requires_post(
    client,
    user,
):
    sign_in(client, user)
    second = sign_in(Client(), user)

    response = client.get(
        reverse("accounts:disconnect_other_devices")
    )

    assert response.status_code == 405

    second.refresh_from_db()

    assert second.revoked_at is None


# TEST-583
def test_disconnect_device_revokes_target(client, user):
    current = sign_in(client, user)

    second_browser = Client()
    second = sign_in(second_browser, user)

    response = client.post(
        reverse(
            "accounts:disconnect_device",
            args=[second.pk],
        )
    )

    assert response.status_code == 302

    current.refresh_from_db()
    second.refresh_from_db()

    assert current.revoked_at is None
    assert second.revoked_at is not None

    assert second_browser.get(
        reverse("accounts:dashboard")
    ).status_code == 302


# TEST-584
def test_current_device_cannot_be_revoked_here(
    client,
    user,
):
    current = sign_in(client, user)

    client.post(
        reverse(
            "accounts:disconnect_device",
            args=[current.pk],
        )
    )

    current.refresh_from_db()

    assert current.revoked_at is None


# TEST-585
def test_cannot_disconnect_other_users_device(
    client,
    user,
    other_user,
):
    sign_in(client, user)

    independent = sign_in(Client(), other_user)

    client.post(
        reverse(
            "accounts:disconnect_device",
            args=[independent.pk],
        )
    )

    independent.refresh_from_db()

    assert independent.revoked_at is None


# TEST-586
def test_disconnect_all_others_preserves_current(
    client,
    user,
):
    current = sign_in(client, user)
    second = sign_in(Client(), user)
    third = sign_in(Client(), user)

    response = client.post(
        reverse("accounts:disconnect_other_devices")
    )

    assert response.status_code == 302

    current.refresh_from_db()
    second.refresh_from_db()
    third.refresh_from_db()

    assert current.revoked_at is None
    assert second.revoked_at is not None
    assert third.revoked_at is not None


# TEST-587
def test_disconnect_device_requires_csrf(user):
    browser = Client(enforce_csrf_checks=True)

    browser.force_login(user)

    second = sign_in(Client(), user)

    response = browser.post(
        reverse(
            "accounts:disconnect_device",
            args=[second.pk],
        )
    )

    assert response.status_code == 403

    second.refresh_from_db()

    assert second.revoked_at is None


# TEST-588
def test_disconnect_all_others_requires_csrf(user):
    browser = Client(enforce_csrf_checks=True)

    browser.force_login(user)

    second = sign_in(Client(), user)

    response = browser.post(
        reverse("accounts:disconnect_other_devices")
    )

    assert response.status_code == 403

    second.refresh_from_db()

    assert second.revoked_at is None


# TEST-589
def test_revoked_device_disappears_from_list(client, user):
    current = sign_in(client, user)
    second = sign_in(Client(), user)

    client.post(
        reverse(
            "accounts:disconnect_device",
            args=[second.pk],
        )
    )

    response = client.get(
        reverse("accounts:connected_devices")
    )

    devices = response.context["devices"]

    assert len(devices) == 1
    assert devices[0]["id"] == current.pk
