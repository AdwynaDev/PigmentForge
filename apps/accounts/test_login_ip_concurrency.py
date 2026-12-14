from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib.auth import authenticate, get_user_model
from django.db import connections
from django.test import RequestFactory
from django.utils import timezone

from .login_ip_models import LoginIPState
from .login_ip_security import (
    hash_ip,
    register_ip_attempt,
)


pytestmark = pytest.mark.django_db(transaction=True)

User = get_user_model()

IP = "192.0.2.10"
PASSWORD = "the forge awakens beneath distant stars"


def run_concurrent_attempts(addresses):
    barrier = Barrier(len(addresses))

    def worker(address):
        try:
            barrier.wait(timeout=15)

            return register_ip_attempt(address)

        finally:
            connections.close_all()

    with ThreadPoolExecutor(
        max_workers=len(addresses)
    ) as executor:
        futures = [
            executor.submit(worker, address)
            for address in addresses
        ]

        return [
            future.result(timeout=30)
            for future in futures
        ]


def get_state(address=IP):
    return LoginIPState.objects.get(
        ip_hash=hash_ip(address)
    )


# TEST-468
def test_concurrent_ip_attempts_preserve_counter():
    results = run_concurrent_attempts([IP] * 8)

    assert all(results)
    assert get_state().attempt_count == 8
    assert LoginIPState.objects.count() == 1


# TEST-469
def test_concurrent_ip_attempts_respect_limit():
    for _ in range(48):
        assert register_ip_attempt(IP)

    results = run_concurrent_attempts([IP] * 8)

    assert results.count(True) == 2
    assert results.count(False) == 6

    assert get_state().attempt_count == 50
    assert get_state().locked_until is not None


# TEST-470
def test_concurrent_equivalent_ips_share_counter():
    results = run_concurrent_attempts(
        [
            IP,
            "::ffff:192.0.2.10",
            IP,
            "::ffff:192.0.2.10",
        ]
    )

    assert all(results)
    assert LoginIPState.objects.count() == 1
    assert get_state().attempt_count == 4


# TEST-471
def test_concurrent_distinct_ips_remain_independent():
    results = run_concurrent_attempts(
        [
            IP,
            IP,
            "192.0.2.20",
            "192.0.2.20",
        ]
    )

    assert all(results)

    assert get_state(IP).attempt_count == 2
    assert get_state("192.0.2.20").attempt_count == 2


# TEST-472
def test_concurrent_blocked_attempts_preserve_lock():
    for _ in range(50):
        assert register_ip_attempt(IP)

    assert register_ip_attempt(IP) is False

    previous_lock = get_state().locked_until

    results = run_concurrent_attempts([IP] * 6)

    assert not any(results)
    assert get_state().attempt_count == 50
    assert get_state().locked_until == previous_lock


# TEST-473
def test_two_accounts_can_authenticate_from_same_ip():
    users = [
        User.objects.create_user(
            username=f"SharedForge{index}",
            email=f"shared{index}@example.com",
            password=PASSWORD,
            is_active=True,
            email_verified_at=timezone.now(),
            age_confirmed_at=timezone.now(),
        )
        for index in range(2)
    ]

    barrier = Barrier(2)

    def worker(username):
        try:
            request = RequestFactory().post(
                "/accounts/login/",
                REMOTE_ADDR=IP,
            )

            barrier.wait(timeout=15)

            result = authenticate(
                request=request,
                username=username,
                password=PASSWORD,
            )

            return result.username if result else None

        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(worker, user.username)
            for user in users
        ]

        results = [
            future.result(timeout=30)
            for future in futures
        ]

    assert results == [
        user.username for user in users
    ]

    assert get_state().attempt_count == 2
    assert get_state().locked_until is None
