from datetime import timedelta
from smtplib import SMTPException
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .activation import issue_verification_token
from .activation_models import EmailVerificationToken
from .activation_resend import resend_activation_email


pytestmark = pytest.mark.django_db

User = get_user_model()


@pytest.fixture
def user():
    return User.objects.create_user(
        username="ResendCustodes",
        email="resend@example.com",
        password="the forge awakens beneath distant stars",
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def resend_url():
    return reverse("accounts:resend_activation")


@pytest.fixture
def complete_url():
    return reverse("accounts:resend_activation_complete")


def age_pending_token(user, duration):
    token = EmailVerificationToken.objects.get(
        user=user,
        used_at__isnull=True,
        revoked_at__isnull=True,
    )

    token.created_at -= duration
    token.expires_at -= duration

    token.save(
        update_fields=[
            "created_at",
            "expires_at",
        ]
    )

    return token


# TEST-319
def test_resend_creates_token(
    user,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        resend_activation_email(email=user.email)

    assert EmailVerificationToken.objects.filter(
        user=user
    ).count() == 1

    assert len(mail.outbox) == 1


# TEST-320
def test_resend_uses_correct_recipient(
    user,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        resend_activation_email(email=user.email)

    assert mail.outbox[0].to == [user.email]


# TEST-321
def test_resend_normalizes_email(
    user,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        resend_activation_email(
            email="  RESEND@EXAMPLE.COM  "
        )

    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [user.email]


# TEST-322
def test_resend_revokes_previous_token(
    user,
    django_capture_on_commit_callbacks,
):
    issue_verification_token(user=user)

    previous = age_pending_token(
        user,
        timedelta(seconds=61),
    )

    with django_capture_on_commit_callbacks(
        execute=True
    ):
        resend_activation_email(email=user.email)

    previous.refresh_from_db()

    assert previous.revoked_at is not None
    assert previous.is_usable is False

    assert EmailVerificationToken.objects.filter(
        user=user
    ).count() == 2

    assert len(mail.outbox) == 1


# TEST-323
def test_resend_respects_cooldown(
    user,
    django_capture_on_commit_callbacks,
):
    issue_verification_token(user=user)

    with django_capture_on_commit_callbacks(
        execute=True
    ):
        resend_activation_email(email=user.email)

    assert EmailVerificationToken.objects.filter(
        user=user
    ).count() == 1

    assert len(mail.outbox) == 0


# TEST-324
def test_resend_respects_hourly_limit(
    user,
    django_capture_on_commit_callbacks,
):
    for index in range(5):
        issue_verification_token(user=user)

        age_pending_token(
            user,
            timedelta(minutes=10 - index),
        )

    with django_capture_on_commit_callbacks(
        execute=True
    ):
        resend_activation_email(email=user.email)

    assert EmailVerificationToken.objects.filter(
        user=user
    ).count() == 5

    assert len(mail.outbox) == 0


# TEST-325
def test_unknown_email_sends_nothing(
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        resend_activation_email(
            email="unknown@example.com"
        )

    assert len(mail.outbox) == 0
    assert EmailVerificationToken.objects.count() == 0


# TEST-326
@pytest.mark.parametrize(
    "account_state",
    [
        "active",
        "verified",
        "staff",
        "superuser",
        "age_unconfirmed",
    ],
)
def test_ineligible_account_sends_nothing(
    user,
    account_state,
    django_capture_on_commit_callbacks,
):
    if account_state == "active":
        user.is_active = True

    elif account_state == "verified":
        user.email_verified_at = timezone.now()

    elif account_state == "staff":
        user.is_staff = True

    elif account_state == "superuser":
        user.is_superuser = True

    elif account_state == "age_unconfirmed":
        user.age_confirmed_at = None

    user.save()

    with django_capture_on_commit_callbacks(
        execute=True
    ):
        resend_activation_email(email=user.email)

    assert len(mail.outbox) == 0
    assert EmailVerificationToken.objects.count() == 0


# TEST-327
def test_resend_french_email(
    user,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        resend_activation_email(
            email=user.email,
            language="fr",
        )

    assert mail.outbox[0].subject == (
        "PigmentForge - Activez votre compte"
    )


# TEST-328
def test_resend_email_failure_preserves_token(
    user,
    django_capture_on_commit_callbacks,
):
    with patch(
        "apps.accounts.registration_workflow.send_activation_email",
        side_effect=SMTPException(
            "Simulated SMTP failure."
        ),
    ):
        with django_capture_on_commit_callbacks(
            execute=True
        ):
            resend_activation_email(email=user.email)

    assert EmailVerificationToken.objects.filter(
        user=user
    ).count() == 1

    user.refresh_from_db()

    assert user.is_active is False


# TEST-329
def test_resend_page_available(
    client,
    resend_url,
):
    response = client.get(resend_url)

    assert response.status_code == 200
    assert b"Resend activation link" in response.content


# TEST-330
def test_resend_get_does_not_create_token(
    client,
    user,
    resend_url,
):
    client.get(resend_url)

    assert EmailVerificationToken.objects.count() == 0


# TEST-331
def test_resend_http_success(
    client,
    user,
    resend_url,
    complete_url,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        response = client.post(
            resend_url,
            {"email": user.email},
        )

    assert response.status_code == 302
    assert response.url == complete_url
    assert len(mail.outbox) == 1


# TEST-332
def test_resend_http_response_is_neutral(
    client,
    user,
    resend_url,
    complete_url,
):
    known = client.post(
        resend_url,
        {"email": user.email},
        follow=True,
    )

    unknown = client.post(
        resend_url,
        {"email": "unknown@example.com"},
        follow=True,
    )

    assert known.redirect_chain == unknown.redirect_chain

    assert known.redirect_chain == [
        (complete_url, 302)
    ]

    assert known.status_code == unknown.status_code == 200
    assert known.content == unknown.content


# TEST-333
def test_resend_rejects_invalid_email(
    client,
    resend_url,
):
    response = client.post(
        resend_url,
        {"email": "invalid-email"},
    )

    assert response.status_code == 200
    assert "email" in response.context["form"].errors
    assert EmailVerificationToken.objects.count() == 0


# TEST-334
def test_resend_requires_csrf(
    user,
    resend_url,
):
    protected_client = Client(
        enforce_csrf_checks=True
    )

    response = protected_client.post(
        resend_url,
        {"email": user.email},
    )

    assert response.status_code == 403
    assert EmailVerificationToken.objects.count() == 0


# TEST-335
def test_resend_rejects_put(
    client,
    resend_url,
):
    response = client.put(resend_url)

    assert response.status_code == 405


# TEST-336
def test_resend_response_is_not_cached(
    client,
    resend_url,
):
    response = client.get(resend_url)

    assert "no-store" in response["Cache-Control"]


# TEST-337
def test_resend_confirmation_page(
    client,
    complete_url,
):
    response = client.get(complete_url)

    assert response.status_code == 200

    assert (
        b"Activation request received"
        in response.content
    )


# TEST-338
def test_invalid_activation_page_links_to_resend(
    client,
    resend_url,
):
    url = reverse(
        "accounts:activate",
        kwargs={"token": "invalid"},
    )

    response = client.get(url)

    assert response.status_code == 400
    assert resend_url.encode() in response.content


# TEST-339
def test_registration_confirmation_links_to_resend(
    client,
    resend_url,
):
    response = client.get(
        reverse("accounts:registration_complete")
    )

    assert response.status_code == 200
    assert resend_url.encode() in response.content
