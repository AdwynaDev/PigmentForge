from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from .activation_models import EmailVerificationToken


pytestmark = pytest.mark.django_db

User = get_user_model()


@pytest.fixture
def user():
    return User.objects.create_user(
        username="DatabaseCustodes",
        email="database@example.com",
        password="the forge awakens beneath distant stars",
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def token_data(user):
    now = timezone.now()

    return {
        "user": user,
        "email": user.email,
        "token_hash": "a" * 64,
        "created_at": now,
        "expires_at": now + timedelta(hours=24),
    }


def assert_database_rejection(data):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            EmailVerificationToken.objects.create(
                **data
            )


# TEST-280
def test_database_accepts_valid_token(token_data):
    token = EmailVerificationToken.objects.create(
        **token_data
    )

    assert token.pk is not None
    assert token.is_usable is True


# TEST-281
@pytest.mark.parametrize(
    "invalid_hash",
    [
        "a" * 63,
        "G" * 64,
        "A" * 64,
        "",
    ],
)
def test_database_rejects_invalid_hash(
    token_data,
    invalid_hash,
):
    token_data["token_hash"] = invalid_hash

    assert_database_rejection(token_data)


# TEST-282
def test_database_rejects_invalid_expiration(token_data):
    token_data["expires_at"] = token_data["created_at"]

    assert_database_rejection(token_data)


# TEST-283
def test_database_rejects_used_and_revoked_token(token_data):
    token_data["used_at"] = token_data["created_at"]
    token_data["revoked_at"] = token_data["created_at"]

    assert_database_rejection(token_data)


# TEST-284
def test_database_rejects_usage_before_creation(token_data):
    token_data["used_at"] = (
        token_data["created_at"]
        - timedelta(seconds=1)
    )

    assert_database_rejection(token_data)


# TEST-285
def test_database_rejects_usage_at_expiration(token_data):
    token_data["used_at"] = token_data["expires_at"]

    assert_database_rejection(token_data)


# TEST-286
def test_database_rejects_early_revocation(token_data):
    token_data["revoked_at"] = (
        token_data["created_at"]
        - timedelta(seconds=1)
    )

    assert_database_rejection(token_data)


# TEST-287
def test_database_rejects_duplicate_hash(token_data):
    token = EmailVerificationToken.objects.create(
        **token_data
    )

    token.revoked_at = timezone.now()

    token.save(
        update_fields=["revoked_at"]
    )

    assert_database_rejection(token_data)


# TEST-288
def test_database_rejects_second_pending_token(token_data):
    EmailVerificationToken.objects.create(
        **token_data
    )

    token_data["token_hash"] = "b" * 64

    assert_database_rejection(token_data)


# TEST-289
def test_database_accepts_replacement_after_revocation(
    token_data,
):
    token = EmailVerificationToken.objects.create(
        **token_data
    )

    token.revoked_at = timezone.now()

    token.save(
        update_fields=["revoked_at"]
    )

    token_data["token_hash"] = "b" * 64

    replacement = EmailVerificationToken.objects.create(
        **token_data
    )

    assert replacement.pk != token.pk

    assert EmailVerificationToken.objects.count() == 2


# TEST-290
def test_user_deletion_removes_associated_tokens(
    user,
    token_data,
):
    EmailVerificationToken.objects.create(
        **token_data
    )

    user.delete()

    assert EmailVerificationToken.objects.count() == 0
