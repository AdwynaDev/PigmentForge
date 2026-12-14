from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from .reauthentication import (
    REAUTHENTICATION_SESSION_KEY,
    clear_reauthentication,
    confirm_identity,
    has_recent_reauthentication,
)
from .session_security import hash_session_key


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="ReauthCustodes",
        email="reauth@example.com",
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

    return response.wsgi_request


# TEST-637
def test_correct_password_confirms_identity(connected):
    assert confirm_identity(connected, PASSWORD)

    assert has_recent_reauthentication(connected)


# TEST-638
def test_wrong_password_rejected(connected):
    assert not confirm_identity(
        connected,
        "incorrect-password",
    )

    assert not has_recent_reauthentication(connected)


# TEST-639
def test_anonymous_reauthentication_rejected(client):
    response = client.get(
        reverse("accounts:login")
    )

    assert not confirm_identity(
        response.wsgi_request,
        PASSWORD,
    )


# TEST-640
def test_confirmation_rotates_session_key(connected):
    old_key = connected.session.session_key

    assert confirm_identity(connected, PASSWORD)

    assert connected.session.session_key != old_key


# TEST-641
def test_confirmation_proof_contains_no_password(
    connected,
):
    assert confirm_identity(connected, PASSWORD)

    proof = connected.session[
        REAUTHENTICATION_SESSION_KEY
    ]

    assert set(proof) == {
        "user_id",
        "session_hash",
        "confirmed_at",
    }

    assert PASSWORD not in str(proof)

    assert proof["session_hash"] == hash_session_key(
        connected.session.session_key
    )


# TEST-642
def test_confirmation_valid_before_deadline(connected):
    assert confirm_identity(connected, PASSWORD)

    now = timezone.now()

    with patch(
        "apps.accounts.reauthentication.timezone.now",
        return_value=now + timedelta(minutes=4),
    ):
        assert has_recent_reauthentication(connected)


# TEST-643
def test_confirmation_expires_after_five_minutes(
    connected,
):
    assert confirm_identity(connected, PASSWORD)

    now = timezone.now()

    with patch(
        "apps.accounts.reauthentication.timezone.now",
        return_value=now + timedelta(minutes=5),
    ):
        assert not has_recent_reauthentication(connected)


# TEST-644
def test_future_confirmation_rejected(connected):
    assert confirm_identity(connected, PASSWORD)

    proof = connected.session[
        REAUTHENTICATION_SESSION_KEY
    ]

    proof["confirmed_at"] = (
        timezone.now() + timedelta(minutes=1)
    ).isoformat()

    assert not has_recent_reauthentication(connected)


# TEST-645
def test_confirmation_bound_to_user(connected):
    assert confirm_identity(connected, PASSWORD)

    proof = connected.session[
        REAUTHENTICATION_SESSION_KEY
    ]

    proof["user_id"] = "999999"

    assert not has_recent_reauthentication(connected)


# TEST-646
def test_confirmation_bound_to_session(connected):
    assert confirm_identity(connected, PASSWORD)

    proof = connected.session[
        REAUTHENTICATION_SESSION_KEY
    ]

    proof["session_hash"] = hash_session_key(
        "another-session-key"
    )

    assert not has_recent_reauthentication(connected)


# TEST-647
def test_confirmation_can_be_cleared(connected):
    assert confirm_identity(connected, PASSWORD)

    clear_reauthentication(connected)

    assert not has_recent_reauthentication(connected)

    assert (
        REAUTHENTICATION_SESSION_KEY
        not in connected.session
    )


# TEST-648
def test_failed_confirmation_clears_previous_proof(
    connected,
):
    assert confirm_identity(connected, PASSWORD)

    assert not confirm_identity(
        connected,
        "incorrect-password",
    )

    assert not has_recent_reauthentication(connected)
