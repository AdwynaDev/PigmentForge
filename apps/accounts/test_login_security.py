from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from .login_security import (
    get_lock_duration,
    hash_identifier,
    is_login_locked,
    register_failed_attempt,
    reset_login_attempts,
)
from .login_security_models import LoginAttemptState


pytestmark = pytest.mark.django_db

IDENTIFIER = "ShieldCustodes"


def get_state():
    return LoginAttemptState.objects.get(
        identifier_hash=hash_identifier(IDENTIFIER)
    )


def expire_lock():
    state = get_state()

    if state.locked_until is not None:
        now = timezone.now()

        state.last_failed_at = now - timedelta(hours=1)
        state.locked_until = now - timedelta(seconds=1)

        state.save(
            update_fields=[
                "last_failed_at",
                "locked_until",
            ]
        )


def generate_failures(count):
    for _ in range(count):
        expire_lock_if_needed()
        register_failed_attempt(IDENTIFIER)


def expire_lock_if_needed():
    if is_login_locked(IDENTIFIER):
        expire_lock()


# TEST-378
def test_identifier_hash_length():
    assert len(hash_identifier(IDENTIFIER)) == 64


# TEST-379
def test_identifier_hash_is_deterministic():
    assert (
        hash_identifier(IDENTIFIER)
        == hash_identifier(IDENTIFIER)
    )


# TEST-380
def test_identifier_hash_normalization():
    assert (
        hash_identifier("  SHIELDCUSTODES  ")
        == hash_identifier("shieldcustodes")
    )


# TEST-381
def test_distinct_identifiers_have_distinct_hashes():
    assert (
        hash_identifier("FirstCustodes")
        != hash_identifier("SecondCustodes")
    )


# TEST-382
def test_identifier_hash_depends_on_secret(settings):
    original = hash_identifier(IDENTIFIER)

    settings.SECRET_KEY = "different-test-secret"

    assert hash_identifier(IDENTIFIER) != original


# TEST-383
@pytest.mark.parametrize(
    "attempts,minutes",
    [
        (0, 0),
        (1, 0),
        (4, 0),
        (5, 1),
        (6, 0),
        (9, 0),
        (10, 15),
        (11, 0),
        (14, 0),
        (15, 30),
        (16, 30),
        (100, 30),
    ],
)
def test_lock_duration(attempts, minutes):
    assert get_lock_duration(attempts) == timedelta(
        minutes=minutes
    )


# TEST-384
def test_unknown_identifier_is_not_locked():
    assert is_login_locked(IDENTIFIER) is False


# TEST-385
def test_first_failure_creates_state():
    register_failed_attempt(IDENTIFIER)

    state = get_state()

    assert state.failed_attempts == 1
    assert state.last_failed_at is not None
    assert state.locked_until is None


# TEST-386
def test_four_failures_do_not_lock():
    generate_failures(4)

    assert get_state().failed_attempts == 4
    assert is_login_locked(IDENTIFIER) is False


# TEST-387
def test_fifth_failure_locks_identifier():
    generate_failures(5)

    state = get_state()

    assert state.failed_attempts == 5
    assert is_login_locked(IDENTIFIER) is True

    assert (
        state.locked_until - state.last_failed_at
        == timedelta(minutes=1)
    )


# TEST-388
def test_blocked_attempt_does_not_increment_counter():
    generate_failures(5)

    register_failed_attempt(IDENTIFIER)

    assert get_state().failed_attempts == 5


# TEST-389
def test_blocked_attempt_does_not_extend_lock():
    generate_failures(5)

    previous_lock = get_state().locked_until

    register_failed_attempt(IDENTIFIER)

    assert get_state().locked_until == previous_lock


# TEST-390
def test_expired_lock_allows_new_attempt():
    generate_failures(5)

    expire_lock()

    assert is_login_locked(IDENTIFIER) is False

    register_failed_attempt(IDENTIFIER)

    assert get_state().failed_attempts == 6


# TEST-391
def test_tenth_failure_locks_for_fifteen_minutes():
    generate_failures(10)

    state = get_state()

    assert state.failed_attempts == 10

    assert (
        state.locked_until - state.last_failed_at
        == timedelta(minutes=15)
    )


# TEST-392
def test_fifteenth_failure_locks_for_thirty_minutes():
    generate_failures(15)

    state = get_state()

    assert state.failed_attempts == 15

    assert (
        state.locked_until - state.last_failed_at
        == timedelta(minutes=30)
    )


# TEST-393
def test_notification_threshold():
    generate_failures(9)

    assert register_failed_attempt(IDENTIFIER) is True


# TEST-394
def test_notification_not_repeated_during_lock():
    generate_failures(10)

    assert register_failed_attempt(IDENTIFIER) is False


# TEST-395
def test_notification_not_repeated_after_threshold():
    generate_failures(10)

    expire_lock()

    assert register_failed_attempt(IDENTIFIER) is False


# TEST-396
def test_counter_resets_after_inactivity():
    generate_failures(4)

    state = get_state()

    state.last_failed_at = (
        timezone.now() - timedelta(hours=25)
    )

    state.save(update_fields=["last_failed_at"])

    register_failed_attempt(IDENTIFIER)

    assert get_state().failed_attempts == 1


# TEST-397
def test_reset_removes_attempt_state():
    generate_failures(4)

    reset_login_attempts(IDENTIFIER)

    assert not LoginAttemptState.objects.filter(
        identifier_hash=hash_identifier(IDENTIFIER)
    ).exists()


# TEST-398
def test_case_variations_share_counter():
    register_failed_attempt("ShieldCustodes")
    register_failed_attempt("SHIELDCUSTODES")
    register_failed_attempt("shieldcustodes")

    assert get_state().failed_attempts == 3
    assert LoginAttemptState.objects.count() == 1


# TEST-399
def test_identifiers_have_independent_counters():
    generate_failures(5)

    register_failed_attempt("OtherCustodes")

    assert is_login_locked(IDENTIFIER) is True
    assert is_login_locked("OtherCustodes") is False


# TEST-400
def test_database_rejects_invalid_hash():
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            LoginAttemptState.objects.create(
                identifier_hash="invalid"
            )


# TEST-401
def test_database_rejects_negative_counter():
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            LoginAttemptState.objects.create(
                identifier_hash=hash_identifier(IDENTIFIER),
                failed_attempts=-1,
            )


# TEST-402
def test_database_rejects_duplicate_identifier():
    register_failed_attempt(IDENTIFIER)

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            LoginAttemptState.objects.create(
                identifier_hash=hash_identifier(IDENTIFIER)
            )


# TEST-403
def test_database_rejects_inconsistent_lock_dates():
    now = timezone.now()

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            LoginAttemptState.objects.create(
                identifier_hash=hash_identifier(IDENTIFIER),
                failed_attempts=5,
                last_failed_at=now,
                locked_until=now - timedelta(minutes=1),
            )
