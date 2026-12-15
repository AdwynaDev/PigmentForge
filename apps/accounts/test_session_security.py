from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory
from django.utils import timezone

from .login_ip_security import hash_ip
from .session_models import UserSession
from .session_security import (
    create_user_session,
    get_effective_expiration,
    hash_session_key,
    is_session_valid,
    revoke_all_sessions,
    revoke_other_sessions,
    revoke_user_session,
    validate_and_touch_session,
)


pytestmark = pytest.mark.django_db

User = get_user_model()

SESSION_KEY = "test-session-key-custodes"
PASSWORD = "the forge awakens beneath distant stars"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="SessionGuardian",
        email="guardian@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def other_user():
    return User.objects.create_user(
        username="OtherGuardian",
        email="otherguardian@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def session(user):
    return create_user_session(
        user=user,
        session_key=SESSION_KEY,
    )


# TEST-500
def test_session_hash_length():
    assert len(hash_session_key(SESSION_KEY)) == 64


# TEST-501
def test_session_hash_is_deterministic():
    assert hash_session_key(
        SESSION_KEY
    ) == hash_session_key(SESSION_KEY)


# TEST-502
def test_distinct_session_keys_have_distinct_hashes():
    assert hash_session_key(
        SESSION_KEY
    ) != hash_session_key("other-session-key")


# TEST-503
@pytest.mark.parametrize(
    "value",
    [None, "", 123],
)
def test_invalid_session_key_rejected(value):
    with pytest.raises(ValueError):
        hash_session_key(value)


# TEST-504
def test_session_hash_depends_on_secret(settings):
    original = hash_session_key(SESSION_KEY)

    settings.SECRET_KEY = "different-test-secret"

    assert hash_session_key(SESSION_KEY) != original


# TEST-505
def test_session_key_not_stored_in_plaintext(session):
    assert session.session_key_hash != SESSION_KEY

    assert (
        session.session_key_hash
        == hash_session_key(SESSION_KEY)
    )


# TEST-506
def test_standard_session_creation(session, user):
    assert session.user == user
    assert session.remember_me is False
    assert session.revoked_at is None

    assert (
        session.absolute_expires_at - session.created_at
        == timedelta(days=7)
    )


# TEST-507
def test_remembered_session_creation(user):
    session = create_user_session(
        user=user,
        session_key=SESSION_KEY,
        remember_me=True,
    )

    assert session.remember_me is True

    assert (
        session.absolute_expires_at - session.created_at
        == timedelta(days=30)
    )


# TEST-508
def test_privileged_session_creation(user):
    user.is_staff = True
    user.save(update_fields=["is_staff"])

    session = create_user_session(
        user=user,
        session_key=SESSION_KEY,
        remember_me=True,
    )

    assert session.remember_me is False

    assert (
        session.absolute_expires_at - session.created_at
        == timedelta(hours=12)
    )


# TEST-509
def test_inactive_user_cannot_create_session(user):
    user.is_active = False

    with pytest.raises(ValueError):
        create_user_session(
            user=user,
            session_key=SESSION_KEY,
        )


# TEST-510
def test_anonymous_user_cannot_create_session():
    with pytest.raises(ValueError):
        create_user_session(
            user=AnonymousUser(),
            session_key=SESSION_KEY,
        )


# TEST-511
def test_session_records_request_metadata(user):
    request = RequestFactory().get(
        "/",
        REMOTE_ADDR="192.0.2.10",
        HTTP_USER_AGENT="PigmentForge Test Browser",
    )

    session = create_user_session(
        user=user,
        session_key=SESSION_KEY,
        request=request,
    )

    assert session.ip_hash == hash_ip("192.0.2.10")

    assert (
        session.user_agent
        == "PigmentForge Test Browser"
    )


# TEST-512
def test_user_agent_is_truncated(user):
    request = RequestFactory().get(
        "/",
        HTTP_USER_AGENT="A" * 1000,
    )

    session = create_user_session(
        user=user,
        session_key=SESSION_KEY,
        request=request,
    )

    assert len(session.user_agent) == 512


# TEST-513
def test_user_agent_null_character_removed(user):
    request = RequestFactory().get(
        "/",
        HTTP_USER_AGENT="Forge\x00Browser",
    )

    session = create_user_session(
        user=user,
        session_key=SESSION_KEY,
        request=request,
    )

    assert session.user_agent == "ForgeBrowser"


# TEST-514
def test_new_session_is_valid(session, user):
    assert is_session_valid(session, user)


# TEST-515
def test_session_rejected_for_other_user(
    session,
    other_user,
):
    assert not is_session_valid(
        session,
        other_user,
    )


# TEST-516
def test_session_rejected_for_inactive_user(
    session,
    user,
):
    user.is_active = False

    assert not is_session_valid(session, user)


# TEST-517
def test_revoked_session_is_invalid(session, user):
    session.revoked_at = timezone.now()

    assert not is_session_valid(session, user)


# TEST-518
def test_standard_session_idle_expiration(
    session,
    user,
):
    now = (
        session.last_activity_at
        + timedelta(hours=24)
    )

    assert not is_session_valid(
        session,
        user,
        now=now,
    )


# TEST-519
def test_session_valid_before_idle_expiration(
    session,
    user,
):
    now = (
        session.last_activity_at
        + timedelta(hours=23)
    )

    assert is_session_valid(
        session,
        user,
        now=now,
    )


# TEST-520
def test_absolute_expiration_cannot_be_extended(
    session,
    user,
):
    session.last_activity_at = (
        session.absolute_expires_at
        - timedelta(minutes=1)
    )

    assert not is_session_valid(
        session,
        user,
        now=session.absolute_expires_at,
    )


# TEST-521
def test_remembered_session_idle_expiration(user):
    session = create_user_session(
        user=user,
        session_key=SESSION_KEY,
        remember_me=True,
    )

    now = (
        session.last_activity_at
        + timedelta(days=7)
    )

    assert not is_session_valid(
        session,
        user,
        now=now,
    )


# TEST-522
def test_privileged_session_idle_expiration(user):
    user.is_staff = True

    session = create_user_session(
        user=user,
        session_key=SESSION_KEY,
    )

    now = (
        session.last_activity_at
        + timedelta(minutes=30)
    )

    assert not is_session_valid(
        session,
        user,
        now=now,
    )


# TEST-523
def test_promotion_reduces_session_duration(
    session,
    user,
):
    user.is_staff = True

    assert get_effective_expiration(
        session,
        user,
    ) == (
        session.last_activity_at
        + timedelta(minutes=30)
    )


# TEST-524
def test_future_session_creation_is_rejected(
    session,
    user,
):
    now = session.created_at - timedelta(seconds=1)

    assert not is_session_valid(
        session,
        user,
        now=now,
    )


# TEST-525
def test_future_activity_is_rejected(session, user):
    now = timezone.now()

    session.last_activity_at = (
        now + timedelta(minutes=1)
    )

    assert not is_session_valid(
        session,
        user,
        now=now,
    )


# TEST-526
def test_validation_updates_last_activity(
    session,
    user,
):
    previous_activity = session.last_activity_at

    assert validate_and_touch_session(
        user=user,
        session_key=SESSION_KEY,
    )

    session.refresh_from_db()

    assert session.last_activity_at > previous_activity


# TEST-527
def test_unknown_session_key_is_rejected(user):
    assert not validate_and_touch_session(
        user=user,
        session_key="unknown-session-key",
    )


# TEST-528
def test_missing_session_key_is_rejected(user):
    assert not validate_and_touch_session(
        user=user,
        session_key=None,
    )


# TEST-529
def test_other_user_cannot_validate_session(
    session,
    other_user,
):
    assert not validate_and_touch_session(
        user=other_user,
        session_key=SESSION_KEY,
    )


# TEST-530
def test_revocation_invalidates_session(
    session,
    user,
):
    assert revoke_user_session(
        user=user,
        session_key=SESSION_KEY,
    )

    session.refresh_from_db()

    assert session.revoked_at is not None

    assert not validate_and_touch_session(
        user=user,
        session_key=SESSION_KEY,
    )


# TEST-531
def test_revocation_is_idempotent(session, user):
    assert revoke_user_session(
        user=user,
        session_key=SESSION_KEY,
    )

    session.refresh_from_db()
    previous_revocation = session.revoked_at

    assert not revoke_user_session(
        user=user,
        session_key=SESSION_KEY,
    )

    session.refresh_from_db()

    assert session.revoked_at == previous_revocation


# TEST-532
def test_other_user_cannot_revoke_session(
    session,
    other_user,
):
    assert not revoke_user_session(
        user=other_user,
        session_key=SESSION_KEY,
    )

    session.refresh_from_db()

    assert session.revoked_at is None


# TEST-533
def test_revoke_other_sessions_preserves_current(
    session,
    user,
):
    other_session = create_user_session(
        user=user,
        session_key="second-device",
    )

    assert revoke_other_sessions(
        user=user,
        current_session_key=SESSION_KEY,
    ) == 1

    session.refresh_from_db()
    other_session.refresh_from_db()

    assert session.revoked_at is None
    assert other_session.revoked_at is not None


# TEST-534
def test_revoke_all_sessions_isolates_users(
    session,
    user,
    other_user,
):
    create_user_session(
        user=user,
        session_key="second-device",
    )

    independent_session = create_user_session(
        user=other_user,
        session_key="independent-device",
    )

    assert revoke_all_sessions(user=user) == 2

    assert not UserSession.objects.filter(
        user=user,
        revoked_at__isnull=True,
    ).exists()

    independent_session.refresh_from_db()

    assert independent_session.revoked_at is None
