from copy import deepcopy
from datetime import timedelta
from unittest.mock import patch

import pytest

from django.contrib.auth import get_user_model, SESSION_KEY
from django.core import mail
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from .email_change_models import EmailChangeRequest
from .email_change import request_email_change
from .password_change import change_account_password
from .username_change import change_account_username
from .session_models import UserSession
from .session_native import rotate_current_session
from .two_factor_models import (
    TwoFactorSettings,
    TwoFactorChallenge,
)
from .two_factor_proof_models import TwoFactorActionProof
from .two_factor_reauthentication import (
    ALLOWED_ACTIONS,
    STEP_UP_PENDING_KEY,
    STEP_UP_PROOF_KEY,
    initiate_step_up,
    complete_step_up,
    consume_step_up_proof,
    clear_step_up,
)
from .two_factor_navigation import (
    has_available_step_up_proof,
)
from .two_factor_guard import (
    require_two_factor_confirmation,
)
from .two_factor_session import (
    clear_two_factor_proof,
    has_verified_two_factor_session,
)


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"
NEW_PASSWORD = "Crimson mountains beneath seven moons"
OTP = "123456"
ACTION = "change_username"

ROUTES = [
    ("change_password", "accounts:change_password"),
    ("change_email", "accounts:change_email"),
    ("change_username", "accounts:change_username"),
]


