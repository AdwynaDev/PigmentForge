from smtplib import SMTPException
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .activation import activate_user, hash_token
from .activation_models import EmailVerificationToken
from .models import LegalDocument
from .registration_workflow import register_and_send_activation


pytestmark = pytest.mark.django_db

User = get_user_model()


@pytest.fixture
def registration_data():
    documents = {}

    for document_type in ("terms", "privacy"):
        documents[document_type] = (
            LegalDocument.objects.create(
                document_type=document_type,
                version="1.0.0",
                language="en",
                title=f"Test {document_type}",
                content="Automated test document.",
                status="published",
                published_at=timezone.now(),
            )
        )

    return {
        "username": "WorkflowCustodes",
        "email": "workflow@example.com",
        "password": "the forge awakens beneath distant stars",
        "language": "en",
        "age_confirmed": True,
        "terms_accepted": True,
        "privacy_acknowledged": True,
        "terms_document_id": documents["terms"].pk,
        "privacy_document_id": documents["privacy"].pk,
    }


@pytest.fixture(autouse=True)
def mock_breach_detection():
    with patch(
        "apps.accounts.validators.CompromisedPasswordValidator.validate",
        return_value=None,
    ):
        yield


# TEST-306
def test_workflow_creates_inactive_user(registration_data):
    user = register_and_send_activation(
        **registration_data
    )

    assert user.is_active is False
    assert user.email_verified_at is None
    assert user.legal_acceptances.count() == 2


# TEST-307
def test_workflow_creates_verification_token(registration_data):
    user = register_and_send_activation(
        **registration_data
    )

    assert EmailVerificationToken.objects.filter(
        user=user
    ).count() == 1


# TEST-308
def test_email_is_deferred_until_commit(
    registration_data,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ) as callbacks:

        register_and_send_activation(
            **registration_data
        )

        assert len(mail.outbox) == 0

    assert len(callbacks) == 1
    assert len(mail.outbox) == 1


# TEST-309
def test_workflow_email_recipient(
    registration_data,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        register_and_send_activation(
            **registration_data
        )

    assert mail.outbox[0].to == [
        registration_data["email"]
    ]


# TEST-310
def test_workflow_email_contains_valid_token(
    registration_data,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        user = register_and_send_activation(
            **registration_data
        )

    url = next(
        line.strip()
        for line in mail.outbox[0].body.splitlines()
        if line.startswith("https://")
    )

    raw_token = url.rstrip("/").split("/")[-1]

    token = EmailVerificationToken.objects.get(
        user=user
    )

    assert token.token_hash == hash_token(raw_token)


# TEST-311
def test_complete_registration_and_activation(
    registration_data,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ):
        user = register_and_send_activation(
            **registration_data
        )

    url = next(
        line.strip()
        for line in mail.outbox[0].body.splitlines()
        if line.startswith("https://")
    )

    raw_token = url.rstrip("/").split("/")[-1]

    activate_user(raw_token=raw_token)

    user.refresh_from_db()

    assert user.is_active is True
    assert user.email_verified_at is not None
    assert user.legal_acceptances.count() == 2


# TEST-312
def test_token_failure_rolls_back_registration(
    registration_data,
):
    with patch(
        "apps.accounts.registration_workflow.issue_verification_token",
        side_effect=ValidationError("Token generation failed."),
    ):
        with pytest.raises(ValidationError):
            register_and_send_activation(
                **registration_data
            )

    assert User.objects.count() == 0
    assert EmailVerificationToken.objects.count() == 0


# TEST-313
def test_rollback_prevents_email_delivery(
    registration_data,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(
        execute=True
    ) as callbacks:

        with pytest.raises(RuntimeError):
            with transaction.atomic():
                register_and_send_activation(
                    **registration_data
                )

                raise RuntimeError("Simulated rollback.")

    assert len(callbacks) == 0
    assert len(mail.outbox) == 0
    assert User.objects.count() == 0
    assert EmailVerificationToken.objects.count() == 0


# TEST-314
def test_email_failure_preserves_account(
    registration_data,
    django_capture_on_commit_callbacks,
):
    with patch(
        "apps.accounts.registration_workflow.send_activation_email",
        side_effect=SMTPException("Simulated SMTP failure."),
    ):
        with django_capture_on_commit_callbacks(
            execute=True
        ):
            user = register_and_send_activation(
                **registration_data
            )

    user.refresh_from_db()

    assert user.is_active is False

    assert EmailVerificationToken.objects.filter(
        user=user
    ).exists()


# TEST-315
def test_failed_registration_sends_no_email(
    registration_data,
    django_capture_on_commit_callbacks,
):
    registration_data["terms_accepted"] = False

    with django_capture_on_commit_callbacks(
        execute=True
    ) as callbacks:

        with pytest.raises(ValidationError):
            register_and_send_activation(
                **registration_data
            )

    assert len(callbacks) == 0
    assert len(mail.outbox) == 0
    assert User.objects.count() == 0
