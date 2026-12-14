import asyncio

import pytest
from django.contrib.auth import (
    aauthenticate,
    authenticate,
    get_user_model,
)
from django.urls import reverse
from django.utils import timezone


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="SecurityCustodes",
        email="security@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def admin():
    return User.objects.create_superuser(
        username="SecurityAdmin",
        email="admin@example.com",
        password=PASSWORD,
    )


# TEST-364
def test_unverified_active_user_cannot_authenticate(user):
    user.email_verified_at = None
    user.save(update_fields=["email_verified_at"])

    assert authenticate(
        username=user.username,
        password=PASSWORD,
    ) is None


# TEST-365
def test_verified_active_user_can_authenticate(user):
    assert authenticate(
        username=user.username,
        password=PASSWORD,
    ) == user


# TEST-366
def test_verified_inactive_user_cannot_authenticate(user):
    user.is_active = False
    user.save(update_fields=["is_active"])

    assert authenticate(
        username=user.username,
        password=PASSWORD,
    ) is None


# TEST-367
def test_unverified_superuser_rejected_in_test(admin):
    assert authenticate(
        username=admin.username,
        password=PASSWORD,
    ) is None


# TEST-368
def test_verified_superuser_can_authenticate(admin):
    admin.email_verified_at = timezone.now()
    admin.save(update_fields=["email_verified_at"])

    assert authenticate(
        username=admin.username,
        password=PASSWORD,
    ) == admin


# TEST-369
def test_dev_superuser_exception(admin, settings):
    settings.ALLOW_UNVERIFIED_DEV_SUPERUSER = True
    settings.DEBUG = True

    assert authenticate(
        username=admin.username,
        password=PASSWORD,
    ) == admin


# TEST-370
def test_dev_exception_requires_debug(admin, settings):
    settings.ALLOW_UNVERIFIED_DEV_SUPERUSER = True
    settings.DEBUG = False

    assert authenticate(
        username=admin.username,
        password=PASSWORD,
    ) is None


# TEST-371
def test_dev_exception_excludes_regular_users(
    user,
    settings,
):
    settings.ALLOW_UNVERIFIED_DEV_SUPERUSER = True
    settings.DEBUG = True

    user.email_verified_at = None
    user.save(update_fields=["email_verified_at"])

    assert authenticate(
        username=user.username,
        password=PASSWORD,
    ) is None


# TEST-372
def test_prod_rejects_unverified_superuser(
    admin,
    settings,
):
    settings.ALLOW_UNVERIFIED_DEV_SUPERUSER = False
    settings.DEBUG = False

    assert authenticate(
        username=admin.username,
        password=PASSWORD,
    ) is None


# TEST-373
def test_existing_session_rejected_after_email_unverified(
    client,
    user,
):
    client.force_login(user)

    user.email_verified_at = None
    user.save(update_fields=["email_verified_at"])

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")


# TEST-374
@pytest.mark.django_db(transaction=True)
def test_async_authentication_case_insensitive(user):
    result = asyncio.run(
        aauthenticate(
            username="SECURITYCUSTODES",
            password=PASSWORD,
        )
    )

    assert result == user


# TEST-375
@pytest.mark.django_db(transaction=True)
def test_async_authentication_rejects_unverified_user(user):
    user.email_verified_at = None
    user.save(update_fields=["email_verified_at"])

    result = asyncio.run(
        aauthenticate(
            username=user.username,
            password=PASSWORD,
        )
    )

    assert result is None


# TEST-376
@pytest.mark.django_db(transaction=True)
def test_async_authentication_rejects_unknown_user():
    result = asyncio.run(
        aauthenticate(
            username="UnknownCustodes",
            password=PASSWORD,
        )
    )

    assert result is None


# TEST-377
@pytest.mark.django_db(transaction=True)
def test_async_authentication_rejects_wrong_password(user):
    result = asyncio.run(
        aauthenticate(
            username=user.username,
            password="incorrect password",
        )
    )

    assert result is None
