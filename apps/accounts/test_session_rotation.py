from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.utils import timezone

from .session_models import UserSession
from .session_rotation import rotate_registered_session
from .session_security import (
    create_user_session,
    hash_session_key,
    validate_and_touch_session,
)


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"

OLD_KEY = "original-session-key"
NEW_KEY = "rotated-session-key"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="RotationCustodes",
        email="rotation@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def other_user():
    return User.objects.create_user(
        username="OtherRotation",
        email="otherrotation@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def session(user):
    return create_user_session(
        user=user,
        session_key=OLD_KEY,
        remember_me=True,
    )


def rotate(user, old_key=OLD_KEY, new_key=NEW_KEY):
    return rotate_registered_session(
        user=user,
        old_session_key=old_key,
        new_session_key=new_key,
    )


# TEST-590
def test_session_rotation_succeeds(user, session):
    assert rotate(user)

    session.refresh_from_db()

    assert session.session_key_hash == hash_session_key(
        NEW_KEY
    )


# TEST-591
def test_rotation_preserves_session_identity(user, session):
    original_id = session.pk

    assert rotate(user)

    assert UserSession.objects.filter(
        user=user
    ).count() == 1

    assert UserSession.objects.get(
        user=user
    ).pk == original_id


# TEST-592
def test_rotation_preserves_creation_date(user, session):
    original_date = session.created_at

    assert rotate(user)

    session.refresh_from_db()

    assert session.created_at == original_date


# TEST-593
def test_rotation_preserves_absolute_expiration(
    user,
    session,
):
    original_expiration = session.absolute_expires_at

    assert rotate(user)

    session.refresh_from_db()

    assert (
        session.absolute_expires_at
        == original_expiration
    )


# TEST-594
def test_rotation_preserves_remember_me(user, session):
    assert rotate(user)

    session.refresh_from_db()

    assert session.remember_me is True


# TEST-595
def test_rotation_preserves_last_activity(user, session):
    original_activity = session.last_activity_at

    assert rotate(user)

    session.refresh_from_db()

    assert session.last_activity_at == original_activity


# TEST-596
def test_old_key_rejected_after_rotation(user, session):
    assert rotate(user)

    assert not validate_and_touch_session(
        user=user,
        session_key=OLD_KEY,
    )


# TEST-597
def test_new_key_accepted_after_rotation(user, session):
    assert rotate(user)

    assert validate_and_touch_session(
        user=user,
        session_key=NEW_KEY,
    )


# TEST-598
def test_unknown_old_key_rejected(user):
    assert not rotate(user)


# TEST-599
def test_other_user_cannot_rotate_session(
    other_user,
    session,
):
    assert not rotate(other_user)

    session.refresh_from_db()

    assert session.session_key_hash == hash_session_key(
        OLD_KEY
    )


# TEST-600
def test_revoked_session_cannot_rotate(user, session):
    session.revoked_at = timezone.now()
    session.save(update_fields=["revoked_at"])

    assert not rotate(user)


# TEST-601
def test_expired_session_cannot_rotate(user, session):
    now = timezone.now()

    UserSession.objects.filter(pk=session.pk).update(
        created_at=now - timedelta(days=31),
        last_activity_at=now - timedelta(days=2),
        absolute_expires_at=now - timedelta(days=1),
    )

    assert not rotate(user)


# TEST-602
def test_idle_expired_session_cannot_rotate(user, session):
    now = timezone.now()

    UserSession.objects.filter(pk=session.pk).update(
        created_at=now - timedelta(days=10),
        last_activity_at=now - timedelta(days=8),
        absolute_expires_at=now + timedelta(days=20),
    )

    assert not rotate(user)


# TEST-603
def test_inactive_user_cannot_rotate(user, session):
    user.is_active = False

    assert not rotate(user)


# TEST-604
def test_anonymous_user_cannot_rotate(session):
    assert not rotate(AnonymousUser())


# TEST-605
def test_identical_keys_rejected(user, session):
    assert not rotate(
        user,
        new_key=OLD_KEY,
    )


# TEST-606
@pytest.mark.parametrize(
    "invalid_key",
    [None, "", 123, True],
)
def test_invalid_old_key_rejected(
    user,
    session,
    invalid_key,
):
    assert not rotate(
        user,
        old_key=invalid_key,
    )


# TEST-607
@pytest.mark.parametrize(
    "invalid_key",
    [None, "", 123, True],
)
def test_invalid_new_key_rejected(
    user,
    session,
    invalid_key,
):
    assert not rotate(
        user,
        new_key=invalid_key,
    )


# TEST-608
def test_existing_target_key_rejected(user, session):
    second = create_user_session(
        user=user,
        session_key=NEW_KEY,
    )

    assert not rotate(user)

    session.refresh_from_db()
    second.refresh_from_db()

    assert session.session_key_hash == hash_session_key(
        OLD_KEY
    )

    assert second.session_key_hash == hash_session_key(
        NEW_KEY
    )


# TEST-609
def test_other_users_target_key_rejected(
    user,
    other_user,
    session,
):
    create_user_session(
        user=other_user,
        session_key=NEW_KEY,
    )

    assert not rotate(user)


# TEST-610
def test_old_key_cannot_be_reused(user, session):
    assert rotate(user)

    assert not rotate(
        user,
        old_key=OLD_KEY,
        new_key="third-session-key",
    )


# TEST-611
def test_multiple_successive_rotations(user, session):
    assert rotate(user)

    assert rotate(
        user,
        old_key=NEW_KEY,
        new_key="third-session-key",
    )

    session.refresh_from_db()

    assert session.session_key_hash == hash_session_key(
        "third-session-key"
    )

    assert UserSession.objects.filter(
        user=user
    ).count() == 1
