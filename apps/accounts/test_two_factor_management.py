from datetime import timedelta
from smtplib import SMTPException
from unittest.mock import patch

import pytest

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from .session_models import UserSession
from .two_factor_forms import (
    TwoFactorManagementForm,
    TwoFactorVerificationForm,
    TwoFactorLoginForm,
)
from .two_factor_management import (
    is_two_factor_enabled,
    validate_management_purpose,
    get_two_factor_language,
)
from .two_factor_management_views import (
    MANAGEMENT_SESSION_KEY,
)
from .two_factor_models import (
    TwoFactorSettings,
    TwoFactorChallenge,
    TwoFactorRecoveryCode,
)
from .two_factor_session import TWO_FACTOR_SESSION_KEY
from .two_factor_email import send_two_factor_email


pytestmark = pytest.mark.django_db

User = get_user_model()
Purpose = TwoFactorChallenge.Purpose

PASSWORD = "the forge awakens beneath distant stars"
OTP = "123456"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="ManagementCustodes",
        email="management@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def authenticated_client(client, user):
    response = client.post(
        reverse("accounts:login"),
        {
            "username": user.username,
            "password": PASSWORD,
        },
    )

    assert response.status_code == 302

    return client


def initiate(client, password=PASSWORD):
    with patch(
        "apps.accounts.two_factor_challenges."
        "generate_two_factor_code",
        return_value=OTP,
    ):
        return client.post(
            reverse("accounts:two_factor_settings"),
            {"current_password": password},
        )


def verify(client, code=OTP):
    return client.post(
        reverse("accounts:two_factor_manage_verify"),
        {"code": code},
    )


def enable(client):
    response = initiate(client)

    assert response.status_code == 302
    assert response.url == reverse(
        "accounts:two_factor_manage_verify"
    )

    response = verify(client)

    assert response.status_code == 200

    return response


def release_cooldown(user):
    created_at = timezone.now() - timedelta(minutes=2)

    TwoFactorChallenge.objects.filter(
        user=user
    ).update(
        created_at=created_at,
    )


# TEST-729
def test_two_factor_disabled_by_default(user):
    assert is_two_factor_enabled(user) is False


