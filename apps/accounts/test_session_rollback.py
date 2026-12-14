from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.db import IntegrityError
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
        username="RollbackCustodes",
        email="rollback@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def connected(client, user):
    client.force_login(user)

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


# TEST-630
@pytest.mark.parametrize(
    "failure",
    ["rejected", "database_error"],
)
def test_failed_rotation_removes_old_native_session(
    connected,
    failure,
):
    request, _ = connected

    old_key = request.session.session_key

    with patch(
        "apps.accounts.session_native.rotate_registered_session"
    ) as rotation:
        if failure == "rejected":
            rotation.return_value = False
        else:
            rotation.side_effect = IntegrityError(
                "Simulated rotation failure"
            )

        assert not rotate_current_session(request)

    assert not Session.objects.filter(
        session_key=old_key
    ).exists()


# TEST-631
def test_failed_rotation_removes_new_native_session(
    connected,
):
    request, _ = connected

    generated_keys = []

    def reject_rotation(**kwargs):
        generated_keys.append(
            kwargs["new_session_key"]
        )
        return False

    with patch(
        "apps.accounts.session_native.rotate_registered_session",
        side_effect=reject_rotation,
    ):
        assert not rotate_current_session(request)

    assert len(generated_keys) == 1

    assert not Session.objects.filter(
        session_key=generated_keys[0]
    ).exists()


# TEST-632
def test_failed_rotation_rejects_old_cookie(
    connected,
    settings,
):
    request, _ = connected

    old_key = request.session.session_key

    with patch(
        "apps.accounts.session_native.rotate_registered_session",
        return_value=False,
    ):
        assert not rotate_current_session(request)

    browser = Client()

    browser.cookies[
        settings.SESSION_COOKIE_NAME
    ] = old_key

    response = browser.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")


# TEST-633
def test_failed_rotation_preserves_revoked_registry(
    connected,
):
    request, session = connected

    original_hash = session.session_key_hash

    with patch(
        "apps.accounts.session_native.rotate_registered_session",
        return_value=False,
    ):
        assert not rotate_current_session(request)

    session.refresh_from_db()

    assert session.revoked_at is not None
    assert session.session_key_hash == original_hash


# TEST-634
def test_failed_rotation_preserves_other_device(
    connected,
    user,
):
    request, _ = connected

    second_browser = Client()
    second_browser.force_login(user)

    second_session = UserSession.objects.get(
        session_key_hash=hash_session_key(
            second_browser.session.session_key
        )
    )

    with patch(
        "apps.accounts.session_native.rotate_registered_session",
        return_value=False,
    ):
        assert not rotate_current_session(request)

    second_session.refresh_from_db()

    assert second_session.revoked_at is None

    assert second_browser.get(
        reverse("accounts:dashboard")
    ).status_code == 200


# TEST-635
def test_failed_rotation_clears_authentication_data(
    connected,
):
    request, _ = connected

    with patch(
        "apps.accounts.session_native.rotate_registered_session",
        return_value=False,
    ):
        assert not rotate_current_session(request)

    assert not request.user.is_authenticated
    assert "_auth_user_id" not in request.session
    assert "_auth_user_hash" not in request.session
    assert "_auth_user_backend" not in request.session


# TEST-636
def test_failed_rotation_cannot_be_repeated(
    connected,
):
    request, _ = connected

    with patch(
        "apps.accounts.session_native.rotate_registered_session",
        return_value=False,
    ):
        assert not rotate_current_session(request)

    assert not rotate_current_session(request)
