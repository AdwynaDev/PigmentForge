from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from .login_security import hash_identifier
from .login_security_models import LoginAttemptState
from .password_reset_workflow import complete_password_recovery, initiate_password_recovery
from .preference_models import AccountPreferences
from .two_factor_models import TwoFactorChallenge, TwoFactorSettings


pytestmark = pytest.mark.django_db
PASSWORD = "the forge awakens beneath distant stars"


@pytest.fixture
def painter():
    user = get_user_model().objects.create_user(
        username="MailPainter",
        email="mailpainter@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )
    AccountPreferences.objects.create(user=user, language="fr")
    return user


def sign_in(client, user, agent="Forge Browser A"):
    return client.post(
        reverse("accounts:login"),
        {"username": user.username, "password": PASSWORD},
        HTTP_ACCEPT_LANGUAGE="en",
        HTTP_USER_AGENT=agent,
        REMOTE_ADDR="192.0.2.34",
    )


def test_recovery_uses_recipient_language_without_disclosing_account(
    client, painter, django_capture_on_commit_callbacks,
):
    url = reverse("accounts:password_reset")
    with patch("apps.accounts.password_reset_workflow.send_password_reset_email") as send:
        with django_capture_on_commit_callbacks(execute=True):
            unknown = client.post(url, {"email": "unknown@example.com"})
        send.assert_not_called()
        with django_capture_on_commit_callbacks(execute=True):
            known = client.post(url, {"email": painter.email}, HTTP_ACCEPT_LANGUAGE="en")
        assert known.status_code == unknown.status_code == 302
        assert known.url == unknown.url == reverse("accounts:password_reset_sent")
        send.assert_called_once()
        assert send.call_args.kwargs["language"] == "fr"
        assert send.call_args.kwargs["email"] == painter.email


@pytest.mark.parametrize(("fallback", "expected"), [("fr-CA", "fr"), ("de", "en")])
def test_automatic_recovery_uses_supported_request_language(
    painter, rf, django_capture_on_commit_callbacks, fallback, expected,
):
    AccountPreferences.objects.filter(user=painter).update(language="auto")
    request = rf.post("/", REMOTE_ADDR="192.0.2.34")
    request.LANGUAGE_CODE = fallback
    with patch("apps.accounts.password_reset_workflow.send_password_reset_email") as send:
        with django_capture_on_commit_callbacks(execute=True):
            initiate_password_recovery(request=request, email=painter.email)
        send.assert_called_once()
        assert send.call_args.kwargs["language"] == expected


def test_recovery_confirmation_uses_saved_language(
    painter, rf, django_capture_on_commit_callbacks,
):
    request = rf.post("/", REMOTE_ADDR="192.0.2.34")
    request.LANGUAGE_CODE = "en"
    with patch("apps.accounts.password_reset_workflow.send_password_reset_email") as send:
        with django_capture_on_commit_callbacks(execute=True):
            initiate_password_recovery(request=request, email=painter.email)
        details = send.call_args.kwargs
    with (
        patch("apps.accounts.validators.is_password_compromised", return_value=False),
        patch("apps.accounts.password_reset_workflow.send_password_reset_complete_email") as done,
        django_capture_on_commit_callbacks(execute=True),
    ):
        complete_password_recovery(
            request=request,
            uid=details["uid"],
            token=details["token"],
            new_password="Another bright star over the forge 7!",
        )
    done.assert_called_once_with(email=painter.email, language="fr")


def test_anonymous_login_and_resend_use_recipient_language(
    client, painter, django_capture_on_commit_callbacks,
):
    TwoFactorSettings.objects.create(user=painter, enabled=True, enabled_at=timezone.now())
    with patch("apps.accounts.two_factor_login.send_two_factor_email") as send:
        with django_capture_on_commit_callbacks(execute=True):
            assert sign_in(client, painter).url == reverse("accounts:two_factor_login")
        send.assert_called_once()
        assert send.call_args.kwargs["language"] == "fr"

    TwoFactorChallenge.objects.filter(user=painter).update(
        created_at=timezone.now() - timedelta(seconds=65),
    )
    with patch("apps.accounts.two_factor_resend.send_two_factor_email") as resend:
        with django_capture_on_commit_callbacks(execute=True):
            client.post(reverse("accounts:two_factor_login_resend"), HTTP_ACCEPT_LANGUAGE="en")
        resend.assert_called_once()
        assert resend.call_args.kwargs["language"] == "fr"


def test_new_device_alert_uses_saved_language(
    client, painter, django_capture_on_commit_callbacks,
):
    sign_in(client, painter)
    client.post(reverse("accounts:logout"))
    with patch("apps.accounts.device_detection.send_new_device_email") as send:
        with django_capture_on_commit_callbacks(execute=True):
            sign_in(client, painter, agent="Forge Browser B")
        send.assert_called_once()
        assert send.call_args.kwargs["language"] == "fr"


def test_login_alert_uses_recipient_language(
    client, painter, django_capture_on_commit_callbacks,
):
    LoginAttemptState.objects.create(
        identifier_hash=hash_identifier(painter.username),
        failed_attempts=9,
        last_failed_at=timezone.now() - timedelta(minutes=2),
    )
    with patch("apps.accounts.backends.send_login_security_email") as send:
        with django_capture_on_commit_callbacks(execute=True):
            client.post(
                reverse("accounts:login"),
                {"username": painter.username, "password": "unrelated typed password"},
                HTTP_ACCEPT_LANGUAGE="en",
                REMOTE_ADDR="192.0.2.34",
            )
        send.assert_called_once_with(email=painter.email, language="fr")


def test_preference_read_error_preserves_security_mail_language(painter):
    from django.db import DatabaseError
    from .preference_services import recipient_language

    with patch.object(AccountPreferences.objects, "filter", side_effect=DatabaseError):
        assert recipient_language(painter, "en") == "en"
