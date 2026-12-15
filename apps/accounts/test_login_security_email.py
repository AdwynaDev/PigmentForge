from datetime import timedelta
from smtplib import SMTPException
from unittest.mock import patch

import pytest
from django.contrib.auth import authenticate, get_user_model
from django.core import mail
from django.db import transaction
from django.utils import timezone

from .login_security import hash_identifier, is_login_locked
from .login_security_email import send_login_security_email
from .login_security_models import LoginAttemptState


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="AlertCustodes",
        email="alert@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


def expire_lock(username):
    state = LoginAttemptState.objects.get(
        identifier_hash=hash_identifier(username)
    )

    now = timezone.now()

    state.last_failed_at = now - timedelta(hours=1)
    state.locked_until = now - timedelta(seconds=1)

    state.save(
        update_fields=[
            "last_failed_at",
            "locked_until",
        ]
    )


def generate_failures(username, count):
    for _ in range(count):
        if is_login_locked(username):
            expire_lock(username)

        assert authenticate(
            username=username,
            password="incorrect password",
        ) is None


# TEST-427
def test_security_email_english(user):
    result = send_login_security_email(
        email=user.email,
        language="en",
    )

    assert result is True
    assert len(mail.outbox) == 1

    message = mail.outbox[0]

    assert message.subject == (
        "PigmentForge - Security alert"
    )

    assert message.to == [user.email]
    assert "10 unsuccessful" in message.body
    assert "15 minutes" in message.body


# TEST-428
def test_security_email_french(user):
    result = send_login_security_email(
        email=user.email,
        language="fr",
    )

    assert result is True

    message = mail.outbox[0]

    assert message.subject == (
        "PigmentForge - Alerte de sécurité"
    )

    assert "10 tentatives" in message.body
    assert "15 minutes" in message.body


# TEST-429
def test_security_email_language_fallback(user):
    send_login_security_email(
        email=user.email,
        language="unsupported",
    )

    assert mail.outbox[0].subject == (
        "PigmentForge - Security alert"
    )


# TEST-430
def test_no_notification_before_threshold(
    user,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        generate_failures(user.username, 9)

    assert len(mail.outbox) == 0


# TEST-431
def test_tenth_failure_sends_notification(
    user,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        generate_failures(user.username, 10)

    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [user.email]
    assert is_login_locked(user.username)


# TEST-432
def test_notification_deferred_until_commit(
    user,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ) as callbacks:

        generate_failures(user.username, 10)

        assert len(mail.outbox) == 0

    assert len(callbacks) == 1
    assert len(mail.outbox) == 1


# TEST-433
def test_notification_not_repeated_during_lock(
    user,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        generate_failures(user.username, 10)

        for _ in range(5):
            authenticate(
                username=user.username,
                password="incorrect password",
            )

    assert len(mail.outbox) == 1


# TEST-434
def test_notification_not_repeated_after_threshold(
    user,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        generate_failures(user.username, 16)

    assert len(mail.outbox) == 1


# TEST-435
def test_unknown_user_receives_no_notification(
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        generate_failures("UnknownCustodes", 10)

    assert len(mail.outbox) == 0


# TEST-436
def test_unverified_email_receives_no_notification(
    user,
    django_capture_on_commit_callbacks,
):
    user.email_verified_at = None
    user.save(update_fields=["email_verified_at"])

    with django_capture_on_commit_callbacks(
        execute=True
    ):
        generate_failures(user.username, 10)

    assert len(mail.outbox) == 0


# TEST-437
def test_smtp_failure_does_not_remove_lock(
    user,
    django_capture_on_commit_callbacks,
):
    with patch(
        "apps.accounts.login_security_email.send_mail",
        side_effect=SMTPException(
            "Simulated SMTP failure."
        ),
    ):
        with django_capture_on_commit_callbacks(
            execute=True
        ):
            generate_failures(user.username, 10)

    assert is_login_locked(user.username)

    state = LoginAttemptState.objects.get(
        identifier_hash=hash_identifier(user.username)
    )

    assert state.failed_attempts == 10


# TEST-438
def test_security_email_zero_delivery_result(user):
    with patch(
        "apps.accounts.login_security_email.send_mail",
        return_value=0,
    ):
        result = send_login_security_email(
            email=user.email
        )

    assert result is False


# TEST-439
def test_rollback_prevents_notification(
    user,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ) as callbacks:

        with pytest.raises(RuntimeError):
            with transaction.atomic():
                generate_failures(user.username, 10)

                raise RuntimeError(
                    "Simulated rollback."
                )

    assert len(callbacks) == 0
    assert len(mail.outbox) == 0

    assert not LoginAttemptState.objects.filter(
        identifier_hash=hash_identifier(user.username)
    ).exists()


# TEST-440
def test_new_failure_cycle_can_notify_again(
    user,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        generate_failures(user.username, 10)

        expire_lock(user.username)

        assert authenticate(
            username=user.username,
            password=PASSWORD,
        ) == user

        generate_failures(user.username, 10)

    assert len(mail.outbox) == 2
