from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone

from .activation import (
    activate_user,
    hash_token,
    issue_verification_token,
)
from .activation_models import EmailVerificationToken


pytestmark = pytest.mark.django_db

User = get_user_model()


@pytest.fixture
def user():
    return User.objects.create_user(
        username="ActivationCustodes",
        email="activation@example.com",
        password="the forge awakens beneath distant stars",
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def raw_token(user):
    return issue_verification_token(user=user)


def age_token(token, duration):
    token.created_at -= duration
    token.expires_at -= duration

    token.save(
        update_fields=[
            "created_at",
            "expires_at",
        ]
    )


# TEST-260
def test_token_generation(user):
    raw_token = issue_verification_token(user=user)

    assert len(raw_token) == 43
    assert EmailVerificationToken.objects.count() == 1


# TEST-261
def test_token_is_stored_as_hash(user, raw_token):
    token = EmailVerificationToken.objects.get(user=user)

    assert token.token_hash == hash_token(raw_token)
    assert token.token_hash != raw_token
    assert len(token.token_hash) == 64


# TEST-262
def test_token_lifetime(user, raw_token):
    token = EmailVerificationToken.objects.get(user=user)

    assert (
        token.expires_at - token.created_at
        == timedelta(hours=24)
    )


# TEST-263
def test_token_email_binding(user, raw_token):
    token = EmailVerificationToken.objects.get(user=user)

    assert token.email == user.email


# TEST-264
def test_new_token_is_usable(user, raw_token):
    token = EmailVerificationToken.objects.get(user=user)

    assert token.is_usable is True
    assert token.is_expired is False


# TEST-265
def test_successful_activation(user, raw_token):
    activate_user(raw_token=raw_token)

    user.refresh_from_db()

    assert user.is_active is True
    assert user.email_verified_at is not None


# TEST-266
def test_activation_marks_token_as_used(user, raw_token):
    activate_user(raw_token=raw_token)

    token = EmailVerificationToken.objects.get(user=user)

    assert token.used_at is not None
    assert token.is_usable is False
    assert token.revoked_at is None


# TEST-267
def test_token_cannot_be_reused(user, raw_token):
    activate_user(raw_token=raw_token)

    with pytest.raises(ValidationError) as error:
        activate_user(raw_token=raw_token)

    assert error.value.code == "invalid_activation_token"


# TEST-268
def test_expired_token_rejected(user, raw_token):
    token = EmailVerificationToken.objects.get(user=user)

    age_token(
        token,
        timedelta(hours=25),
    )

    with pytest.raises(ValidationError):
        activate_user(raw_token=raw_token)

    user.refresh_from_db()

    assert user.is_active is False


# TEST-269
def test_unknown_token_rejected():
    with pytest.raises(ValidationError) as error:
        activate_user(raw_token="A" * 43)

    assert error.value.code == "invalid_activation_token"


# TEST-270
@pytest.mark.parametrize(
    "invalid_token",
    [
        "",
        "invalid",
        None,
        "!" * 43,
    ],
)
def test_invalid_token_format_rejected(invalid_token):
    with pytest.raises(ValidationError) as error:
        activate_user(raw_token=invalid_token)

    assert error.value.code == "invalid_activation_token"


# TEST-271
def test_resend_cooldown(user, raw_token):
    with pytest.raises(ValidationError) as error:
        issue_verification_token(user=user)

    assert error.value.code == "activation_cooldown"

    assert EmailVerificationToken.objects.count() == 1


# TEST-272
def test_resend_after_cooldown(user, raw_token):
    token = EmailVerificationToken.objects.get(user=user)

    age_token(
        token,
        timedelta(seconds=61),
    )

    new_token = issue_verification_token(user=user)

    assert new_token != raw_token
    assert EmailVerificationToken.objects.count() == 2


# TEST-273
def test_resend_revokes_previous_token(user, raw_token):
    token = EmailVerificationToken.objects.get(user=user)

    age_token(
        token,
        timedelta(seconds=61),
    )

    issue_verification_token(user=user)

    token.refresh_from_db()

    assert token.revoked_at is not None
    assert token.is_usable is False


# TEST-274
def test_revoked_token_cannot_activate(user, raw_token):
    token = EmailVerificationToken.objects.get(user=user)

    age_token(
        token,
        timedelta(seconds=61),
    )

    issue_verification_token(user=user)

    with pytest.raises(ValidationError):
        activate_user(raw_token=raw_token)

    user.refresh_from_db()

    assert user.is_active is False


# TEST-275
def test_hourly_rate_limit(user):
    for index in range(5):
        issue_verification_token(user=user)

        token = EmailVerificationToken.objects.get(
            user=user,
            used_at__isnull=True,
            revoked_at__isnull=True,
        )

        age_token(
            token,
            timedelta(minutes=10 - index),
        )

    with pytest.raises(ValidationError) as error:
        issue_verification_token(user=user)

    assert error.value.code == "activation_rate_limit"
    assert EmailVerificationToken.objects.count() == 5


# TEST-276
def test_active_user_cannot_request_token(user):
    user.is_active = True

    user.save(
        update_fields=["is_active"]
    )

    with pytest.raises(ValidationError) as error:
        issue_verification_token(user=user)

    assert error.value.code == "activation_not_allowed"


# TEST-277
def test_changed_email_invalidates_token(user, raw_token):
    user.email = "changed@example.com"

    user.save(
        update_fields=["email"]
    )

    with pytest.raises(ValidationError):
        activate_user(raw_token=raw_token)

    user.refresh_from_db()

    assert user.is_active is False


# TEST-278
def test_unconfirmed_age_prevents_activation(user, raw_token):
    user.age_confirmed_at = None

    user.save(
        update_fields=["age_confirmed_at"]
    )

    with pytest.raises(ValidationError):
        activate_user(raw_token=raw_token)

    user.refresh_from_db()

    assert user.is_active is False


# TEST-279
def test_activation_does_not_grant_privileges(user, raw_token):
    activate_user(raw_token=raw_token)

    user.refresh_from_db()

    assert user.is_staff is False
    assert user.is_superuser is False
