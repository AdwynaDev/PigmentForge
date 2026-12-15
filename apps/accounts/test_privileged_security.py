from datetime import timedelta
from unittest.mock import patch

import pytest

from django.contrib.auth import (
    SESSION_KEY,
    get_user_model,
)
from django.contrib.auth.models import Group
from django.urls import reverse
from django.utils import timezone

from .backends import CaseInsensitiveModelBackend
from .secure_admin import secure_admin_site
from .session_models import UserSession
from .session_policy import (
    is_privileged_user,
    get_session_policy,
    STANDARD_SESSION_POLICY,
    REMEMBERED_SESSION_POLICY,
    PRIVILEGED_SESSION_POLICY,
)
from .two_factor_models import (
    TwoFactorSettings,
    TwoFactorChallenge,
)
from .two_factor_session import (
    TWO_FACTOR_SESSION_KEY,
)


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"
OTP = "123456"

PRIVILEGED_ROLES = [
    "staff",
    "superuser",
    "Administrators",
    "Moderators",
]


@pytest.fixture
def user():
    return User.objects.create_user(
        username="AdminShield",
        email="admin-shield@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


def assign_role(user, role):
    if role == "staff":
        user.is_staff = True
        user.save(update_fields=["is_staff"])

    elif role == "superuser":
        user.is_superuser = True
        user.is_staff = True

        user.save(
            update_fields=[
                "is_superuser",
                "is_staff",
            ]
        )

    else:
        group, created = Group.objects.get_or_create(
            name=role
        )

        user.groups.add(group)


def configure_two_factor(user):
    return TwoFactorSettings.objects.create(
        user=user,
        enabled=True,
        enabled_at=timezone.now(),
    )


def login_account(
    client,
    user,
    remember_me=False,
):
    data = {
        "username": user.username,
        "password": PASSWORD,
    }

    if remember_me:
        data["remember_me"] = "on"

    with patch(
        "apps.accounts.two_factor_challenges."
        "generate_two_factor_code",
        return_value=OTP,
    ):
        response = client.post(
            reverse("accounts:login"),
            data,
        )

    if response.status_code == 302:
        if response.url == reverse(
            "accounts:two_factor_login"
        ):
            response = client.post(
                reverse("accounts:two_factor_login"),
                {"code": OTP},
            )

    return response


@pytest.fixture
def admin_client(client, user):
    assign_role(user, "superuser")
    configure_two_factor(user)

    response = login_account(client, user)

    assert response.status_code == 302
    assert SESSION_KEY in client.session
    assert TWO_FACTOR_SESSION_KEY in client.session

    return client


# TEST-899
def test_ordinary_user_is_not_privileged(user):
    assert not is_privileged_user(user)


# TEST-900
@pytest.mark.parametrize(
    "role",
    PRIVILEGED_ROLES,
)
def test_privileged_role_detection(user, role):
    assign_role(user, role)

    assert is_privileged_user(user)


# TEST-901
def test_unrelated_group_is_not_privileged(user):
    group = Group.objects.create(
        name="PaintingClub"
    )

    user.groups.add(group)

    assert not is_privileged_user(user)


# TEST-902
def test_standard_session_policy(user):
    policy = get_session_policy(user)

    assert policy == STANDARD_SESSION_POLICY
    assert policy.idle_timeout == timedelta(hours=24)
    assert policy.absolute_timeout == timedelta(days=7)
    assert policy.remember_me is False


# TEST-903
def test_remembered_session_policy(user):
    policy = get_session_policy(
        user,
        remember_me=True,
    )

    assert policy == REMEMBERED_SESSION_POLICY
    assert policy.idle_timeout == timedelta(days=7)
    assert policy.absolute_timeout == timedelta(days=30)
    assert policy.remember_me is True


# TEST-904
@pytest.mark.parametrize(
    "role",
    PRIVILEGED_ROLES,
)
@pytest.mark.parametrize(
    "remember_me",
    [True, False],
)
def test_privileged_session_policy(
    user,
    role,
    remember_me,
):
    assign_role(user, role)

    policy = get_session_policy(
        user,
        remember_me=remember_me,
    )

    assert policy == PRIVILEGED_SESSION_POLICY

    assert policy.idle_timeout == timedelta(
        minutes=30
    )

    assert policy.absolute_timeout == timedelta(
        hours=12
    )

    assert policy.remember_me is False


# TEST-905
@pytest.mark.parametrize(
    "remember_me",
    [None, 1, "true", "on", [], {}],
)
def test_remember_me_requires_boolean_true(
    user,
    remember_me,
):
    assert get_session_policy(
        user,
        remember_me=remember_me,
    ) == STANDARD_SESSION_POLICY


# TEST-906
def test_anonymous_admin_access_is_rejected(client):
    response = client.get(
        reverse("admin:index")
    )

    assert response.status_code == 302
    assert reverse("admin:login") in response.url


# TEST-907
def test_admin_login_redirects_to_site_login(client):
    response = client.get(
        reverse("admin:login")
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")


# TEST-908
def test_admin_login_cannot_bypass_site_login(
    client,
    user,
):
    assign_role(user, "superuser")
    configure_two_factor(user)

    response = client.post(
        reverse("admin:login"),
        {
            "username": user.username,
            "password": PASSWORD,
        },
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")
    assert SESSION_KEY not in client.session


# TEST-909
def test_ordinary_user_cannot_access_admin(
    client,
    user,
):
    login_account(client, user)

    response = client.get(
        reverse("admin:index")
    )

    assert response.status_code == 302


# TEST-910
def test_verified_ordinary_user_cannot_access_admin(
    client,
    user,
):
    configure_two_factor(user)

    login_account(client, user)

    response = client.get(
        reverse("admin:index")
    )

    assert response.status_code == 302


# TEST-911
@pytest.mark.parametrize(
    "role",
    PRIVILEGED_ROLES,
)
def test_privileged_user_requires_enrollment(
    client,
    user,
    role,
):
    assign_role(user, role)

    login_account(client, user)

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 302

    assert response.url == reverse(
        "accounts:two_factor_settings"
    )


# TEST-912
@pytest.mark.parametrize(
    "route",
    [
        "accounts:dashboard",
        "accounts:account_overview",
        "accounts:security_settings",
        "accounts:connected_devices",
        "accounts:change_password",
        "accounts:change_email",
        "accounts:change_username",
        "core:home",
        "admin:index",
    ],
)
def test_unenrolled_admin_is_restricted(
    client,
    user,
    route,
):
    assign_role(user, "superuser")

    login_account(client, user)

    response = client.get(reverse(route))

    assert response.status_code == 302

    assert response.url == reverse(
        "accounts:two_factor_settings"
    )


# TEST-913
def test_unenrolled_admin_can_open_enrollment(
    client,
    user,
):
    assign_role(user, "superuser")

    login_account(client, user)

    response = client.get(
        reverse("accounts:two_factor_settings")
    )

    assert response.status_code == 200
    assert response.context["enabled"] is False
    assert response.context["privileged"] is True
    assert response.context["can_manage"] is True


# TEST-914
def test_unenrolled_admin_can_logout(
    client,
    user,
):
    assign_role(user, "superuser")

    login_account(client, user)

    response = client.post(
        reverse("accounts:logout")
    )

    assert response.status_code == 302
    assert SESSION_KEY not in client.session


# TEST-915
def test_unenrolled_admin_can_activate_two_factor(
    client,
    user,
):
    assign_role(user, "superuser")

    login_account(client, user)

    with patch(
        "apps.accounts.two_factor_challenges."
        "generate_two_factor_code",
        return_value=OTP,
    ):
        response = client.post(
            reverse("accounts:two_factor_settings"),
            {"current_password": PASSWORD},
        )

    assert response.url == reverse(
        "accounts:two_factor_manage_verify"
    )

    response = client.post(
        reverse("accounts:two_factor_manage_verify"),
        {"code": OTP},
    )

    assert response.status_code == 200

    assert TwoFactorSettings.objects.get(
        user=user
    ).enabled is True

    response = client.get(
        reverse("admin:index")
    )

    assert response.status_code == 200


# TEST-916
def test_verified_superuser_can_access_admin(
    admin_client,
):
    response = admin_client.get(
        reverse("admin:index")
    )

    assert response.status_code == 200


# TEST-917
def test_verified_admin_login_redirects_to_index(
    admin_client,
):
    response = admin_client.get(
        reverse("admin:login")
    )

    assert response.status_code == 302
    assert response.url == reverse("admin:index")


# TEST-918
def test_admin_password_change_uses_secure_workflow(
    admin_client,
):
    response = admin_client.get(
        reverse("admin:password_change")
    )

    assert response.status_code == 302

    assert response.url == reverse(
        "accounts:change_password"
    )


# TEST-919
def test_admin_cannot_disable_two_factor(
    admin_client,
    user,
):
    response = admin_client.get(
        reverse("accounts:two_factor_settings")
    )

    assert response.context["enabled"] is True
    assert response.context["privileged"] is True
    assert response.context["can_manage"] is False

    challenge_count = (
        TwoFactorChallenge.objects.filter(
            user=user
        ).count()
    )

    response = admin_client.post(
        reverse("accounts:two_factor_settings"),
        {"current_password": PASSWORD},
    )

    assert response.status_code == 200

    assert TwoFactorSettings.objects.get(
        user=user
    ).enabled is True

    assert TwoFactorChallenge.objects.filter(
        user=user
    ).count() == challenge_count


# TEST-920
def test_admin_session_without_proof_is_rejected(
    admin_client,
):
    session = admin_client.session

    session.pop(TWO_FACTOR_SESSION_KEY)
    session.save()

    response = admin_client.get(
        reverse("admin:index")
    )

    assert response.status_code == 302
    assert SESSION_KEY not in admin_client.session


# TEST-921
def test_revoked_admin_session_is_rejected(
    admin_client,
    user,
):
    UserSession.objects.filter(
        user=user
    ).update(
        revoked_at=timezone.now(),
    )

    response = admin_client.get(
        reverse("admin:index")
    )

    assert response.status_code == 302
    assert SESSION_KEY not in admin_client.session


# TEST-922
def test_deactivated_admin_is_rejected(
    admin_client,
    user,
):
    user.is_active = False
    user.save(update_fields=["is_active"])

    response = admin_client.get(
        reverse("admin:index")
    )

    assert response.status_code == 302


# TEST-923
def test_unverified_admin_is_rejected(
    admin_client,
    user,
):
    user.email_verified_at = None
    user.save(update_fields=["email_verified_at"])

    response = admin_client.get(
        reverse("admin:index")
    )

    assert response.status_code == 302


# TEST-924
def test_staff_without_superuser_can_access_admin(
    client,
    user,
):
    assign_role(user, "staff")
    configure_two_factor(user)

    login_account(client, user)

    response = client.get(
        reverse("admin:index")
    )

    assert response.status_code == 200


# TEST-925
@pytest.mark.parametrize(
    "role",
    ["Administrators", "Moderators"],
)
def test_group_role_alone_does_not_grant_django_admin(
    client,
    user,
    role,
):
    assign_role(user, role)
    configure_two_factor(user)

    login_account(client, user)

    response = client.get(
        reverse("admin:index")
    )

    assert response.status_code == 302


# TEST-926
def test_removing_staff_revokes_admin_access(
    admin_client,
    user,
):
    user.is_staff = False
    user.is_superuser = False

    user.save(
        update_fields=[
            "is_staff",
            "is_superuser",
        ]
    )

    response = admin_client.get(
        reverse("admin:index")
    )

    assert response.status_code == 302


# TEST-927
def test_admin_remember_me_is_ignored(
    client,
    user,
):
    assign_role(user, "superuser")
    configure_two_factor(user)

    login_account(
        client,
        user,
        remember_me=True,
    )

    registry = UserSession.objects.get(
        user=user,
        revoked_at__isnull=True,
    )

    assert registry.remember_me is False

    assert (
        registry.absolute_expires_at
        - registry.created_at
    ) == timedelta(hours=12)


# TEST-928
@pytest.mark.parametrize(
    "role",
    PRIVILEGED_ROLES,
)
def test_promotion_requires_two_factor(
    client,
    user,
    role,
):
    login_account(client, user)

    assign_role(user, role)

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 302

    assert response.url == reverse(
        "accounts:two_factor_settings"
    )


# TEST-929
def test_promoted_session_uses_shorter_idle_timeout(
    client,
    user,
):
    login_account(
        client,
        user,
        remember_me=True,
    )

    registry = UserSession.objects.get(
        user=user,
        revoked_at__isnull=True,
    )

    registry.created_at -= timedelta(hours=1)
    registry.last_activity_at -= timedelta(
        minutes=31
    )

    registry.save(
        update_fields=[
            "created_at",
            "last_activity_at",
        ]
    )

    assign_role(user, "staff")

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.url == reverse("accounts:login")
    assert SESSION_KEY not in client.session


# TEST-930
def test_privileged_absolute_expiration_is_enforced(
    admin_client,
    user,
):
    registry = UserSession.objects.get(
        user=user,
        revoked_at__isnull=True,
    )

    registry.created_at -= timedelta(hours=13)
    registry.absolute_expires_at -= timedelta(
        hours=13
    )

    registry.save(
        update_fields=[
            "created_at",
            "absolute_expires_at",
        ]
    )

    response = admin_client.get(
        reverse("admin:index")
    )

    assert response.status_code == 302
    assert SESSION_KEY not in admin_client.session


# TEST-931
def test_admin_permission_checks_valid_registry(
    admin_client,
    user,
):
    response = admin_client.get(
        reverse("admin:index")
    )

    request = response.wsgi_request

    assert secure_admin_site.has_permission(request)

    UserSession.objects.filter(
        user=user
    ).update(
        revoked_at=timezone.now(),
    )

    assert not secure_admin_site.has_permission(
        request
    )


# TEST-932
def test_admin_permission_checks_verified_email(
    admin_client,
):
    response = admin_client.get(
        reverse("admin:index")
    )

    request = response.wsgi_request

    request.user.email_verified_at = None

    assert not secure_admin_site.has_permission(
        request
    )


# TEST-933
@pytest.mark.parametrize(
    "debug,exception_enabled,expected",
    [
        (False, False, False),
        (False, True, False),
        (True, False, False),
        (True, True, True),
    ],
)
def test_dev_superuser_exception_is_restricted(
    user,
    settings,
    debug,
    exception_enabled,
    expected,
):
    assign_role(user, "superuser")

    user.email_verified_at = None

    user.save(
        update_fields=["email_verified_at"]
    )

    settings.DEBUG = debug

    settings.ALLOW_UNVERIFIED_DEV_SUPERUSER = (
        exception_enabled
    )

    backend = CaseInsensitiveModelBackend()

    assert backend.user_can_authenticate(
        user
    ) is expected


# TEST-934
def test_dev_exception_does_not_apply_to_staff(
    user,
    settings,
):
    assign_role(user, "staff")

    user.email_verified_at = None

    settings.DEBUG = True
    settings.ALLOW_UNVERIFIED_DEV_SUPERUSER = True

    backend = CaseInsensitiveModelBackend()

    assert not backend.user_can_authenticate(user)


# TEST-935
def test_dev_exception_does_not_allow_inactive_admin(
    user,
    settings,
):
    assign_role(user, "superuser")

    user.email_verified_at = None
    user.is_active = False

    settings.DEBUG = True
    settings.ALLOW_UNVERIFIED_DEV_SUPERUSER = True

    backend = CaseInsensitiveModelBackend()

    assert not backend.user_can_authenticate(user)


# TEST-936
def test_admin_page_is_not_cached(admin_client):
    response = admin_client.get(
        reverse("admin:index")
    )

    assert "no-store" in response["Cache-Control"]
