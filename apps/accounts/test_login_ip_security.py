from datetime import timedelta

import pytest
from django.contrib.auth import authenticate, get_user_model
from django.db import IntegrityError, transaction
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from .login_ip_models import LoginIPState
from .login_ip_security import (
    get_request_ip,
    hash_ip,
    normalize_ip,
    register_ip_attempt,
)
from .login_security_models import LoginAttemptState


pytestmark = pytest.mark.django_db

User = get_user_model()

IP = "192.0.2.10"
PASSWORD = "the forge awakens beneath distant stars"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="VoidShieldCustodes",
        email="voidshield@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


def get_state(ip=IP):
    return LoginIPState.objects.get(
        ip_hash=hash_ip(ip)
    )


def consume_attempts(count=50):
    for _ in range(count):
        assert register_ip_attempt(IP) is True


# TEST-441
@pytest.mark.parametrize(
    "value,expected",
    [
        ("192.0.2.10", "192.0.2.10"),
        (" 192.0.2.10 ", "192.0.2.10"),
        ("2001:0db8::1", "2001:db8::1"),
        ("::ffff:192.0.2.10", "192.0.2.10"),
    ],
)
def test_ip_normalization(value, expected):
    assert normalize_ip(value) == expected


# TEST-442
@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "invalid",
        "999.0.0.1",
        "192.0.2.10:8080",
        "fe80::1%eth0",
    ],
)
def test_invalid_ip_rejected(value):
    assert normalize_ip(value) is None


# TEST-443
def test_ip_hash_length():
    assert len(hash_ip(IP)) == 64


# TEST-444
def test_equivalent_addresses_share_hash():
    assert hash_ip(IP) == hash_ip(
        "::ffff:192.0.2.10"
    )


# TEST-445
def test_distinct_addresses_have_distinct_hashes():
    assert hash_ip(IP) != hash_ip("192.0.2.20")


# TEST-446
def test_ip_hash_depends_on_secret(settings):
    original = hash_ip(IP)

    settings.SECRET_KEY = "different-test-secret"

    assert hash_ip(IP) != original


# TEST-447
def test_hash_rejects_invalid_ip():
    with pytest.raises(ValueError):
        hash_ip("invalid")


# TEST-448
def test_request_uses_remote_addr():
    request = RequestFactory().post(
        "/accounts/login/",
        REMOTE_ADDR=IP,
        HTTP_X_FORWARDED_FOR="192.0.2.99",
    )

    assert get_request_ip(request) == IP


# TEST-449
def test_missing_request_returns_none():
    assert get_request_ip(None) is None


# TEST-450
def test_first_attempt_creates_state():
    assert register_ip_attempt(IP) is True

    state = get_state()

    assert state.attempt_count == 1
    assert state.locked_until is None


# TEST-451
def test_fifty_attempts_are_allowed():
    consume_attempts()

    assert get_state().attempt_count == 50
    assert get_state().locked_until is None


# TEST-452
def test_fifty_first_attempt_triggers_lock():
    consume_attempts()

    before = timezone.now()

    assert register_ip_attempt(IP) is False

    after = timezone.now()
    state = get_state()

    assert state.attempt_count == 50

    assert (
        before + timedelta(minutes=5)
        <= state.locked_until
        <= after + timedelta(minutes=5)
    )


# TEST-453
def test_blocked_attempt_does_not_extend_lock():
    consume_attempts()

    assert register_ip_attempt(IP) is False

    previous_lock = get_state().locked_until

    assert register_ip_attempt(IP) is False

    assert get_state().locked_until == previous_lock
    assert get_state().attempt_count == 50


# TEST-454
def test_expired_window_resets_counter():
    consume_attempts()

    state = get_state()

    state.window_started_at = (
        timezone.now() - timedelta(minutes=6)
    )

    state.save(update_fields=["window_started_at"])

    assert register_ip_attempt(IP) is True
    assert get_state().attempt_count == 1


