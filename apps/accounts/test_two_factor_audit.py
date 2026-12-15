from datetime import timedelta
from unittest.mock import patch

import pytest

from django.contrib.auth import (
    SESSION_KEY,
    get_user_model,
)
from django.urls import reverse
from django.utils import timezone

from .email_change import request_email_change
from .email_change_models import EmailChangeRequest
from .two_factor_login import (
    PENDING_LOGIN_KEY,
    is_allowed_backend,
)
from .two_factor_management import (
    invalidate_sensitive_authorizations,
)
from .two_factor_models import (
    TwoFactorSettings,
    TwoFactorChallenge,
    TwoFactorRecoveryCode,
)
from .two_factor_proof_models import TwoFactorActionProof
from .two_factor_reauthentication import (
    STEP_UP_PENDING_KEY,
    STEP_UP_PROOF_KEY,
    initiate_step_up,
    complete_step_up,
    consume_step_up_proof,
    parse_step_up_proof_id,
)
from .two_factor_recovery import generate_recovery_codes
from .two_factor_session import TWO_FACTOR_SESSION_KEY


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"
OTP = "123456"
ACTION = "change_username"

BACKEND = (
    "apps.accounts.backends."
    "CaseInsensitiveModelBackend"
)


@pytest.fixture
def user():
    return User.objects.create_user(
        username="AuditCustodes",
        email="audit@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def enabled_user(user):
    TwoFactorSettings.objects.create(
        user=user,
        enabled=True,
        enabled_at=timezone.now(),
    )

    return user


def start_login(client, user):
    with patch(
        "apps.accounts.two_factor_challenges."
        "generate_two_factor_code",
        return_value=OTP,
    ):
        return client.post(
            reverse("accounts:login"),
            {
                "username": user.username,
                "password": PASSWORD,
            },
        )


def verify_login(client, code=OTP):
    return client.post(
        reverse("accounts:two_factor_login"),
        {"code": code},
    )


def release_cooldown(user):
    for challenge in TwoFactorChallenge.objects.filter(
        user=user
    ):
        challenge.created_at -= timedelta(minutes=2)
        challenge.expires_at -= timedelta(minutes=2)

        challenge.save(
            update_fields=[
                "created_at",
                "expires_at",
            ]
        )


@pytest.fixture
def authenticated_client(client, enabled_user):
    response = start_login(client, enabled_user)

    assert response.url == reverse(
        "accounts:two_factor_login"
    )

    response = verify_login(client)

    assert response.url == reverse(
        "accounts:dashboard"
    )

    release_cooldown(enabled_user)

    return client


@pytest.fixture
def authenticated_request(authenticated_client):
    response = authenticated_client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 200

    return response.wsgi_request


def authorize(request, action=ACTION):
    with patch(
        "apps.accounts.two_factor_challenges."
        "generate_two_factor_code",
        return_value=OTP,
    ):
        initiate_step_up(
            request=request,
            action=action,
        )

    assert complete_step_up(
        request=request,
        code=OTP,
    )

    return TwoFactorActionProof.objects.get(
        pk=request.session[STEP_UP_PROOF_KEY][
            "proof_id"
        ]
    )


def change_two_factor(client):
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

    return client.post(
        reverse("accounts:two_factor_manage_verify"),
        {"code": OTP},
    )


# TEST-963 — AUDIT-001
def test_configured_backend_is_allowed():
    assert is_allowed_backend(BACKEND)


# TEST-964 — AUDIT-001
@pytest.mark.parametrize(
    "backend",
    [
        None,
        "",
        123,
        True,
        [],
        {},
        "invalid.backend",
        "django.contrib.auth.backends.ModelBackend",
    ],
)
def test_unapproved_backend_is_rejected(backend):
    assert not is_allowed_backend(backend)


# TEST-965 — AUDIT-001
@pytest.mark.parametrize(
    "backend",
    [
        None,
        "",
        "invalid.backend",
        "django.contrib.auth.backends.ModelBackend",
    ],
)
def test_modified_backend_blocks_login(
    client,
    enabled_user,
    backend,
):
    start_login(client, enabled_user)

    session = client.session

    session[PENDING_LOGIN_KEY]["backend"] = backend
    session.save()

    response = verify_login(client)

    assert response.url == reverse("accounts:login")
    assert SESSION_KEY not in client.session

    challenge = TwoFactorChallenge.objects.get(
        user=enabled_user
    )

    assert challenge.used_at is None


# TEST-966 — AUDIT-001
@pytest.mark.parametrize(
    "remember_me",
    [None, 1, 0, "true", "false", [], {}],
)
def test_modified_remember_me_blocks_login(
    client,
    enabled_user,
    remember_me,
):
    start_login(client, enabled_user)

    session = client.session

    session[PENDING_LOGIN_KEY][
        "remember_me"
    ] = remember_me

    session.save()

    response = verify_login(client)

    assert response.url == reverse("accounts:login")
    assert SESSION_KEY not in client.session


# TEST-967 — AUDIT-002
def test_expiration_during_recovery_consumption_rolls_back(
    client,
    enabled_user,
):
    from .two_factor_recovery import (
        consume_recovery_code,
    )

    codes = generate_recovery_codes(
        user=enabled_user
    )

    start_login(client, enabled_user)

    challenge = TwoFactorChallenge.objects.get(
        user=enabled_user
    )

    def consume_then_expire(*, user, code):
        result = consume_recovery_code(
            user=user,
            code=code,
        )

        assert result is True

        with patch(
            "apps.accounts.two_factor_login.timezone.now",
            return_value=challenge.expires_at,
        ) as clock:
            clock.stop if False else None

        return result

    # Simulate the clock crossing the expiry boundary
    # immediately after the recovery code is consumed.
    original_now = timezone.now
    expired = False

    def controlled_now():
        if expired:
            return challenge.expires_at

        return original_now()

    def controlled_consume(*, user, code):
        nonlocal expired

        result = consume_recovery_code(
            user=user,
            code=code,
        )

        expired = True

        return result

    with patch(
        "apps.accounts.two_factor_login."
        "consume_recovery_code",
        side_effect=controlled_consume,
    ):
        with patch(
            "apps.accounts.two_factor_login.timezone.now",
            side_effect=controlled_now,
        ):
            response = verify_login(
                client,
                codes[0],
            )

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")
    assert SESSION_KEY not in client.session

    assert TwoFactorRecoveryCode.objects.filter(
        user=enabled_user,
        used_at__isnull=True,
        revoked_at__isnull=True,
    ).count() == 10

    challenge.refresh_from_db()

    assert challenge.used_at is None


# TEST-968 — AUDIT-003
def test_enabling_2fa_revokes_pending_email_change(
    client,
    user,
):
    start_login(client, user)

    request = client.get(
        reverse("accounts:dashboard")
    ).wsgi_request

    request_email_change(
        request=request,
        new_email="pending@example.com",
        current_password=PASSWORD,
    )

    pending = EmailChangeRequest.objects.get(
        user=user
    )

    assert pending.revoked_at is None

    response = change_two_factor(client)

    assert response.status_code == 200

    pending.refresh_from_db()

    assert pending.revoked_at is not None
    assert pending.used_at is None

    user.refresh_from_db()

    assert user.email == "audit@example.com"


# TEST-969 — AUDIT-003
def test_disabling_2fa_revokes_pending_email_change(
    authenticated_client,
    enabled_user,
):
    request = authenticated_client.get(
        reverse("accounts:dashboard")
    ).wsgi_request

    authorize(request, "change_email")

    request_email_change(
        request=request,
        new_email="pending@example.com",
        current_password=PASSWORD,
    )

    release_cooldown(enabled_user)

    response = change_two_factor(
        authenticated_client
    )

    assert response.status_code == 302

    pending = EmailChangeRequest.objects.get(
        user=enabled_user
    )

    assert pending.revoked_at is not None
    assert pending.used_at is None


# TEST-970 — AUDIT-004
@pytest.mark.parametrize(
    "value,expected",
    [
        ("1", 1),
        ("42", 42),
        ("9223372036854775807", 9223372036854775807),
    ],
)
def test_valid_proof_identifier(value, expected):
    assert parse_step_up_proof_id(value) == expected


# TEST-971 — AUDIT-004
@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        1,
        True,
        [],
        {},
        "0",
        "-1",
        "+1",
        " 1",
        "1 ",
        "1.0",
        "1e2",
        "１２３",
        "١٢٣",
        "9223372036854775808",
        "9" * 20,
        "9" * 100,
    ],
)
def test_invalid_proof_identifier(value):
    assert parse_step_up_proof_id(value) is None


