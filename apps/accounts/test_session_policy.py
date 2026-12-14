from dataclasses import FrozenInstanceError
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.utils import timezone

from .session_policy import (
    PRIVILEGED_SESSION_POLICY,
    REMEMBERED_SESSION_POLICY,
    STANDARD_SESSION_POLICY,
    get_session_policy,
    is_privileged_user,
)


pytestmark = pytest.mark.django_db

User = get_user_model()


@pytest.fixture
def user():
    return User.objects.create_user(
        username="SessionCustodes",
        email="session@example.com",
        password="the forge awakens beneath distant stars",
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


# TEST-486
def test_standard_idle_timeout():
    assert (
        STANDARD_SESSION_POLICY.idle_timeout
        == timedelta(hours=24)
    )


# TEST-487
def test_standard_absolute_timeout():
    assert (
        STANDARD_SESSION_POLICY.absolute_timeout
        == timedelta(days=7)
    )


# TEST-488
def test_remembered_idle_timeout():
    assert (
        REMEMBERED_SESSION_POLICY.idle_timeout
        == timedelta(days=7)
    )


# TEST-489
def test_remembered_absolute_timeout():
    assert (
        REMEMBERED_SESSION_POLICY.absolute_timeout
        == timedelta(days=30)
    )


# TEST-490
def test_privileged_idle_timeout():
    assert (
        PRIVILEGED_SESSION_POLICY.idle_timeout
        == timedelta(minutes=30)
    )


# TEST-491
def test_privileged_absolute_timeout():
    assert (
        PRIVILEGED_SESSION_POLICY.absolute_timeout
        == timedelta(hours=12)
    )


# TEST-492
def test_standard_user_policy(user):
    assert not is_privileged_user(user)

    assert (
        get_session_policy(user)
        == STANDARD_SESSION_POLICY
    )


# TEST-493
def test_remembered_user_policy(user):
    assert (
        get_session_policy(user, remember_me=True)
        == REMEMBERED_SESSION_POLICY
    )


# TEST-494
def test_staff_cannot_use_remember_me(user):
    user.is_staff = True

    assert (
        get_session_policy(user, remember_me=True)
        == PRIVILEGED_SESSION_POLICY
    )


# TEST-495
def test_superuser_cannot_use_remember_me(user):
    user.is_superuser = True

    assert (
        get_session_policy(user, remember_me=True)
        == PRIVILEGED_SESSION_POLICY
    )


# TEST-496
@pytest.mark.parametrize(
    "group_name",
    [
        "Administrators",
        "Moderators",
    ],
)
def test_privileged_group_policy(user, group_name):
    group = Group.objects.create(name=group_name)

    user.groups.add(group)

    assert (
        get_session_policy(user, remember_me=True)
        == PRIVILEGED_SESSION_POLICY
    )


# TEST-497
def test_unprivileged_group_policy(user):
    group = Group.objects.create(
        name="CommunityMembers"
    )

    user.groups.add(group)

    assert (
        get_session_policy(user)
        == STANDARD_SESSION_POLICY
    )


# TEST-498
def test_session_policy_is_immutable():
    with pytest.raises(FrozenInstanceError):
        STANDARD_SESSION_POLICY.remember_me = True


# TEST-499
def test_non_boolean_remember_me_is_rejected(user):
    assert (
        get_session_policy(user, remember_me="true")
        == STANDARD_SESSION_POLICY
    )
