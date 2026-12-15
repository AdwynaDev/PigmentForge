from datetime import timedelta
from unittest.mock import patch

import pytest

from django.contrib.auth import get_user_model
from django.contrib.auth import SESSION_KEY
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .session_models import UserSession
from .session_security import hash_session_key
from .two_factor_login import PENDING_LOGIN_KEY
from .two_factor_models import (
    TwoFactorChallenge,
    TwoFactorSettings,
)
from .two_factor_recovery import generate_recovery_codes
from .two_factor_session import TWO_FACTOR_SESSION_KEY


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"
OTP = "123456"
NEW_OTP = "654321"


@pytest.fixture
def user():
    account = User.objects.create_user(
        username="LoginShield",
        email="login-shield@example.com",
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


def start_login(
    client,
    user,
    password=PASSWORD,
    remember_me=False,
):
    data = {
        "username": user.username,
        "password": password,
    }

    if remember_me:
        data["remember_me"] = "on"

    with patch(
        "apps.accounts.two_factor_challenges."
        "generate_two_factor_code",
        return_value=OTP,
    ):
        return client.post(
            reverse("accounts:login"),
            data,
        )


def verify(client, code=OTP):
    return client.post(
        reverse("accounts:two_factor_login"),
        {"code": code},
    )


def resend(client):
    with patch(
        "apps.accounts.two_factor_challenges."
        "generate_two_factor_code",
        return_value=NEW_OTP,
    ):
        return client.post(
            reverse("accounts:two_factor_login_resend")
        )


def get_challenge(user):
    return TwoFactorChallenge.objects.get(
        user=user,
        purpose=TwoFactorChallenge.Purpose.LOGIN,
        used_at__isnull=True,
        revoked_at__isnull=True,
    )


def age_challenge(challenge, minutes):
    created_at = timezone.now() - timedelta(
        minutes=minutes
    )

    TwoFactorChallenge.objects.filter(
        pk=challenge.pk
    ).update(
        created_at=created_at,
        expires_at=created_at + timedelta(minutes=5),
    )


# TEST-769
def test_password_redirects_to_two_factor(client, user):
    response = start_login(client, user)

    assert response.status_code == 302
    assert response.url == reverse(
        "accounts:two_factor_login"
    )


# TEST-770
def test_password_alone_does_not_authenticate(client, user):
    start_login(client, user)

    assert SESSION_KEY not in client.session
    assert TWO_FACTOR_SESSION_KEY not in client.session


# TEST-771
def test_pending_login_creates_no_registered_session(
    client,
    user,
):
    start_login(client, user)

    assert not UserSession.objects.filter(
        user=user
    ).exists()


# TEST-772
def test_pending_login_contains_no_plaintext_secrets(
    client,
    user,
):
    start_login(client, user)

    pending = client.session[PENDING_LOGIN_KEY]

    assert set(pending) == {
        "user_id",
        "challenge_id",
        "remember_me",
        "backend",
    }

    assert pending["user_id"] == str(user.pk)


# TEST-773
def test_wrong_password_does_not_create_challenge(
    client,
    user,
):
    response = start_login(
        client,
        user,
        password="incorrect-password",
    )

    assert response.status_code == 200
    assert PENDING_LOGIN_KEY not in client.session

    assert not TwoFactorChallenge.objects.filter(
        user=user
    ).exists()


# TEST-774
def test_pending_login_cannot_access_dashboard(
    client,
    user,
):
    start_login(client, user)

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")


# TEST-775
def test_correct_otp_authenticates_user(client, user):
    start_login(client, user)

    response = verify(client)

    assert response.status_code == 302
    assert response.url == reverse("accounts:dashboard")

    assert client.session[SESSION_KEY] == str(user.pk)


# TEST-776
def test_successful_login_creates_session_proof(
    client,
    user,
):
    start_login(client, user)
    verify(client)

    proof = client.session[TWO_FACTOR_SESSION_KEY]

    assert proof["user_id"] == str(user.pk)

    assert proof["session_hash"] == hash_session_key(
        client.session.session_key
    )


# TEST-777
def test_successful_login_creates_registry(client, user):
    start_login(client, user)
    verify(client)

    assert UserSession.objects.filter(
        user=user,
        revoked_at__isnull=True,
    ).count() == 1


# TEST-778
def test_successful_login_removes_pending_data(client, user):
    start_login(client, user)
    verify(client)

    assert PENDING_LOGIN_KEY not in client.session


# TEST-779
def test_successful_login_consumes_challenge(client, user):
    start_login(client, user)

    challenge = get_challenge(user)

    verify(client)

    challenge.refresh_from_db()

    assert challenge.used_at is not None


# TEST-780
def test_successful_login_rotates_session_key(client, user):
    start_login(client, user)

    previous_key = client.session.session_key

    verify(client)

    assert client.session.session_key != previous_key


# TEST-781
@pytest.mark.parametrize("remember_me", [True, False])
def test_remember_me_survives_two_factor(
    client,
    user,
    remember_me,
):
    start_login(
        client,
        user,
        remember_me=remember_me,
    )

    verify(client)

    session = UserSession.objects.get(
        user=user,
        revoked_at__isnull=True,
    )

    assert session.remember_me is remember_me


# TEST-782
def test_verified_session_can_access_dashboard(client, user):
    start_login(client, user)
    verify(client)

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 200


# TEST-783
@pytest.mark.parametrize(
    "code",
    ["654321", "000000", "999999", "abcdef"],
)
def test_incorrect_otp_does_not_authenticate(
    client,
    user,
    code,
):
    start_login(client, user)

    response = verify(client, code)

    assert response.status_code == 200
    assert response.context["form"].errors
    assert SESSION_KEY not in client.session


# TEST-784
def test_incorrect_otp_increments_attempts(client, user):
    start_login(client, user)

    verify(client, "654321")

    assert get_challenge(user).failed_attempts == 1


# TEST-785
def test_fifth_incorrect_otp_ends_pending_login(client, user):
    start_login(client, user)

    challenge = get_challenge(user)

    for _ in range(5):
        response = verify(client, "654321")

    challenge.refresh_from_db()

    assert challenge.failed_attempts == 5
    assert challenge.revoked_at is not None
    assert response.status_code == 302
    assert response.url == reverse("accounts:login")
    assert PENDING_LOGIN_KEY not in client.session
    assert SESSION_KEY not in client.session


# TEST-786
def test_correct_otp_after_four_failures(client, user):
    start_login(client, user)

    for _ in range(4):
        verify(client, "654321")

    verify(client)

    assert client.session[SESSION_KEY] == str(user.pk)


# TEST-787
def test_expired_login_challenge_is_rejected(client, user):
    start_login(client, user)

    age_challenge(get_challenge(user), 6)

    response = verify(client)

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")
    assert SESSION_KEY not in client.session


# TEST-788
def test_revoked_login_challenge_is_rejected(client, user):
    start_login(client, user)

    challenge = get_challenge(user)

    challenge.revoked_at = timezone.now()
    challenge.save(update_fields=["revoked_at"])

    response = verify(client)

    assert response.url == reverse("accounts:login")
    assert SESSION_KEY not in client.session


# TEST-789
@pytest.mark.parametrize("method", ["get", "post"])
def test_verification_requires_pending_login(client, method):
    response = getattr(client, method)(
        reverse("accounts:two_factor_login")
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")


# TEST-790
def test_other_browser_cannot_use_otp(client, user):
    start_login(client, user)

    other_client = Client()

    response = verify(other_client)

    assert response.url == reverse("accounts:login")
    assert SESSION_KEY not in other_client.session
    assert get_challenge(user).failed_attempts == 0


# TEST-791
def test_copied_pending_data_cannot_use_otp(client, user):
    start_login(client, user)

    other_client = Client()

    session = other_client.session

    session[PENDING_LOGIN_KEY] = client.session[
        PENDING_LOGIN_KEY
    ]

    session.save()

    response = verify(other_client)

    assert response.url == reverse("accounts:login")
    assert SESSION_KEY not in other_client.session


# TEST-792
@pytest.mark.parametrize(
    "field,value",
    [
        ("user_id", "999999999"),
        ("challenge_id", "invalid"),
        ("challenge_id", None),
    ],
)
def test_modified_pending_login_is_rejected(
    client,
    user,
    field,
    value,
):
    start_login(client, user)

    session = client.session
    pending = session[PENDING_LOGIN_KEY]

    pending[field] = value

    session[PENDING_LOGIN_KEY] = pending
    session.save()

    response = verify(client)

    assert response.url == reverse("accounts:login")
    assert SESSION_KEY not in client.session


# TEST-793
def test_cancel_removes_pending_login(client, user):
    start_login(client, user)

    response = client.post(
        reverse("accounts:two_factor_login_cancel")
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")
    assert PENDING_LOGIN_KEY not in client.session


# TEST-794
def test_cancel_requires_post(client, user):
    start_login(client, user)

    response = client.get(
        reverse("accounts:two_factor_login_cancel")
    )

    assert response.status_code == 405
    assert PENDING_LOGIN_KEY in client.session


# TEST-795
def test_cancelled_login_cannot_be_completed(client, user):
    start_login(client, user)

    client.post(
        reverse("accounts:two_factor_login_cancel")
    )

    response = verify(client)

    assert response.url == reverse("accounts:login")
    assert SESSION_KEY not in client.session


# TEST-796
def test_recovery_code_authenticates_user(client, user):
    codes = generate_recovery_codes(user=user)

    start_login(client, user)

    verify(client, codes[0])

    assert client.session[SESSION_KEY] == str(user.pk)
    assert TWO_FACTOR_SESSION_KEY in client.session


# TEST-797
def test_recovery_login_consumes_challenge(client, user):
    codes = generate_recovery_codes(user=user)

    start_login(client, user)

    challenge = get_challenge(user)

    verify(client, codes[0])

    challenge.refresh_from_db()

    assert challenge.used_at is not None


# TEST-798
def test_recovery_code_replay_is_rejected(client, user):
    codes = generate_recovery_codes(user=user)

    start_login(client, user)

    challenge = get_challenge(user)

    verify(client, codes[0])

    client.post(reverse("accounts:logout"))

    age_challenge(challenge, 2)

    start_login(client, user)

    response = verify(client, codes[0])

    assert response.status_code == 200
    assert response.context["form"].errors
    assert SESSION_KEY not in client.session


# TEST-799
def test_resend_requires_post(client, user):
    start_login(client, user)

    response = client.get(
        reverse("accounts:two_factor_login_resend")
    )

    assert response.status_code == 405


# TEST-800
def test_resend_requires_pending_login(client):
    response = resend(client)

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")


# TEST-801
def test_resend_respects_cooldown(client, user):
    start_login(client, user)

    original = get_challenge(user)

    response = resend(client)

    assert response.status_code == 200
    assert response.context["resend_error"]

    assert get_challenge(user).pk == original.pk


# TEST-802
def test_resend_after_cooldown_creates_challenge(client, user):
    start_login(client, user)

    original = get_challenge(user)

    age_challenge(original, 2)

    response = resend(client)

    assert response.status_code == 200
    assert response.context["resend_success"]

    assert get_challenge(user).pk != original.pk


# TEST-803
def test_resend_revokes_previous_challenge(client, user):
    start_login(client, user)

    original = get_challenge(user)

    age_challenge(original, 2)

    resend(client)

    original.refresh_from_db()

    assert original.revoked_at is not None


# TEST-804
def test_old_otp_is_rejected_after_resend(client, user):
    start_login(client, user)

    age_challenge(get_challenge(user), 2)

    resend(client)

    response = verify(client, OTP)

    assert response.status_code == 200
    assert SESSION_KEY not in client.session


# TEST-805
def test_new_otp_is_accepted_after_resend(client, user):
    start_login(client, user)

    age_challenge(get_challenge(user), 2)

    resend(client)
    verify(client, NEW_OTP)

    assert client.session[SESSION_KEY] == str(user.pk)


# TEST-806
def test_resend_preserves_remember_me(client, user):
    start_login(client, user, remember_me=True)

    age_challenge(get_challenge(user), 2)

    resend(client)

    assert client.session[PENDING_LOGIN_KEY][
        "remember_me"
    ] is True


# TEST-807
def test_resend_form_targets_verification_endpoint(
    client,
    user,
):
    start_login(client, user)

    age_challenge(get_challenge(user), 2)

    response = resend(client)

    expected = (
        'action="'
        + reverse("accounts:two_factor_login")
        + '"'
    )

    assert expected in response.content.decode()


# TEST-808
def test_expired_login_cannot_resend(client, user):
    start_login(client, user)

    age_challenge(get_challenge(user), 6)

    response = resend(client)

    assert response.url == reverse("accounts:login")
    assert PENDING_LOGIN_KEY not in client.session


# TEST-809
@pytest.mark.parametrize(
    "change",
    [
        "password",
        "email",
        "verification",
        "active",
        "two_factor",
    ],
)
def test_account_changes_invalidate_pending_login(
    client,
    user,
    change,
):
    start_login(client, user)

    if change == "password":
        user.set_password(
            "another password beneath distant stars"
        )
        user.save(update_fields=["password"])

    elif change == "email":
        user.email = "changed@example.com"
        user.save(update_fields=["email"])

    elif change == "verification":
        user.email_verified_at = None
        user.save(update_fields=["email_verified_at"])

    elif change == "active":
        user.is_active = False
        user.save(update_fields=["is_active"])

    else:
        TwoFactorSettings.objects.filter(
            user=user
        ).update(
            enabled=False,
            enabled_at=None,
        )

    response = verify(client)

    assert response.url == reverse("accounts:login")
    assert SESSION_KEY not in client.session


# TEST-810
def test_login_otp_email_sent_on_commit(
    client,
    user,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        start_login(client, user)

    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [user.email]
    assert OTP in mail.outbox[0].body


# TEST-811
def test_resend_email_sent_on_commit(
    client,
    user,
    django_capture_on_commit_callbacks,
):
    start_login(client, user)

    age_challenge(get_challenge(user), 2)

    with django_capture_on_commit_callbacks(
        execute=True
    ):
        resend(client)

    assert len(mail.outbox) == 1
    assert NEW_OTP in mail.outbox[0].body


# TEST-812
def test_verification_page_is_not_cached(client, user):
    start_login(client, user)

    response = client.get(
        reverse("accounts:two_factor_login")
    )

    assert "no-store" in response["Cache-Control"]
    assert response["X-Robots-Tag"] == "noindex, nofollow"


# TEST-813
def test_logout_removes_two_factor_proof(client, user):
    start_login(client, user)
    verify(client)

    client.post(reverse("accounts:logout"))

    assert TWO_FACTOR_SESSION_KEY not in client.session
    assert SESSION_KEY not in client.session


# TEST-814
def test_session_without_two_factor_proof_is_rejected(
    client,
    user,
):
    start_login(client, user)
    verify(client)

    session = client.session

    session.pop(TWO_FACTOR_SESSION_KEY)
    session.save()

    response = client.get(
        reverse("accounts:dashboard")
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:login")
    assert SESSION_KEY not in client.session
