from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .session_models import UserSession
from .session_native import rotate_current_session
from .session_security import hash_session_key


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="NativeCustodes",
        email="native@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def connected(client, user):
    response = client.post(
        reverse("accounts:login"),
        {
            "username": user.username,
            "password": PASSWORD,
            "remember_me": "on",
        },
    )

    assert response.status_code == 302

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 200

    request = response.wsgi_request

    session = UserSession.objects.get(
        session_key_hash=hash_session_key(
            request.session.session_key
        )
    )

    return request, session


# TEST-612
def test_native_rotation_succeeds(connected):
    request, _ = connected

    assert rotate_current_session(request)


# TEST-613
def test_native_session_key_changes(connected):
    request, _ = connected

    old_key = request.session.session_key

    assert rotate_current_session(request)

    assert request.session.session_key != old_key


# TEST-614
def test_old_native_session_is_deleted(connected):
    request, _ = connected

    old_key = request.session.session_key

    assert rotate_current_session(request)

    assert not Session.objects.filter(
        session_key=old_key
    ).exists()


# TEST-615
def test_new_native_session_exists(connected):
    request, _ = connected

    assert rotate_current_session(request)

    assert Session.objects.filter(
        session_key=request.session.session_key
    ).exists()


# TEST-616
def test_registry_matches_new_native_key(connected):
    request, session = connected

    assert rotate_current_session(request)

    session.refresh_from_db()

    assert session.session_key_hash == hash_session_key(
        request.session.session_key
    )


# TEST-617
def test_native_rotation_preserves_user(connected):
    request, session = connected

    assert rotate_current_session(request)

    assert request.user.is_authenticated

    assert request.user.pk == session.user_id


# TEST-618
def test_native_rotation_preserves_authentication_data(
    connected,
):
    request, _ = connected

    original_user_id = request.session["_auth_user_id"]

    assert rotate_current_session(request)

    assert (
        request.session["_auth_user_id"]
        == original_user_id
    )


# TEST-619
def test_native_rotation_preserves_creation_date(
    connected,
):
    request, session = connected

    original_date = session.created_at

    assert rotate_current_session(request)

    session.refresh_from_db()

    assert session.created_at == original_date


# TEST-620
def test_native_rotation_preserves_absolute_expiration(
    connected,
):
    request, session = connected

    original_expiration = session.absolute_expires_at

    assert rotate_current_session(request)

    session.refresh_from_db()

    assert (
        session.absolute_expires_at
        == original_expiration
    )


# TEST-621
def test_native_rotation_preserves_remember_me(
    connected,
):
    request, session = connected

    assert rotate_current_session(request)

    session.refresh_from_db()

    assert session.remember_me is True


# TEST-622
def test_native_rotation_creates_no_duplicate(
    connected,
):
    request, session = connected

    assert rotate_current_session(request)

    assert UserSession.objects.filter(
        user_id=session.user_id
    ).count() == 1


# TEST-623
def test_anonymous_native_rotation_rejected(client):
    response = client.get(
        reverse("accounts:login")
    )

    assert not rotate_current_session(
        response.wsgi_request
    )


# TEST-624
def test_missing_registry_forces_logout(connected):
    request, session = connected

    session.delete()

    assert not rotate_current_session(request)

    assert not request.user.is_authenticated


# TEST-625
def test_revoked_registry_forces_logout(connected):
    request, session = connected

    session.revoked_at = timezone.now()
    session.save(update_fields=["revoked_at"])

    assert not rotate_current_session(request)

    assert not request.user.is_authenticated


# TEST-626
def test_failed_registry_rotation_forces_logout(
    connected,
):
    request, session = connected

    with patch(
        "apps.accounts.session_native.rotate_registered_session",
        return_value=False,
    ):
        assert not rotate_current_session(request)

    session.refresh_from_db()

    assert session.revoked_at is not None
    assert not request.user.is_authenticated


# TEST-627
def test_old_cookie_rejected_after_rotation(
    connected,
    settings,
):
    request, _ = connected

    old_key = request.session.session_key

    assert rotate_current_session(request)

    browser = Client()

    browser.cookies[
        settings.SESSION_COOKIE_NAME
    ] = old_key

    response = browser.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")


# TEST-628
def test_new_cookie_accepted_after_rotation(
    connected,
    settings,
):
    request, _ = connected

    assert rotate_current_session(request)

    request.session.save()

    browser = Client()

    browser.cookies[
        settings.SESSION_COOKIE_NAME
    ] = request.session.session_key

    response = browser.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 200


# TEST-629
def test_successive_native_rotations(connected):
    request, session = connected

    first_key = request.session.session_key

    assert rotate_current_session(request)

    second_key = request.session.session_key

    assert rotate_current_session(request)

    third_key = request.session.session_key

    assert len({
        first_key,
        second_key,
        third_key,
    }) == 3

    session.refresh_from_db()

    assert session.session_key_hash == hash_session_key(
        third_key
    )
