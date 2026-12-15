from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib.auth import authenticate, get_user_model
from django.db import connections
from django.utils import timezone

from .login_security import hash_identifier, is_login_locked
from .login_security_models import LoginAttemptState


pytestmark = pytest.mark.django_db(transaction=True)

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="ConcurrentCustodes",
        email="concurrent@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


def run_concurrent_attempts(usernames):
    barrier = Barrier(len(usernames))

    def worker(username):
        try:
            barrier.wait(timeout=15)

            result = authenticate(
                username=username,
                password="incorrect password",
            )

            return result is None

        finally:
            connections.close_all()

    with ThreadPoolExecutor(
        max_workers=len(usernames)
    ) as executor:
        futures = [
            executor.submit(worker, username)
            for username in usernames
        ]

        return [
            future.result(timeout=30)
            for future in futures
        ]


def get_state(username):
    return LoginAttemptState.objects.get(
        identifier_hash=hash_identifier(username)
    )


# TEST-422
def test_concurrent_failures_preserve_counter(user):
    results = run_concurrent_attempts(
        [user.username] * 4
    )

    assert all(results)
    assert get_state(user.username).failed_attempts == 4


# TEST-423
def test_concurrent_failures_respect_lock_threshold(user):
    results = run_concurrent_attempts(
        [user.username] * 8
    )

    assert all(results)
    assert get_state(user.username).failed_attempts == 5
    assert is_login_locked(user.username)


# TEST-424
def test_concurrent_case_variations_share_counter(user):
    results = run_concurrent_attempts(
        [
            user.username,
            user.username.upper(),
            user.username.lower(),
            user.username,
            user.username.upper(),
            user.username.lower(),
        ]
    )

    assert all(results)
    assert LoginAttemptState.objects.count() == 1
    assert get_state(user.username).failed_attempts == 5


# TEST-425
def test_concurrent_unknown_identifier(user):
    results = run_concurrent_attempts(
        ["UnknownConcurrent"] * 6
    )

    assert all(results)
    assert get_state("UnknownConcurrent").failed_attempts == 5
    assert is_login_locked("UnknownConcurrent")


# TEST-426
def test_concurrent_identifiers_remain_independent(user):
    results = run_concurrent_attempts(
        [
            user.username,
            user.username,
            "OtherConcurrent",
            "OtherConcurrent",
        ]
    )

    assert all(results)
    assert LoginAttemptState.objects.count() == 2

    assert get_state(user.username).failed_attempts == 2
    assert get_state("OtherConcurrent").failed_attempts == 2
