import asyncio
from datetime import timedelta

import pytest
from django.contrib.auth import (
    aauthenticate,
    authenticate,
    get_user_model,
)
from django.urls import reverse
from django.utils import timezone

from .login_security import (
    hash_identifier,
    is_login_locked,
)
from .login_security_models import LoginAttemptState


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="ProtectedCustodes",
        email="protected@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


def get_state(username):
    return LoginAttemptState.objects.get(
        identifier_hash=hash_identifier(username)
    )


def fail_login(username, count=1):
    for _ in range(count):
        assert authenticate(
            username=username,
            password="incorrect password",
        ) is None


def expire_lock(username):
    state = get_state(username)
    now = timezone.now()

    state.last_failed_at = now - timedelta(hours=1)
    state.locked_until = now - timedelta(seconds=1)

    state.save(
        update_fields=[
            "last_failed_at",
            "locked_until",
        ]
    )


# TEST-404
def test_failed_authentication_increments_counter(user):
    fail_login(user.username)

    assert get_state(user.username).failed_attempts == 1


# TEST-405
def test_unknown_user_increments_counter():
    fail_login("UnknownCustodes")

    assert get_state("UnknownCustodes").failed_attempts == 1


# TEST-406
def test_five_failed_logins_trigger_lock(user):
    fail_login(user.username, 5)

    assert is_login_locked(user.username) is True


# TEST-407
def test_correct_password_rejected_during_lock(user):
    fail_login(user.username, 5)

    assert authenticate(
        username=user.username,
        password=PASSWORD,
    ) is None


# TEST-408
def test_blocked_authentication_preserves_counter(user):
    fail_login(user.username, 5)

    fail_login(user.username, 3)

    assert get_state(user.username).failed_attempts == 5


# TEST-409
def test_blocked_authentication_preserves_expiration(user):
    fail_login(user.username, 5)

    previous_lock = get_state(
        user.username
    ).locked_until

    fail_login(user.username)

    assert (
        get_state(user.username).locked_until
        == previous_lock
    )


# TEST-410
def test_successful_authentication_resets_counter(user):
    fail_login(user.username, 3)

    assert authenticate(
        username=user.username,
        password=PASSWORD,
    ) == user

    assert not LoginAttemptState.objects.filter(
        identifier_hash=hash_identifier(user.username)
    ).exists()


# TEST-411
def test_authentication_after_lock_expiration(user):
    fail_login(user.username, 5)

    expire_lock(user.username)

    assert authenticate(
        username=user.username,
        password=PASSWORD,
    ) == user

    assert is_login_locked(user.username) is False


# TEST-412
def test_case_variations_cannot_bypass_lock(user):
    fail_login(user.username, 5)

    assert authenticate(
        username=user.username.upper(),
        password=PASSWORD,
    ) is None

    assert authenticate(
        username=user.username.lower(),
        password=PASSWORD,
    ) is None


# TEST-413
def test_whitespace_cannot_bypass_lock(user):
    fail_login(user.username, 5)

    assert authenticate(
        username=f"  {user.username}  ",
        password=PASSWORD,
    ) is None


# TEST-414
def test_unknown_identifier_can_be_locked():
    fail_login("UnknownCustodes", 5)

    assert is_login_locked("UnknownCustodes") is True


# TEST-415
def test_other_account_remains_accessible(user):
    fail_login("UnknownCustodes", 5)

    assert authenticate(
        username=user.username,
        password=PASSWORD,
    ) == user


# TEST-416
def test_locked_http_login_creates_no_session(
    client,
    user,
):
    fail_login(user.username, 5)

    response = client.post(
        reverse("accounts:login"),
        {
            "username": user.username,
            "password": PASSWORD,
        },
    )

    assert response.status_code == 200
    assert "_auth_user_id" not in client.session


# TEST-417
def test_locked_http_login_uses_generic_error(
    client,
    user,
):
    fail_login(user.username, 5)

    response = client.post(
        reverse("accounts:login"),
        {
            "username": user.username,
            "password": PASSWORD,
        },
    )

    assert (
        b"Invalid username or password."
        in response.content
    )


# TEST-418
@pytest.mark.parametrize(
    "username,password",
    [
        ("", PASSWORD),
        ("AB", PASSWORD),
        ("A" * 31, PASSWORD),
        ("ProtectedCustodes", ""),
        ("ProtectedCustodes", "A" * 129),
        (None, PASSWORD),
        ("ProtectedCustodes", None),
    ],
)
def test_invalid_parameters_create_no_counter(
    username,
    password,
):
    assert authenticate(
        username=username,
        password=password,
    ) is None

    assert LoginAttemptState.objects.count() == 0


# TEST-419
@pytest.mark.django_db(transaction=True)
def test_async_authentication_respects_lock(user):
    fail_login(user.username, 5)

    result = asyncio.run(
        aauthenticate(
            username=user.username,
            password=PASSWORD,
        )
    )

    assert result is None


# TEST-420
@pytest.mark.django_db(transaction=True)
def test_async_failure_updates_counter(user):
    result = asyncio.run(
        aauthenticate(
            username=user.username,
            password="incorrect password",
        )
    )

    assert result is None
    assert get_state(user.username).failed_attempts == 1


# TEST-421
@pytest.mark.django_db(transaction=True)
def test_async_success_resets_counter(user):
    fail_login(user.username, 3)

    result = asyncio.run(
        aauthenticate(
            username=user.username,
            password=PASSWORD,
        )
    )

    assert result == user

    assert not LoginAttemptState.objects.filter(
        identifier_hash=hash_identifier(user.username)
    ).exists()
