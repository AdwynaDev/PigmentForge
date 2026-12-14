from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_in
from django.contrib.sessions.models import Session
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
        username="LifecycleCustodes",
        email="lifecycle@example.com",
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

    return UserSession.objects.get(
        session_key_hash=hash_session_key(
            client.session.session_key
        )
    )


def get_native_session(client):
    return Session.objects.get(
        session_key=client.session.session_key
    )


# TEST-551
def test_standard_native_session_expiration(client, user):
    session = sign_in(client, user)

    assert get_native_session(client).expire_date == (
        session.last_activity_at + timedelta(hours=24)
    )


# TEST-552
def test_remembered_native_session_expiration(client, user):
    session = sign_in(
        client,
        user,
        remember_me=True,
    )

    assert get_native_session(client).expire_date == (
        session.last_activity_at + timedelta(days=7)
    )


# TEST-553
def test_privileged_native_session_expiration(client, user):
    user.is_staff = True
    user.save(update_fields=["is_staff"])

    session = sign_in(
        client,
        user,
        remember_me=True,
    )

    assert get_native_session(client).expire_date == (
        session.last_activity_at + timedelta(minutes=30)
    )


# TEST-554
def test_activity_refreshes_native_expiration(client, user):
    session = sign_in(client, user)

    previous_expiration = (
        get_native_session(client).expire_date
    )

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 200

    session.refresh_from_db()

    native_expiration = (
        get_native_session(client).expire_date
    )

    assert native_expiration > previous_expiration

    assert native_expiration == (
        session.last_activity_at + timedelta(hours=24)
    )


# TEST-555
def test_native_expiration_respects_absolute_limit(
    client,
    user,
):
    session = sign_in(client, user)

    now = timezone.now()
    deadline = now + timedelta(minutes=10)

    UserSession.objects.filter(pk=session.pk).update(
        created_at=now - timedelta(days=6),
        absolute_expires_at=deadline,
    )

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 200

    assert (
        get_native_session(client).expire_date
        == deadline
    )


# TEST-556
def test_repeated_login_signal_creates_no_duplicate(
    client,
    user,
):
    session = sign_in(client, user)

    response = client.get(
        reverse("accounts:dashboard")
    )

    user_logged_in.send(
        sender=User,
        request=response.wsgi_request,
        user=user,
    )

    assert UserSession.objects.filter(
        user=user
    ).count() == 1

    assert UserSession.objects.filter(
        pk=session.pk
    ).exists()


# TEST-557
def test_repeated_login_preserves_absolute_expiration(
    client,
    user,
):
    session = sign_in(client, user)

    previous_expiration = session.absolute_expires_at

    response = client.get(
        reverse("accounts:dashboard")
    )

    user_logged_in.send(
        sender=User,
        request=response.wsgi_request,
        user=user,
    )

    session.refresh_from_db()

    assert (
        session.absolute_expires_at
        == previous_expiration
    )


# TEST-558
def test_repeated_login_cannot_enable_remember_me(
    client,
    user,
):
    session = sign_in(client, user)

    response = client.get(
        reverse("accounts:dashboard")
    )

    request = response.wsgi_request
    request.pigmentforge_remember_me = True

    user_logged_in.send(
        sender=User,
        request=request,
        user=user,
    )

    session.refresh_from_db()

    assert session.remember_me is False


# TEST-559
def test_promotion_restricts_native_expiration(client, user):
    session = sign_in(
        client,
        user,
        remember_me=True,
    )

    user.is_staff = True
    user.save(update_fields=["is_staff"])

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 302

    assert response.url == reverse(
        "accounts:two_factor_settings"
    )

    session.refresh_from_db()

    assert get_native_session(client).expire_date == (
        session.last_activity_at + timedelta(minutes=30)
    )


# TEST-560
def test_anonymous_request_creates_no_registry(client):
    client.get(reverse("accounts:login"))

    assert UserSession.objects.count() == 0