# TEST-455
def test_expired_lock_resets_counter():
    consume_attempts()
    register_ip_attempt(IP)

    state = get_state()
    now = timezone.now()

    state.window_started_at = (
        now - timedelta(minutes=10)
    )

    state.locked_until = (
        now - timedelta(seconds=1)
    )

    state.save(
        update_fields=[
            "window_started_at",
            "locked_until",
        ]
    )

    assert register_ip_attempt(IP) is True

    state.refresh_from_db()

    assert state.attempt_count == 1
    assert state.locked_until is None


# TEST-456
def test_distinct_ips_have_independent_counters():
    consume_attempts()

    assert register_ip_attempt(IP) is False
    assert register_ip_attempt("192.0.2.20") is True

    assert LoginIPState.objects.count() == 2


# TEST-457
def test_database_rejects_invalid_hash():
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            LoginIPState.objects.create(
                ip_hash="invalid",
                window_started_at=timezone.now(),
            )


# TEST-458
def test_database_rejects_negative_counter():
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            LoginIPState.objects.create(
                ip_hash=hash_ip(IP),
                attempt_count=-1,
                window_started_at=timezone.now(),
            )


# TEST-459
def test_database_rejects_duplicate_hash():
    register_ip_attempt(IP)

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            LoginIPState.objects.create(
                ip_hash=hash_ip(IP),
                window_started_at=timezone.now(),
            )


# TEST-460
def test_database_rejects_inconsistent_lock_dates():
    now = timezone.now()

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            LoginIPState.objects.create(
                ip_hash=hash_ip(IP),
                window_started_at=now,
                locked_until=now - timedelta(minutes=1),
            )


# TEST-461
def test_successful_login_consumes_ip_attempt(user):
    request = RequestFactory().post(
        "/accounts/login/",
        REMOTE_ADDR=IP,
    )

    assert authenticate(
        request=request,
        username=user.username,
        password=PASSWORD,
    ) == user

    assert get_state().attempt_count == 1


# TEST-462
def test_blocked_ip_rejects_valid_credentials(user):
    consume_attempts()
    register_ip_attempt(IP)

    request = RequestFactory().post(
        "/accounts/login/",
        REMOTE_ADDR=IP,
    )

    assert authenticate(
        request=request,
        username=user.username,
        password=PASSWORD,
    ) is None


# TEST-463
def test_blocked_ip_creates_no_identifier_counter(user):
    consume_attempts()
    register_ip_attempt(IP)

    request = RequestFactory().post(
        "/accounts/login/",
        REMOTE_ADDR=IP,
    )

    assert authenticate(
        request=request,
        username=user.username,
        password="incorrect password",
    ) is None

    assert LoginAttemptState.objects.count() == 0


# TEST-464
def test_invalid_request_ip_rejects_authentication(user):
    request = RequestFactory().post(
        "/accounts/login/",
        REMOTE_ADDR="invalid",
    )

    assert authenticate(
        request=request,
        username=user.username,
        password=PASSWORD,
    ) is None

    assert LoginIPState.objects.count() == 0


# TEST-465
def test_internal_authentication_creates_no_ip_state(user):
    assert authenticate(
        username=user.username,
        password=PASSWORD,
    ) == user

    assert LoginIPState.objects.count() == 0


# TEST-466
def test_blocked_http_login_creates_no_session(
    client,
    user,
):
    consume_attempts()
    register_ip_attempt(IP)

    response = client.post(
        reverse("accounts:login"),
        {
            "username": user.username,
            "password": PASSWORD,
        },
        REMOTE_ADDR=IP,
    )

    assert response.status_code == 200
    assert "_auth_user_id" not in client.session

    assert (
        b"Invalid username or password."
        in response.content
    )


# TEST-467
def test_successful_login_does_not_reset_ip_counter(user):
    consume_attempts(10)

    request = RequestFactory().post(
        "/accounts/login/",
        REMOTE_ADDR=IP,
    )

    assert authenticate(
        request=request,
        username=user.username,
        password=PASSWORD,
    ) == user

    assert get_state().attempt_count == 11
