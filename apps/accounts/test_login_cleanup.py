from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from .login_ip_models import LoginIPState
from .login_ip_security import hash_ip
from .login_security import hash_identifier
from .login_security_models import LoginAttemptState


pytestmark = pytest.mark.django_db


def create_identifier_state(
    age_hours,
    locked=False,
    identifier="CleanupCustodes",
):
    now = timezone.now()

    state = LoginAttemptState.objects.create(
        identifier_hash=hash_identifier(identifier),
        failed_attempts=5,
        last_failed_at=now - timedelta(hours=age_hours),
        locked_until=(
            now + timedelta(minutes=15)
            if locked
            else None
        ),
    )

    LoginAttemptState.objects.filter(
        pk=state.pk
    ).update(
        updated_at=now - timedelta(hours=age_hours)
    )

    return state


def create_ip_state(
    age_hours,
    locked=False,
    ip="192.0.2.10",
):
    now = timezone.now()

    state = LoginIPState.objects.create(
        ip_hash=hash_ip(ip),
        attempt_count=50,
        window_started_at=(
            now - timedelta(hours=age_hours)
        ),
        locked_until=(
            now + timedelta(minutes=5)
            if locked
            else None
        ),
    )

    LoginIPState.objects.filter(
        pk=state.pk
    ).update(
        updated_at=now - timedelta(hours=age_hours)
    )

    return state


def run_cleanup(dry_run=False):
    output = StringIO()

    call_command(
        "cleanup_login_attempts",
        dry_run=dry_run,
        stdout=output,
    )

    return output.getvalue()


# TEST-474
def test_cleanup_removes_old_identifier_state():
    create_identifier_state(49)

    run_cleanup()

    assert LoginAttemptState.objects.count() == 0


# TEST-475
def test_cleanup_preserves_recent_identifier_state():
    create_identifier_state(47)

    run_cleanup()

    assert LoginAttemptState.objects.count() == 1


# TEST-476
def test_cleanup_removes_old_ip_state():
    create_ip_state(25)

    run_cleanup()

    assert LoginIPState.objects.count() == 0


# TEST-477
def test_cleanup_preserves_recent_ip_state():
    create_ip_state(23)

    run_cleanup()

    assert LoginIPState.objects.count() == 1


# TEST-478
def test_cleanup_preserves_active_identifier_lock():
    create_identifier_state(49, locked=True)

    run_cleanup()

    assert LoginAttemptState.objects.count() == 1


# TEST-479
def test_cleanup_preserves_active_ip_lock():
    create_ip_state(25, locked=True)

    run_cleanup()

    assert LoginIPState.objects.count() == 1


# TEST-480
def test_cleanup_dry_run_preserves_data():
    create_identifier_state(49)
    create_ip_state(25)

    output = run_cleanup(dry_run=True)

    assert LoginAttemptState.objects.count() == 1
    assert LoginIPState.objects.count() == 1

    assert "DRY RUN" in output
    assert "Identifier counters: 1" in output
    assert "IP counters: 1" in output


# TEST-481
def test_cleanup_reports_deleted_counters():
    create_identifier_state(49)
    create_ip_state(25)

    output = run_cleanup()

    assert "Identifier counters deleted: 1" in output
    assert "IP counters deleted: 1" in output


# TEST-482
def test_cleanup_is_idempotent():
    create_identifier_state(49)
    create_ip_state(25)

    run_cleanup()
    output = run_cleanup()

    assert "Identifier counters deleted: 0" in output
    assert "IP counters deleted: 0" in output


# TEST-483
def test_cleanup_removes_only_eligible_states():
    old_identifier = create_identifier_state(
        49,
        identifier="OldCustodes",
    )

    recent_identifier = create_identifier_state(
        12,
        identifier="RecentCustodes",
    )

    old_ip = create_ip_state(
        25,
        ip="192.0.2.10",
    )

    recent_ip = create_ip_state(
        12,
        ip="192.0.2.20",
    )

    run_cleanup()

    assert not LoginAttemptState.objects.filter(
        pk=old_identifier.pk
    ).exists()

    assert LoginAttemptState.objects.filter(
        pk=recent_identifier.pk
    ).exists()

    assert not LoginIPState.objects.filter(
        pk=old_ip.pk
    ).exists()

    assert LoginIPState.objects.filter(
        pk=recent_ip.pk
    ).exists()


# TEST-484
def test_cleanup_removes_expired_identifier_lock():
    state = create_identifier_state(49)

    LoginAttemptState.objects.filter(
        pk=state.pk
    ).update(
        locked_until=timezone.now() - timedelta(hours=1)
    )

    run_cleanup()

    assert LoginAttemptState.objects.count() == 0


# TEST-485
def test_cleanup_removes_expired_ip_lock():
    state = create_ip_state(25)

    LoginIPState.objects.filter(
        pk=state.pk
    ).update(
        locked_until=timezone.now() - timedelta(hours=1)
    )

    run_cleanup()

    assert LoginIPState.objects.count() == 0