# TEST-730
def test_two_factor_settings_requires_authentication(client):
    response = client.get(
        reverse("accounts:two_factor_settings")
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")


# TEST-731
def test_authenticated_user_can_open_settings(
    authenticated_client,
):
    response = authenticated_client.get(
        reverse("accounts:two_factor_settings")
    )

    assert response.status_code == 200
    assert response.context["enabled"] is False
    assert response.context["can_manage"] is True


# TEST-732
def test_activation_creates_pending_challenge(
    authenticated_client,
    user,
):
    response = initiate(authenticated_client)

    assert response.status_code == 302

    challenge = TwoFactorChallenge.objects.get(
        user=user,
        purpose=Purpose.ENABLE,
    )

    assert challenge.used_at is None
    assert is_two_factor_enabled(user) is False


# TEST-733
def test_activation_stores_pending_session(
    authenticated_client,
    user,
):
    initiate(authenticated_client)

    challenge = TwoFactorChallenge.objects.get(
        user=user
    )

    pending = authenticated_client.session[
        MANAGEMENT_SESSION_KEY
    ]

    assert pending == {
        "user_id": str(user.pk),
        "challenge_id": str(challenge.pk),
        "purpose": Purpose.ENABLE,
    }


# TEST-734
def test_wrong_password_prevents_activation(
    authenticated_client,
    user,
):
    response = initiate(
        authenticated_client,
        password="incorrect-password",
    )

    assert response.status_code == 200
    assert response.context["form"].errors
    assert not TwoFactorChallenge.objects.filter(
        user=user
    ).exists()


# TEST-735
def test_activation_requires_valid_otp(
    authenticated_client,
    user,
):
    initiate(authenticated_client)

    response = verify(
        authenticated_client,
        code="654321",
    )

    assert response.status_code == 200
    assert response.context["form"].errors
    assert is_two_factor_enabled(user) is False


# TEST-736
def test_wrong_otp_attempt_is_persisted(
    authenticated_client,
    user,
):
    initiate(authenticated_client)

    verify(authenticated_client, code="654321")

    challenge = TwoFactorChallenge.objects.get(
        user=user
    )

    assert challenge.failed_attempts == 1
    assert challenge.used_at is None


# TEST-737
def test_five_wrong_codes_revoke_activation(
    authenticated_client,
    user,
):
    initiate(authenticated_client)

    for _ in range(5):
        verify(
            authenticated_client,
            code="654321",
        )

    challenge = TwoFactorChallenge.objects.get(
        user=user
    )

    assert challenge.failed_attempts == 5
    assert challenge.revoked_at is not None

    verify(authenticated_client)

    assert is_two_factor_enabled(user) is False


# TEST-738
def test_successful_activation_enables_two_factor(
    authenticated_client,
    user,
):
    enable(authenticated_client)

    configuration = TwoFactorSettings.objects.get(
        user=user
    )

    assert configuration.enabled is True
    assert configuration.enabled_at is not None


# TEST-739
def test_activation_generates_ten_recovery_codes(
    authenticated_client,
    user,
):
    response = enable(authenticated_client)

    assert len(response.context["recovery_codes"]) == 10

    assert TwoFactorRecoveryCode.objects.filter(
        user=user,
        used_at__isnull=True,
        revoked_at__isnull=True,
    ).count() == 10


# TEST-740
def test_activation_creates_session_proof(
    authenticated_client,
    user,
):
    enable(authenticated_client)

    proof = authenticated_client.session[
        TWO_FACTOR_SESSION_KEY
    ]

    assert proof["user_id"] == str(user.pk)

    response = authenticated_client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 200


# TEST-741
def test_activation_removes_pending_session(
    authenticated_client,
):
    enable(authenticated_client)

    assert MANAGEMENT_SESSION_KEY not in (
        authenticated_client.session
    )


# TEST-742
def test_recovery_page_is_not_cached(
    authenticated_client,
):
    response = enable(authenticated_client)

    assert "no-store" in response["Cache-Control"]
    assert response["X-Robots-Tag"] == "noindex, nofollow"


# TEST-743
def test_activation_revokes_other_sessions(
    authenticated_client,
    user,
):
    from django.test import Client

    other_client = Client()

    other_client.post(
        reverse("accounts:login"),
        {
            "username": user.username,
            "password": PASSWORD,
        },
    )

    assert UserSession.objects.filter(
        user=user,
        revoked_at__isnull=True,
    ).count() == 2

    enable(authenticated_client)

    assert UserSession.objects.filter(
        user=user,
        revoked_at__isnull=True,
    ).count() == 1


# TEST-744
def test_activation_code_cannot_be_replayed(
    authenticated_client,
    user,
):
    enable(authenticated_client)

    response = verify(authenticated_client)

    assert response.status_code == 302
    assert is_two_factor_enabled(user) is True

    assert TwoFactorRecoveryCode.objects.filter(
        user=user
    ).count() == 10


# TEST-745
def test_cancel_removes_pending_management(
    authenticated_client,
):
    initiate(authenticated_client)

    response = authenticated_client.post(
        reverse("accounts:two_factor_manage_cancel")
    )

    assert response.status_code == 302

    assert MANAGEMENT_SESSION_KEY not in (
        authenticated_client.session
    )


# TEST-746
def test_cancel_requires_post(authenticated_client):
    response = authenticated_client.get(
        reverse("accounts:two_factor_manage_cancel")
    )

    assert response.status_code == 405


# TEST-747
def test_verification_without_pending_request(
    authenticated_client,
):
    response = authenticated_client.get(
        reverse("accounts:two_factor_manage_verify")
    )

    assert response.status_code == 302
    assert response.url == reverse(
        "accounts:two_factor_settings"
    )


# TEST-748
def test_ordinary_user_can_disable_two_factor(
    authenticated_client,
    user,
):
    enable(authenticated_client)
    release_cooldown(user)

    response = initiate(authenticated_client)

    assert response.status_code == 302

    response = verify(authenticated_client)

    assert response.status_code == 302
    assert is_two_factor_enabled(user) is False

    configuration = TwoFactorSettings.objects.get(
        user=user
    )

    assert configuration.enabled_at is None


# TEST-749
def test_disabling_revokes_recovery_codes(
    authenticated_client,
    user,
):
    enable(authenticated_client)
    release_cooldown(user)

    initiate(authenticated_client)
    verify(authenticated_client)

    assert TwoFactorRecoveryCode.objects.filter(
        user=user,
        revoked_at__isnull=False,
    ).count() == 10


# TEST-750
def test_disabled_account_can_access_dashboard(
    authenticated_client,
    user,
):
    enable(authenticated_client)
    release_cooldown(user)

    initiate(authenticated_client)
    verify(authenticated_client)

    response = authenticated_client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 200


# TEST-751
def test_cannot_enable_already_enabled_account(user):
    TwoFactorSettings.objects.create(
        user=user,
        enabled=True,
        enabled_at=timezone.now(),
    )

    with pytest.raises(ValidationError) as error:
        validate_management_purpose(
            user,
            Purpose.ENABLE,
        )

    assert error.value.code == "already_enabled"


# TEST-752
def test_cannot_disable_already_disabled_account(user):
    with pytest.raises(ValidationError) as error:
        validate_management_purpose(
            user,
            Purpose.DISABLE,
        )

    assert error.value.code == "already_disabled"


# TEST-753
@pytest.mark.parametrize(
    "role",
    [
        "staff",
        "superuser",
        "Administrators",
        "Moderators",
    ],
)
def test_privileged_account_cannot_disable(user, role):
    TwoFactorSettings.objects.create(
        user=user,
        enabled=True,
        enabled_at=timezone.now(),
    )

    if role == "staff":
        user.is_staff = True
        user.save(update_fields=["is_staff"])

    elif role == "superuser":
        user.is_superuser = True
        user.save(update_fields=["is_superuser"])

    else:
        group = Group.objects.create(name=role)
        user.groups.add(group)

    with pytest.raises(ValidationError) as error:
        validate_management_purpose(
            user,
            Purpose.DISABLE,
        )

    assert error.value.code == "privileged_account"


# TEST-754
@pytest.mark.parametrize(
    "purpose",
    [Purpose.LOGIN, Purpose.REAUTH, "", None],
)
def test_invalid_management_purpose(user, purpose):
    with pytest.raises(ValidationError) as error:
        validate_management_purpose(user, purpose)

    assert error.value.code == "invalid_purpose"


# TEST-755
@pytest.mark.parametrize(
    "language,expected",
    [
        ("fr", "fr"),
        ("fr-FR", "fr"),
        ("en", "en"),
        ("en-US", "en"),
        ("FR", "fr"),
        ("de", "en"),
        ("ja", "en"),
    ],
)
def test_management_language_selection(
    rf,
    language,
    expected,
):
    request = rf.get("/")
    request.LANGUAGE_CODE = language

    assert get_two_factor_language(request) == expected


# TEST-756
def test_management_language_defaults_to_english(rf):
    request = rf.get("/")

    assert get_two_factor_language(request) == "en"


# TEST-757
@pytest.mark.parametrize(
    "password",
    ["", "A" * 129],
)
def test_management_form_rejects_invalid_password(password):
    form = TwoFactorManagementForm({
        "current_password": password,
    })

    assert not form.is_valid()


# TEST-758
def test_management_form_preserves_password_spaces():
    password = "  password with spaces  "

    form = TwoFactorManagementForm({
        "current_password": password,
    })

    assert form.is_valid()

    assert (
        form.cleaned_data["current_password"]
        == password
    )


# TEST-759
@pytest.mark.parametrize(
    "code",
    ["000000", "123456", "999999"],
)
def test_verification_form_accepts_valid_codes(code):
    form = TwoFactorVerificationForm({"code": code})

    assert form.is_valid()
    assert form.cleaned_data["code"] == code


# TEST-760
@pytest.mark.parametrize(
    "code",
    [
        "",
        "12345",
        "1234567",
        "abcdef",
        "12345a",
        "１２３４５６",
        "ABCD-1234-EF56-7890",
    ],
)
def test_verification_form_rejects_invalid_codes(code):
    form = TwoFactorVerificationForm({"code": code})

    assert not form.is_valid()


# TEST-761
@pytest.mark.parametrize(
    "code",
    ["123456", "ABCD-1234-EF56-7890"],
)
def test_login_form_accepts_otp_and_recovery_codes(code):
    form = TwoFactorLoginForm({"code": code})

    assert form.is_valid()


# TEST-762
@pytest.mark.parametrize(
    "code",
    ["", "12345", "A" * 20],
)
def test_login_form_rejects_invalid_length(code):
    form = TwoFactorLoginForm({"code": code})

    assert not form.is_valid()


# TEST-763
@pytest.mark.parametrize(
    "language",
    ["fr", "en", "de"],
)
def test_two_factor_email_delivery(language):
    assert send_two_factor_email(
        email="shield@example.com",
        code=OTP,
        language=language,
    ) is True

    assert len(mail.outbox) == 1

    message = mail.outbox[0]

    assert message.to == ["shield@example.com"]
    assert OTP in message.body
    assert message.subject


# TEST-764
@pytest.mark.parametrize(
    "code",
    ["", "invalid", "12345", None],
)
def test_email_rejects_invalid_otp(code):
    with pytest.raises(ValueError):
        send_two_factor_email(
            email="shield@example.com",
            code=code,
        )


# TEST-765
@pytest.mark.parametrize(
    "exception",
    [SMTPException, OSError],
)
def test_email_handles_delivery_failure(exception):
    with patch(
        "apps.accounts.two_factor_email.send_mail",
        side_effect=exception("Test failure"),
    ):
        assert send_two_factor_email(
            email="shield@example.com",
            code=OTP,
        ) is False


# TEST-766
def test_email_handles_zero_delivered_messages():
    with patch(
        "apps.accounts.two_factor_email.send_mail",
        return_value=0,
    ):
        assert send_two_factor_email(
            email="shield@example.com",
            code=OTP,
        ) is False


# TEST-767
def test_email_failure_does_not_log_otp(caplog):
    with patch(
        "apps.accounts.two_factor_email.send_mail",
        side_effect=SMTPException("Test failure"),
    ):
        send_two_factor_email(
            email="shield@example.com",
            code=OTP,
        )

    assert OTP not in caplog.text
    assert "shield@example.com" not in caplog.text


# TEST-768
def test_management_email_is_scheduled_on_commit(
    authenticated_client,
    user,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        initiate(authenticated_client)

    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [user.email]
    assert OTP in mail.outbox[0].body
