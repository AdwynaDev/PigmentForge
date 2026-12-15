from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client
from django.urls import reverse

from .activation import issue_verification_token
from .activation_email import send_activation_email
from .activation_models import EmailVerificationToken


pytestmark = pytest.mark.django_db

User = get_user_model()


@pytest.fixture
def user():
    return User.objects.create_user(
        username="MailCustodes",
        email="activation@example.com",
        password="the forge awakens beneath distant stars",
        age_confirmed_at=None,
    )


@pytest.fixture
def raw_token(user):
    from django.utils import timezone

    user.age_confirmed_at = timezone.now()
    user.save(update_fields=["age_confirmed_at"])

    return issue_verification_token(user=user)


@pytest.fixture
def activation_url(raw_token):
    return reverse(
        "accounts:activate",
        kwargs={"token": raw_token},
    )


# TEST-291
def test_activation_email_english(user, raw_token):
    result = send_activation_email(
        email=user.email,
        raw_token=raw_token,
        base_url="https://pigmentforge.example",
        language="en",
    )

    assert result == 1
    assert len(mail.outbox) == 1

    message = mail.outbox[0]

    assert message.to == [user.email]
    assert message.subject == (
        "PigmentForge - Activate your account"
    )
    assert raw_token in message.body
    assert "24 hours" in message.body


# TEST-292
def test_activation_email_french(user, raw_token):
    send_activation_email(
        email=user.email,
        raw_token=raw_token,
        base_url="https://pigmentforge.example",
        language="fr",
    )

    message = mail.outbox[0]

    assert message.subject == (
        "PigmentForge - Activez votre compte"
    )
    assert "Bienvenue sur PigmentForge" in message.body
    assert "24 heures" in message.body


# TEST-293
def test_activation_email_language_fallback(
    user,
    raw_token,
):
    send_activation_email(
        email=user.email,
        raw_token=raw_token,
        base_url="https://pigmentforge.example",
        language="unsupported",
    )

    assert mail.outbox[0].subject == (
        "PigmentForge - Activate your account"
    )


# TEST-294
def test_activation_email_contains_correct_url(
    user,
    raw_token,
    activation_url,
):
    send_activation_email(
        email=user.email,
        raw_token=raw_token,
        base_url="https://pigmentforge.example/",
    )

    expected_url = (
        "https://pigmentforge.example"
        + activation_url
    )

    assert expected_url in mail.outbox[0].body


# TEST-295
def test_activation_page_available(
    client,
    activation_url,
):
    response = client.get(activation_url)

    assert response.status_code == 200
    assert response.context["activation_pending"] is True


# TEST-296
def test_get_does_not_activate_account(
    client,
    user,
    activation_url,
):
    client.get(activation_url)

    user.refresh_from_db()

    token = EmailVerificationToken.objects.get(
        user=user
    )

    assert user.is_active is False
    assert user.email_verified_at is None
    assert token.used_at is None


# TEST-297
def test_post_activates_account(
    client,
    user,
    activation_url,
):
    response = client.post(activation_url)

    user.refresh_from_db()

    assert response.status_code == 200
    assert response.context["activation_success"] is True
    assert user.is_active is True
    assert user.email_verified_at is not None


# TEST-298
def test_used_link_rejected(
    client,
    activation_url,
):
    client.post(activation_url)

    response = client.post(activation_url)

    assert response.status_code == 400
    assert response.context["activation_invalid"] is True


# TEST-299
def test_unknown_link_rejected(client):
    url = reverse(
        "accounts:activate",
        kwargs={"token": "A" * 43},
    )

    response = client.get(url)

    assert response.status_code == 400
    assert response.context["activation_invalid"] is True


# TEST-300
def test_malformed_link_rejected(client):
    url = reverse(
        "accounts:activate",
        kwargs={"token": "invalid"},
    )

    response = client.get(url)

    assert response.status_code == 400


# TEST-301
def test_expired_link_rejected(
    client,
    user,
    activation_url,
):
    token = EmailVerificationToken.objects.get(
        user=user
    )

    token.created_at -= timedelta(hours=25)
    token.expires_at -= timedelta(hours=25)

    token.save(
        update_fields=[
            "created_at",
            "expires_at",
        ]
    )

    response = client.get(activation_url)

    assert response.status_code == 400


# TEST-302
def test_activation_requires_csrf(
    user,
    activation_url,
):
    protected_client = Client(
        enforce_csrf_checks=True
    )

    response = protected_client.post(
        activation_url
    )

    user.refresh_from_db()

    assert response.status_code == 403
    assert user.is_active is False


# TEST-303
def test_activation_with_valid_csrf(
    user,
    activation_url,
):
    protected_client = Client(
        enforce_csrf_checks=True
    )

    protected_client.get(activation_url)

    response = protected_client.post(
        activation_url,
        {
            "csrfmiddlewaretoken": (
                protected_client.cookies[
                    "csrftoken"
                ].value
            ),
        },
    )

    user.refresh_from_db()

    assert response.status_code == 200
    assert user.is_active is True


# TEST-304
def test_activation_security_headers(
    client,
    activation_url,
):
    response = client.get(activation_url)

    assert response["Referrer-Policy"] == "same-origin"
    assert response["X-Robots-Tag"] == "noindex, nofollow"
    assert "no-store" in response["Cache-Control"]


# TEST-305
def test_activation_rejects_put(
    client,
    activation_url,
):
    response = client.put(activation_url)

    assert response.status_code == 405


# TEST-316
def test_activation_accepts_same_origin(
    user,
    activation_url,
):
    protected_client = Client(
        enforce_csrf_checks=True
    )

    protected_client.get(activation_url)

    response = protected_client.post(
        activation_url,
        {
            "csrfmiddlewaretoken": (
                protected_client.cookies[
                    "csrftoken"
                ].value
            ),
        },
        HTTP_ORIGIN="http://testserver",
    )

    user.refresh_from_db()

    assert response.status_code == 200
    assert user.is_active is True


# TEST-317
@pytest.mark.parametrize(
    "invalid_origin",
    [
        "null",
        "https://untrusted.example",
    ],
)
def test_activation_rejects_invalid_origin(
    user,
    activation_url,
    invalid_origin,
):
    protected_client = Client(
        enforce_csrf_checks=True
    )

    protected_client.get(activation_url)

    response = protected_client.post(
        activation_url,
        {
            "csrfmiddlewaretoken": (
                protected_client.cookies[
                    "csrftoken"
                ].value
            ),
        },
        HTTP_ORIGIN=invalid_origin,
    )

    user.refresh_from_db()

    token = EmailVerificationToken.objects.get(
        user=user
    )

    assert response.status_code == 403
    assert user.is_active is False
    assert token.used_at is None


# TEST-318
def test_used_link_get_rejected(
    client,
    activation_url,
):
    client.post(activation_url)

    response = client.get(activation_url)

    assert response.status_code == 400
    assert response.context["activation_invalid"] is True