# TEST-972 — AUDIT-004
@pytest.mark.parametrize(
    "value",
    [
        1,
        True,
        None,
        [],
        {},
        "１２３",
        "9223372036854775808",
        "9" * 100,
    ],
)
def test_consumption_rejects_invalid_identifier(
    authenticated_request,
    value,
):
    proof = authorize(authenticated_request)

    authenticated_request.session[
        STEP_UP_PROOF_KEY
    ]["proof_id"] = value

    assert not consume_step_up_proof(
        request=authenticated_request,
        action=ACTION,
    )

    proof.refresh_from_db()

    assert proof.consumed_at is None


# TEST-973 — AUDIT-005
def test_configuration_change_invalidates_action_proof(
    authenticated_client,
    enabled_user,
):
    request = authenticated_client.get(
        reverse("accounts:dashboard")
    ).wsgi_request

    proof = authorize(request)

    request.session.save()

    release_cooldown(enabled_user)

    response = change_two_factor(
        authenticated_client
    )

    assert response.status_code == 302

    proof.refresh_from_db()

    assert proof.consumed_at is not None

    assert STEP_UP_PROOF_KEY not in (
        authenticated_client.session
    )


# TEST-974 — AUDIT-005
def test_disabling_clears_security_proofs(
    authenticated_client,
    enabled_user,
):
    request = authenticated_client.get(
        reverse("accounts:dashboard")
    ).wsgi_request

    authorize(request)

    request.session.save()

    release_cooldown(enabled_user)

    change_two_factor(authenticated_client)

    session = authenticated_client.session

    assert STEP_UP_PROOF_KEY not in session
    assert STEP_UP_PENDING_KEY not in session
    assert TWO_FACTOR_SESSION_KEY not in session


# TEST-975 — AUDIT-005
def test_invalidation_preserves_expired_proof(
    authenticated_request,
):
    proof = authorize(authenticated_request)

    proof.created_at -= timedelta(minutes=6)
    proof.expires_at -= timedelta(minutes=6)

    proof.save(
        update_fields=[
            "created_at",
            "expires_at",
        ]
    )

    invalidate_sensitive_authorizations(
        user=authenticated_request.user,
    )

    proof.refresh_from_db()

    assert proof.consumed_at is None


# TEST-976 — AUDIT-005
def test_invalidation_preserves_consumed_timestamp(
    authenticated_request,
):
    proof = authorize(authenticated_request)

    assert consume_step_up_proof(
        request=authenticated_request,
        action=ACTION,
    )

    proof.refresh_from_db()

    previous = proof.consumed_at

    invalidate_sensitive_authorizations(
        user=authenticated_request.user,
    )

    proof.refresh_from_db()

    assert proof.consumed_at == previous
