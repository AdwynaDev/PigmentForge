from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.utils import timezone

from .session_management import (
    get_active_sessions,
    revoke_session_by_id,
)
from .session_models import UserSession
from .session_security import create_user_session


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"

CURRENT_KEY = "current-device"
SECOND_KEY = "second-device"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="DeviceCustodes",
        email="device@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def other_user():
    return User.objects.create_user(
        username="IndependentCustodes",
        email="independent@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def devices(user):
    current = create_user_session(
        user=user,
        session_key=CURRENT_KEY,
    )

    second = create_user_session(
        user=user,
        session_key=SECOND_KEY,
    )

    return current, second


# TEST-561
def test_active_sessions_list(user, devices):
    assert len(get_active_sessions(user=user)) == 2


# TEST-562
def test_session_list_isolates_users(
    user,
    other_user,
    devices,
):
    create_user_session(
        user=other_user,
        session_key="independent-device",
    )

    sessions = get_active_sessions(user=user)

    assert len(sessions) == 2

    assert all(
        session.user_id == user.pk
        for session in sessions
    )


# TEST-563
def test_revoked_sessions_excluded(user, devices):
    current, second = devices

    second.revoked_at = timezone.now()
    second.save(update_fields=["revoked_at"])

    assert get_active_sessions(user=user) == [current]


# TEST-564
def test_idle_expired_sessions_excluded(user, devices):
    current, second = devices

    now = timezone.now()

    UserSession.objects.filter(pk=second.pk).update(
        created_at=now - timedelta(days=2),
        last_activity_at=now - timedelta(hours=25),
        absolute_expires_at=now + timedelta(days=5),
    )

    assert get_active_sessions(user=user) == [current]


# TEST-565
def test_absolute_expired_sessions_excluded(user, devices):
    current, second = devices

    now = timezone.now()

    UserSession.objects.filter(pk=second.pk).update(
        created_at=now - timedelta(days=8),
        absolute_expires_at=now - timedelta(days=1),
    )

    assert get_active_sessions(user=user) == [current]


# TEST-566
def test_anonymous_user_has_no_sessions():
    assert get_active_sessions(
        user=AnonymousUser()
    ) == []


# TEST-567
def test_inactive_user_has_no_sessions(user, devices):
    user.is_active = False

    assert get_active_sessions(user=user) == []


# TEST-568
def test_revoke_second_device_by_id(user, devices):
    current, second = devices

    assert revoke_session_by_id(
        user=user,
        session_id=second.pk,
        current_session_key=CURRENT_KEY,
    )

    current.refresh_from_db()
    second.refresh_from_db()

    assert current.revoked_at is None
    assert second.revoked_at is not None


# TEST-569
def test_current_device_cannot_be_revoked_here(
    user,
    devices,
):
    current, _ = devices

    assert not revoke_session_by_id(
        user=user,
        session_id=current.pk,
        current_session_key=CURRENT_KEY,
    )

    current.refresh_from_db()

    assert current.revoked_at is None


# TEST-570
def test_cannot_revoke_other_users_device(
    user,
    other_user,
    devices,
):
    independent = create_user_session(
        user=other_user,
        session_key="independent-device",
    )

    assert not revoke_session_by_id(
        user=user,
        session_id=independent.pk,
        current_session_key=CURRENT_KEY,
    )

    independent.refresh_from_db()

    assert independent.revoked_at is None


# TEST-571
def test_repeated_revocation_is_idempotent(
    user,
    devices,
):
    _, second = devices

    assert revoke_session_by_id(
        user=user,
        session_id=second.pk,
        current_session_key=CURRENT_KEY,
    )

    second.refresh_from_db()
    previous_revocation = second.revoked_at

    assert not revoke_session_by_id(
        user=user,
        session_id=second.pk,
        current_session_key=CURRENT_KEY,
    )

    second.refresh_from_db()

    assert second.revoked_at == previous_revocation


# TEST-572
@pytest.mark.parametrize(
    "session_id",
    [None, "", "invalid", -1, 0, True, 2**63],
)
def test_invalid_session_id_rejected(
    user,
    devices,
    session_id,
):
    assert not revoke_session_by_id(
        user=user,
        session_id=session_id,
        current_session_key=CURRENT_KEY,
    )

    assert len(get_active_sessions(user=user)) == 2


# TEST-573
def test_missing_current_key_rejects_revocation(
    user,
    devices,
):
    _, second = devices

    assert not revoke_session_by_id(
        user=user,
        session_id=second.pk,
        current_session_key=None,
    )

    second.refresh_from_db()

    assert second.revoked_at is None


# TEST-574
def test_sessions_ordered_by_recent_activity(
    user,
    devices,
):
    current, second = devices

    current.last_activity_at = (
        timezone.now() + timedelta(seconds=1)
    )

    current.save(update_fields=["last_activity_at"])

    # Avoid a future activity timestamp during validation.
    now = current.last_activity_at + timedelta(seconds=1)

    from unittest.mock import patch

    with patch(
        "apps.accounts.session_management.timezone.now",
        return_value=now,
    ):
        assert get_active_sessions(user=user) == [
            current,
            second,
        ]