@pytest.fixture
def user():
    account = User.objects.create_user(
        username="StepUpCustodes",
        email="step-up@example.com",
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

    release_cooldown(user)

    return client


@pytest.fixture
def authenticated_request(authenticated_client):
    response = authenticated_client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 200

    return response.wsgi_request


def issue(request, action=ACTION):
    with patch(
        "apps.accounts.two_factor_challenges."
        "generate_two_factor_code",
        return_value=OTP,
    ):
        return initiate_step_up(
            request=request,
            action=action,
        )


def authorize(request, action=ACTION):
    issue(request, action)

    assert complete_step_up(
        request=request,
        code=OTP,
    ) is True

    return TwoFactorActionProof.objects.get(
        pk=request.session[STEP_UP_PROOF_KEY][
            "proof_id"
        ]
    )


def authorize_http(client, action=ACTION):
    with patch(
        "apps.accounts.two_factor_challenges."
        "generate_two_factor_code",
        return_value=OTP,
    ):
        response = client.post(
            reverse(
                "accounts:step_up_request",
                kwargs={"action": action},
            )
        )

    assert response.url == reverse(
        "accounts:step_up_verify"
    )

    return client.post(
        reverse("accounts:step_up_verify"),
        {"code": OTP},
    )


def expire_proof(proof):
    proof.created_at -= timedelta(minutes=6)
    proof.expires_at -= timedelta(minutes=6)

    proof.save(
        update_fields=[
            "created_at",
            "expires_at",
        ]
    )


# TEST-852
@pytest.mark.parametrize(
    "action",
    sorted(ALLOWED_ACTIONS),
)
def test_supported_action_creates_challenge(
    authenticated_request,
    action,
):
    challenge = issue(
        authenticated_request,
        action,
    )

    assert challenge.purpose == (
        TwoFactorChallenge.Purpose.REAUTH
    )

    pending = authenticated_request.session[
        STEP_UP_PENDING_KEY
    ]

    assert pending["action"] == action
    assert pending["challenge_id"] == str(
        challenge.pk
    )


# TEST-853
@pytest.mark.parametrize(
    "action",
    ["", "invalid", "login", None],
)
def test_unsupported_action_is_rejected(
    authenticated_request,
    action,
):
    with pytest.raises(ValueError):
        issue(authenticated_request, action)


# TEST-854
def test_step_up_requires_valid_session(
    authenticated_request,
):
    UserSession.objects.filter(
        user=authenticated_request.user
    ).update(
        revoked_at=timezone.now(),
    )

    with pytest.raises(ValidationError) as error:
        issue(authenticated_request)

    assert error.value.code == "invalid_session"


# TEST-855
def test_step_up_requires_existing_2fa_proof(
    authenticated_request,
):
    clear_two_factor_proof(authenticated_request)

    with pytest.raises(ValidationError) as error:
        issue(authenticated_request)

    assert error.value.code == "two_factor_required"


# TEST-856
def test_challenge_alone_grants_no_authorization(
    authenticated_request,
):
    issue(authenticated_request)

    assert STEP_UP_PROOF_KEY not in (
        authenticated_request.session
    )

    assert not has_available_step_up_proof(
        request=authenticated_request,
        action=ACTION,
    )


# TEST-857
def test_correct_otp_creates_action_proof(
    authenticated_request,
):
    proof = authorize(authenticated_request)

    assert proof.action == ACTION
    assert proof.consumed_at is None
    assert proof.challenge.used_at is not None


# TEST-858
def test_proof_expires_after_five_minutes(
    authenticated_request,
):
    proof = authorize(authenticated_request)

    assert (
        proof.expires_at - proof.created_at
        == timedelta(minutes=5)
    )


# TEST-859
def test_success_removes_pending_challenge(
    authenticated_request,
):
    authorize(authenticated_request)

    assert STEP_UP_PENDING_KEY not in (
        authenticated_request.session
    )


# TEST-860
def test_wrong_otp_creates_no_proof(
    authenticated_request,
):
    challenge = issue(authenticated_request)

    assert not complete_step_up(
        request=authenticated_request,
        code="654321",
    )

    challenge.refresh_from_db()

    assert challenge.failed_attempts == 1
    assert not TwoFactorActionProof.objects.filter(
        challenge=challenge
    ).exists()


# TEST-861
def test_five_wrong_attempts_revoke_challenge(
    authenticated_request,
):
    challenge = issue(authenticated_request)

    for _ in range(5):
        assert not complete_step_up(
            request=authenticated_request,
            code="654321",
        )

    challenge.refresh_from_db()

    assert challenge.failed_attempts == 5
    assert challenge.revoked_at is not None

    assert not complete_step_up(
        request=authenticated_request,
        code=OTP,
    )


# TEST-862
def test_correct_otp_after_four_failures(
    authenticated_request,
):
    issue(authenticated_request)

    for _ in range(4):
        complete_step_up(
            request=authenticated_request,
            code="654321",
        )

    assert complete_step_up(
        request=authenticated_request,
        code=OTP,
    )


# TEST-863
def test_expired_challenge_cannot_create_proof(
    authenticated_request,
):
    challenge = issue(authenticated_request)

    challenge.created_at -= timedelta(minutes=6)
    challenge.expires_at -= timedelta(minutes=6)

    challenge.save(
        update_fields=[
            "created_at",
            "expires_at",
        ]
    )

    assert not complete_step_up(
        request=authenticated_request,
        code=OTP,
    )


# TEST-864
def test_otp_cannot_create_multiple_proofs(
    authenticated_request,
):
    authorize(authenticated_request)

    assert not complete_step_up(
        request=authenticated_request,
        code=OTP,
    )

    assert TwoFactorActionProof.objects.count() == 1


# TEST-865
def test_available_proof_is_not_consumed_by_navigation(
    authenticated_request,
):
    proof = authorize(authenticated_request)

    for _ in range(3):
        assert has_available_step_up_proof(
            request=authenticated_request,
            action=ACTION,
        )

    proof.refresh_from_db()

    assert proof.consumed_at is None


# TEST-866
def test_valid_proof_can_be_consumed(
    authenticated_request,
):
    proof = authorize(authenticated_request)

    assert consume_step_up_proof(
        request=authenticated_request,
        action=ACTION,
    )

    proof.refresh_from_db()

    assert proof.consumed_at is not None


# TEST-867
def test_consumption_removes_session_proof(
    authenticated_request,
):
    authorize(authenticated_request)

    consume_step_up_proof(
        request=authenticated_request,
        action=ACTION,
    )

    assert STEP_UP_PROOF_KEY not in (
        authenticated_request.session
    )


# TEST-868
def test_consumed_proof_cannot_be_replayed(
    authenticated_request,
):
    authorize(authenticated_request)

    original = deepcopy(
        authenticated_request.session[
            STEP_UP_PROOF_KEY
        ]
    )

    assert consume_step_up_proof(
        request=authenticated_request,
        action=ACTION,
    )

    authenticated_request.session[
        STEP_UP_PROOF_KEY
    ] = original

    assert not consume_step_up_proof(
        request=authenticated_request,
        action=ACTION,
    )


# TEST-869
@pytest.mark.parametrize(
    "other_action",
    sorted(ALLOWED_ACTIONS - {ACTION}),
)
def test_proof_cannot_authorize_another_action(
    authenticated_request,
    other_action,
):
    proof = authorize(authenticated_request)

    assert not has_available_step_up_proof(
        request=authenticated_request,
        action=other_action,
    )

    assert not consume_step_up_proof(
        request=authenticated_request,
        action=other_action,
    )

    proof.refresh_from_db()

    assert proof.consumed_at is None


# TEST-870
def test_expired_proof_is_unavailable(
    authenticated_request,
):
    proof = authorize(authenticated_request)

    expire_proof(proof)

    assert not has_available_step_up_proof(
        request=authenticated_request,
        action=ACTION,
    )


# TEST-871
def test_expired_proof_cannot_be_consumed(
    authenticated_request,
):
    proof = authorize(authenticated_request)

    expire_proof(proof)

    assert not consume_step_up_proof(
        request=authenticated_request,
        action=ACTION,
    )


# TEST-872
@pytest.mark.parametrize(
    "field",
    ["user_id", "action", "enabled_at", "proof_id"],
)
def test_modified_proof_is_rejected(
    authenticated_request,
    field,
):
    authorize(authenticated_request)

    authenticated_request.session[
        STEP_UP_PROOF_KEY
    ][field] = "invalid"

    assert not has_available_step_up_proof(
        request=authenticated_request,
        action=ACTION,
    )

    assert not consume_step_up_proof(
        request=authenticated_request,
        action=ACTION,
    )


# TEST-873
@pytest.mark.parametrize(
    "proof_id",
    [
        None,
        "",
        "0",
        "-1",
        "abc",
        "１２３",
        "9" * 20,
        "9223372036854775808",
    ],
)
def test_navigation_rejects_invalid_proof_id(
    authenticated_request,
    proof_id,
):
    authorize(authenticated_request)

    authenticated_request.session[
        STEP_UP_PROOF_KEY
    ]["proof_id"] = proof_id

    assert not has_available_step_up_proof(
        request=authenticated_request,
        action=ACTION,
    )


# TEST-874
def test_session_rotation_invalidates_action_proof(
    authenticated_request,
):
    authorize(authenticated_request)

    assert rotate_current_session(
        authenticated_request
    )

    assert has_verified_two_factor_session(
        authenticated_request
    )

    assert not consume_step_up_proof(
        request=authenticated_request,
        action=ACTION,
    )


# TEST-875
def test_credential_change_invalidates_action_proof(
    authenticated_request,
):
    authorize(authenticated_request)

    user = authenticated_request.user
    user.email = "modified@example.com"
    user.save(update_fields=["email"])

    assert not consume_step_up_proof(
        request=authenticated_request,
        action=ACTION,
    )


# TEST-876
def test_revoked_session_cannot_consume_proof(
    authenticated_request,
):
    authorize(authenticated_request)

    UserSession.objects.filter(
        user=authenticated_request.user
    ).update(
        revoked_at=timezone.now(),
    )

    assert not consume_step_up_proof(
        request=authenticated_request,
        action=ACTION,
    )


# TEST-877
def test_new_challenge_invalidates_previous_proof(
    authenticated_request,
):
    proof = authorize(authenticated_request)

    release_cooldown(authenticated_request.user)

    issue(
        authenticated_request,
        "change_email",
    )

    proof.refresh_from_db()

    assert proof.consumed_at is not None


# TEST-878
def test_clear_step_up_removes_session_data(
    authenticated_request,
):
    authorize(authenticated_request)

    clear_step_up(authenticated_request)

    assert STEP_UP_PROOF_KEY not in (
        authenticated_request.session
    )

    assert STEP_UP_PENDING_KEY not in (
        authenticated_request.session
    )


# TEST-879
def test_guard_rejects_missing_authorization(
    authenticated_request,
):
    with pytest.raises(ValidationError) as error:
        require_two_factor_confirmation(
            request=authenticated_request,
            action=ACTION,
        )

    assert error.value.code == "step_up_required"


# TEST-880
def test_guard_consumes_valid_authorization(
    authenticated_request,
):
    proof = authorize(authenticated_request)

    require_two_factor_confirmation(
        request=authenticated_request,
        action=ACTION,
    )

    proof.refresh_from_db()

    assert proof.consumed_at is not None


# TEST-881
def test_guard_rejects_invalid_two_factor_session(
    authenticated_request,
):
    clear_two_factor_proof(authenticated_request)

    with pytest.raises(ValidationError) as error:
        require_two_factor_confirmation(
            request=authenticated_request,
            action=ACTION,
        )

    assert error.value.code == (
        "invalid_two_factor_session"
    )


# TEST-882
def test_guard_does_not_require_otp_when_disabled(
    authenticated_request,
):
    TwoFactorSettings.objects.filter(
        user=authenticated_request.user
    ).update(
        enabled=False,
        enabled_at=None,
    )

    assert require_two_factor_confirmation(
        request=authenticated_request,
        action=ACTION,
    ) is None


# TEST-883
@pytest.mark.parametrize("action,route", ROUTES)
@pytest.mark.parametrize("method", ["get", "post"])
def test_sensitive_endpoint_requires_step_up(
    authenticated_client,
    action,
    route,
    method,
):
    response = getattr(
        authenticated_client,
        method,
    )(reverse(route))

    assert response.status_code == 302

    assert response.url == reverse(
        "accounts:step_up_request",
        kwargs={"action": action},
    )


# TEST-884
@pytest.mark.parametrize("action,route", ROUTES)
def test_authorized_form_can_be_opened(
    authenticated_client,
    action,
    route,
):
    response = authorize_http(
        authenticated_client,
        action,
    )

    assert response.url == reverse(route)

    response = authenticated_client.get(
        reverse(route)
    )

    assert response.status_code == 200


# TEST-885
def test_step_up_requires_authentication(client):
    response = client.get(
        reverse(
            "accounts:step_up_request",
            kwargs={"action": ACTION},
        )
    )

    assert response.url == reverse("accounts:login")


# TEST-886
def test_unknown_http_action_is_rejected(
    authenticated_client,
):
    response = authenticated_client.get(
        reverse(
            "accounts:step_up_request",
            kwargs={"action": "invalid"},
        )
    )

    assert response.url == reverse(
        "accounts:security_settings"
    )


# TEST-887
def test_verification_without_pending_challenge(
    authenticated_client,
):
    response = authenticated_client.get(
        reverse("accounts:step_up_verify")
    )

    assert response.url == reverse(
        "accounts:security_settings"
    )


# TEST-888
def test_step_up_email_sent_on_commit(
    authenticated_request,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        issue(authenticated_request)

    assert len(mail.outbox) == 1
    assert OTP in mail.outbox[0].body

    assert mail.outbox[0].to == [
        authenticated_request.user.email
    ]


# TEST-889
def test_step_up_page_is_not_cached(
    authenticated_client,
):
    response = authenticated_client.get(
        reverse(
            "accounts:step_up_request",
            kwargs={"action": ACTION},
        )
    )

    assert "no-store" in response["Cache-Control"]

    assert response["X-Robots-Tag"] == (
        "noindex, nofollow"
    )


# TEST-890
def test_username_service_rejects_missing_proof(
    authenticated_request,
    user,
):
    original = user.username

    with pytest.raises(ValidationError) as error:
        change_account_username(
            request=authenticated_request,
            new_username="ShieldRenamed",
            current_password=PASSWORD,
        )

    assert error.value.code == "step_up_required"

    user.refresh_from_db()

    assert user.username == original


# TEST-891
def test_email_service_rejects_missing_proof(
    authenticated_request,
    user,
):
    with pytest.raises(ValidationError) as error:
        request_email_change(
            request=authenticated_request,
            new_email="new-shield@example.com",
            current_password=PASSWORD,
        )

    assert error.value.code == "step_up_required"

    assert not EmailChangeRequest.objects.filter(
        user=user
    ).exists()


# TEST-892
def test_password_service_rejects_missing_proof(
    authenticated_request,
    user,
):
    with patch(
        "apps.accounts.password_change."
        "validate_password"
    ):
        with pytest.raises(ValidationError) as error:
            change_account_password(
                request=authenticated_request,
                current_password=PASSWORD,
                new_password=NEW_PASSWORD,
            )

    assert error.value.code == "step_up_required"

    user.refresh_from_db()

    assert user.check_password(PASSWORD)


# TEST-893
def test_authorized_username_change(
    authenticated_request,
    user,
):
    proof = authorize(
        authenticated_request,
        "change_username",
    )

    change_account_username(
        request=authenticated_request,
        new_username="ShieldRenamed",
        current_password=PASSWORD,
    )

    user.refresh_from_db()
    proof.refresh_from_db()

    assert user.username == "ShieldRenamed"
    assert proof.consumed_at is not None


# TEST-894
def test_authorized_email_change(
    authenticated_request,
    user,
):
    proof = authorize(
        authenticated_request,
        "change_email",
    )

    original = user.email

    result = request_email_change(
        request=authenticated_request,
        new_email="new-shield@example.com",
        current_password=PASSWORD,
    )

    user.refresh_from_db()
    proof.refresh_from_db()

    assert user.email == original

    assert result["new_email"] == (
        "new-shield@example.com"
    )

    assert proof.consumed_at is not None

    assert EmailChangeRequest.objects.filter(
        user=user,
        used_at__isnull=True,
        revoked_at__isnull=True,
    ).count() == 1


# TEST-895
def test_authorized_password_change_preserves_2fa(
    authenticated_request,
    user,
):
    proof = authorize(
        authenticated_request,
        "change_password",
    )

    previous_key = (
        authenticated_request.session.session_key
    )

    with patch(
        "apps.accounts.password_change."
        "validate_password"
    ):
        result = change_account_password(
            request=authenticated_request,
            current_password=PASSWORD,
            new_password=NEW_PASSWORD,
        )

    user.refresh_from_db()
    proof.refresh_from_db()

    assert result is True
    assert user.check_password(NEW_PASSWORD)
    assert not user.check_password(PASSWORD)
    assert proof.consumed_at is not None

    assert (
        authenticated_request.session.session_key
        != previous_key
    )

    assert has_verified_two_factor_session(
        authenticated_request
    )


# TEST-896
def test_wrong_password_does_not_consume_proof(
    authenticated_request,
):
    proof = authorize(authenticated_request)

    with pytest.raises(ValidationError):
        change_account_username(
            request=authenticated_request,
            new_username="ShieldRenamed",
            current_password="incorrect-password",
        )

    proof.refresh_from_db()

    assert proof.consumed_at is None


# TEST-897
def test_username_http_change_consumes_proof(
    authenticated_client,
    user,
):
    authorize_http(
        authenticated_client,
        "change_username",
    )

    response = authenticated_client.post(
        reverse("accounts:change_username"),
        {
            "new_username": "ShieldRenamed",
            "current_password": PASSWORD,
        },
    )

    assert response.url == reverse(
        "accounts:account_overview"
    )

    user.refresh_from_db()

    assert user.username == "ShieldRenamed"

    assert STEP_UP_PROOF_KEY not in (
        authenticated_client.session
    )


# TEST-898
def test_email_confirmation_revokes_all_sessions(
    authenticated_client,
    user,
):
    authorize_http(
        authenticated_client,
        "change_email",
    )

    from .email_change_tokens import (
        generate_email_change_token,
    )

    token = generate_email_change_token()

    with patch(
        "apps.accounts.email_change."
        "generate_email_change_token",
        return_value=token,
    ):
        response = authenticated_client.post(
            reverse("accounts:change_email"),
            {
                "new_email": "confirmed@example.com",
                "current_password": PASSWORD,
            },
        )

    assert response.url == reverse(
        "accounts:email_change_sent"
    )

    response = authenticated_client.get(
        reverse(
            "accounts:email_change_confirm",
            kwargs={"token": token},
        )
    )

    assert response.status_code == 302

    response = authenticated_client.post(
        response.url
    )

    assert response.status_code == 200

    user.refresh_from_db()

    assert user.email == "confirmed@example.com"

    assert SESSION_KEY not in (
        authenticated_client.session
    )

    assert not UserSession.objects.filter(
        user=user,
        revoked_at__isnull=True,
    ).exists()
