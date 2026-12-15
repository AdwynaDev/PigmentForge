from copy import deepcopy
from datetime import timedelta
from unittest.mock import patch

import pytest

from django.contrib.auth import (
    SESSION_KEY,
    get_user_model,
)
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.models import Session
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .reauthentication import (
    confirm_identity,
    has_recent_reauthentication,
)
from .session_models import UserSession
from .session_native import rotate_current_session
from .session_security import hash_session_key
from .two_factor_models import TwoFactorSettings
from .two_factor_session import (
    TWO_FACTOR_SESSION_KEY,
    clear_two_factor_proof,
    get_enabled_configuration,
    has_verified_two_factor_session,
    mark_two_factor_verified,
)


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"
OTP = "123456"


@pytest.fixture
def user():
    account = User.objects.create_user(
        username="SessionShield",
        email="session-shield@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )

    TwoFactorSettings.objects.create(
        user=account,
        enabled=True,
        enabled_at=timezone.now(),
    )

    return account


@pytest.fixture
def authenticated_client(client, user):
    with patch(
        "apps.accounts.two_factor_challenges."
        "generate_two_factor_code",
        return_value=OTP,
    ):
        response = client.post(
            reverse("accounts:login"),
            {
                "username": user.username,
                "password": PASSWORD,
            },
        )

    assert response.url == reverse(
        "accounts:two_factor_login"
    )

    response = client.post(
        reverse("accounts:two_factor_login"),
        {"code": OTP},
    )

    assert response.url == reverse(
        "accounts:dashboard"
    )

    return client


@pytest.fixture
def authenticated_request(authenticated_client):
    response = authenticated_client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 200

    return response.wsgi_request


# TEST-815
def test_enabled_configuration_is_available(user):
    configuration = get_enabled_configuration(user)

    assert configuration is not None
    assert configuration.enabled is True


# TEST-816
def test_anonymous_user_has_no_configuration():
    assert get_enabled_configuration(
        AnonymousUser()
    ) is None


# TEST-817
def test_inactive_user_has_no_configuration(user):
    user.is_active = False
    user.save(update_fields=["is_active"])

    assert get_enabled_configuration(user) is None


# TEST-818
def test_disabled_configuration_is_not_returned(user):
    TwoFactorSettings.objects.filter(
        user=user
    ).update(
        enabled=False,
        enabled_at=None,
    )

    assert get_enabled_configuration(user) is None


# TEST-819
def test_valid_session_proof(authenticated_request):
    assert has_verified_two_factor_session(
        authenticated_request
    ) is True


# TEST-820
def test_proof_has_expected_structure(
    authenticated_request,
):
    proof = authenticated_request.session[
        TWO_FACTOR_SESSION_KEY
    ]

    assert set(proof) == {
        "user_id",
        "session_hash",
        "credential_hash",
        "enabled_at",
    }


# TEST-821
def test_proof_does_not_store_raw_session_key(
    authenticated_request,
):
    proof = authenticated_request.session[
        TWO_FACTOR_SESSION_KEY
    ]

    assert (
        authenticated_request.session.session_key
        not in proof.values()
    )


# TEST-822
def test_clearing_proof_invalidates_session(
    authenticated_request,
):
    clear_two_factor_proof(authenticated_request)

    assert TWO_FACTOR_SESSION_KEY not in (
        authenticated_request.session
    )

    assert not has_verified_two_factor_session(
        authenticated_request
    )


# TEST-823
def test_clearing_proof_is_idempotent(
    authenticated_request,
):
    clear_two_factor_proof(authenticated_request)
    clear_two_factor_proof(authenticated_request)

    assert TWO_FACTOR_SESSION_KEY not in (
        authenticated_request.session
    )


# TEST-824
@pytest.mark.parametrize(
    "proof",
    [
        None,
        "",
        [],
        {},
        True,
        123,
        "invalid-proof",
    ],
)
def test_invalid_proof_structure_is_rejected(
    authenticated_request,
    proof,
):
    authenticated_request.session[
        TWO_FACTOR_SESSION_KEY
    ] = proof

    assert not has_verified_two_factor_session(
        authenticated_request
    )


# TEST-825
@pytest.mark.parametrize(
    "field",
    [
        "user_id",
        "session_hash",
        "credential_hash",
        "enabled_at",
    ],
)
def test_missing_proof_field_is_rejected(
    authenticated_request,
    field,
):
    proof = authenticated_request.session[
        TWO_FACTOR_SESSION_KEY
    ]

    proof.pop(field)

    assert not has_verified_two_factor_session(
        authenticated_request
    )


# TEST-826
@pytest.mark.parametrize(
    "field",
    [
        "user_id",
        "session_hash",
        "credential_hash",
        "enabled_at",
    ],
)
def test_modified_proof_field_is_rejected(
    authenticated_request,
    field,
):
    proof = authenticated_request.session[
        TWO_FACTOR_SESSION_KEY
    ]

    proof[field] = "invalid-value"

    assert not has_verified_two_factor_session(
        authenticated_request
    )


# TEST-827
@pytest.mark.parametrize(
    "value",
    [None, 123, True, [], {}],
)
def test_non_string_proof_field_is_rejected(
    authenticated_request,
    value,
):
    proof = authenticated_request.session[
        TWO_FACTOR_SESSION_KEY
    ]

    proof["session_hash"] = value

    assert not has_verified_two_factor_session(
        authenticated_request
    )


# TEST-828
def test_unexpected_proof_field_is_rejected(
    authenticated_request,
):
    proof = authenticated_request.session[
        TWO_FACTOR_SESSION_KEY
    ]

    proof["unexpected"] = "value"

    assert not has_verified_two_factor_session(
        authenticated_request
    )


# TEST-829
def test_password_change_invalidates_proof(
    authenticated_request,
):
    user = authenticated_request.user

    user.set_password(
        "another password beneath distant stars"
    )

    user.save(update_fields=["password"])

    assert not has_verified_two_factor_session(
        authenticated_request
    )


# TEST-830
def test_email_change_invalidates_proof(
    authenticated_request,
):
    user = authenticated_request.user

    user.email = "changed-shield@example.com"
    user.save(update_fields=["email"])

    assert not has_verified_two_factor_session(
        authenticated_request
    )


# TEST-831
def test_verification_date_invalidates_proof(
    authenticated_request,
):
    user = authenticated_request.user

    user.email_verified_at += timedelta(seconds=1)

    user.save(update_fields=["email_verified_at"])

    assert not has_verified_two_factor_session(
        authenticated_request
    )


# TEST-832
def test_deactivation_invalidates_proof(
    authenticated_request,
):
    user = authenticated_request.user

    user.is_active = False
    user.save(update_fields=["is_active"])

    assert not has_verified_two_factor_session(
        authenticated_request
    )


# TEST-833
def test_disabling_two_factor_invalidates_proof(
    authenticated_request,
):
    TwoFactorSettings.objects.filter(
        user=authenticated_request.user
    ).update(
        enabled=False,
        enabled_at=None,
    )

    assert not has_verified_two_factor_session(
        authenticated_request
    )


# TEST-834
def test_reenrollment_invalidates_old_proof(
    authenticated_request,
):
    configuration = TwoFactorSettings.objects.get(
        user=authenticated_request.user
    )

    configuration.enabled_at += timedelta(seconds=1)

    configuration.save(
        update_fields=["enabled_at"]
    )

    assert not has_verified_two_factor_session(
        authenticated_request
    )


# TEST-835
def test_native_rotation_preserves_valid_proof(
    authenticated_request,
):
    assert rotate_current_session(
        authenticated_request
    ) is True

    assert has_verified_two_factor_session(
        authenticated_request
    ) is True


# TEST-836
def test_rotation_changes_native_session_key(
    authenticated_request,
):
    previous_key = (
        authenticated_request.session.session_key
    )

    assert rotate_current_session(
        authenticated_request
    )

    assert (
        authenticated_request.session.session_key
        != previous_key
    )


# TEST-837
def test_rotation_updates_proof_session_hash(
    authenticated_request,
):
    previous_hash = authenticated_request.session[
        TWO_FACTOR_SESSION_KEY
    ]["session_hash"]

    assert rotate_current_session(
        authenticated_request
    )

    proof = authenticated_request.session[
        TWO_FACTOR_SESSION_KEY
    ]

    assert proof["session_hash"] != previous_hash

    assert proof["session_hash"] == hash_session_key(
        authenticated_request.session.session_key
    )


# TEST-838
def test_rotation_preserves_registry_identity(
    authenticated_request,
):
    user = authenticated_request.user

    registry = UserSession.objects.get(
        user=user,
        revoked_at__isnull=True,
    )

    assert rotate_current_session(
        authenticated_request
    )

    registry.refresh_from_db()

    assert registry.session_key_hash == hash_session_key(
        authenticated_request.session.session_key
    )

    assert UserSession.objects.filter(
        user=user
    ).count() == 1


# TEST-839
def test_rotation_preserves_absolute_expiration(
    authenticated_request,
):
    registry = UserSession.objects.get(
        user=authenticated_request.user,
        revoked_at__isnull=True,
    )

    previous_expiration = registry.absolute_expires_at

    assert rotate_current_session(
        authenticated_request
    )

    registry.refresh_from_db()

    assert (
        registry.absolute_expires_at
        == previous_expiration
    )


# TEST-840
def test_rotation_deletes_previous_native_session(
    authenticated_request,
):
    previous_key = (
        authenticated_request.session.session_key
    )

    assert rotate_current_session(
        authenticated_request
    )

    assert not Session.objects.filter(
        session_key=previous_key
    ).exists()


# TEST-841
def test_rotation_without_proof_is_refused(
    authenticated_request,
):
    clear_two_factor_proof(authenticated_request)

    assert rotate_current_session(
        authenticated_request
    ) is False

    assert not authenticated_request.user.is_authenticated


# TEST-842
def test_failed_rotation_revokes_registry(
    authenticated_request,
):
    user = authenticated_request.user

    clear_two_factor_proof(authenticated_request)

    assert not rotate_current_session(
        authenticated_request
    )

    assert not UserSession.objects.filter(
        user=user,
        revoked_at__isnull=True,
    ).exists()


# TEST-843
def test_rotation_rejects_modified_proof(
    authenticated_request,
):
    authenticated_request.session[
        TWO_FACTOR_SESSION_KEY
    ]["credential_hash"] = "invalid"

    assert not rotate_current_session(
        authenticated_request
    )


# TEST-844
def test_old_proof_cannot_survive_rotation(
    authenticated_request,
):
    old_proof = deepcopy(
        authenticated_request.session[
            TWO_FACTOR_SESSION_KEY
        ]
    )

    assert rotate_current_session(
        authenticated_request
    )

    authenticated_request.session[
        TWO_FACTOR_SESSION_KEY
    ] = old_proof

    assert not has_verified_two_factor_session(
        authenticated_request
    )


# TEST-845
def test_password_reauthentication_preserves_2fa(
    authenticated_request,
):
    assert confirm_identity(
        authenticated_request,
        PASSWORD,
    ) is True

    assert has_recent_reauthentication(
        authenticated_request
    ) is True

    assert has_verified_two_factor_session(
        authenticated_request
    ) is True


# TEST-846
def test_wrong_password_does_not_rotate_session(
    authenticated_request,
):
    previous_key = (
        authenticated_request.session.session_key
    )

    assert not confirm_identity(
        authenticated_request,
        "incorrect-password",
    )

    assert (
        authenticated_request.session.session_key
        == previous_key
    )

    assert has_verified_two_factor_session(
        authenticated_request
    )


# TEST-847
def test_middleware_rejects_modified_proof(
    authenticated_client,
):
    session = authenticated_client.session

    session[TWO_FACTOR_SESSION_KEY][
        "credential_hash"
    ] = "invalid"

    session.save()

    response = authenticated_client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")

    assert SESSION_KEY not in (
        authenticated_client.session
    )


# TEST-848
def test_direct_authentication_without_2fa_is_rejected(
    client,
    user,
):
    client.force_login(user)

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")

    assert SESSION_KEY not in client.session


# TEST-849
def test_revoked_registry_blocks_valid_2fa_proof(
    authenticated_client,
    user,
):
    UserSession.objects.filter(
        user=user
    ).update(
        revoked_at=timezone.now(),
    )

    response = authenticated_client.get(
        reverse("accounts:dashboard")
    )

    assert response.url == reverse("accounts:login")

    assert SESSION_KEY not in (
        authenticated_client.session
    )


# TEST-850
def test_copied_proof_cannot_authorize_other_session(
    authenticated_client,
    user,
):
    other_client = Client()
    other_client.force_login(user)

    session = other_client.session

    session[TWO_FACTOR_SESSION_KEY] = deepcopy(
        authenticated_client.session[
            TWO_FACTOR_SESSION_KEY
        ]
    )

    session.save()

    response = other_client.get(
        reverse("accounts:dashboard")
    )

    assert response.url == reverse("accounts:login")
    assert SESSION_KEY not in other_client.session


# TEST-851
def test_marking_disabled_configuration_fails(
    authenticated_request,
):
    TwoFactorSettings.objects.filter(
        user=authenticated_request.user
    ).update(
        enabled=False,
        enabled_at=None,
    )

    assert not mark_two_factor_verified(
        authenticated_request
    )

    assert TWO_FACTOR_SESSION_KEY not in (
        authenticated_request.session
    )
