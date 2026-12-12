from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.utils import timezone

from .models import LegalAcceptance, LegalDocument
from .registration import (
    get_current_legal_documents,
    register_user,
)


pytestmark = pytest.mark.django_db

User = get_user_model()


@pytest.fixture
def legal_documents():
    documents = {}

    for document_type in ("terms", "privacy"):
        documents[document_type] = LegalDocument.objects.create(
            document_type=document_type,
            version="1.0.0",
            language="fr",
            title="Test legal document",
            content="Content reserved for automated tests.",
            status="published",
            published_at=timezone.now(),
        )

    return documents


@pytest.fixture
def registration_data(legal_documents):
    return {
        "username": "NewCustodes",
        "email": "custodes@example.com",
        "password": "the forge awakens beneath distant stars",
        "language": "fr",
        "age_confirmed": True,
        "terms_accepted": True,
        "privacy_acknowledged": True,
        "terms_document_id": legal_documents["terms"].pk,
        "privacy_document_id": legal_documents["privacy"].pk,
    }


@pytest.fixture(autouse=True)
def mock_password_validation():
    with patch(
        "apps.accounts.registration.validate_password"
    ) as validator:
        yield validator


# TEST-204
def test_current_legal_documents(legal_documents):
    documents = get_current_legal_documents("fr")

    assert documents == legal_documents


# TEST-205
def test_unsupported_language_rejected():
    with pytest.raises(ValidationError) as error:
        get_current_legal_documents("de")

    assert error.value.code == "unsupported_language"


# TEST-206
def test_missing_legal_documents_rejected():
    with pytest.raises(ValidationError) as error:
        get_current_legal_documents("fr")

    assert error.value.code == "legal_documents_unavailable"


# TEST-207
def test_registration_creates_user(registration_data):
    user = register_user(**registration_data)

    assert user.pk is not None
    assert User.objects.filter(pk=user.pk).exists()


# TEST-208
def test_registered_user_is_inactive(registration_data):
    user = register_user(**registration_data)

    user.refresh_from_db()

    assert user.is_active is False


# TEST-209
def test_registered_email_is_unverified(registration_data):
    user = register_user(**registration_data)

    assert user.email_verified_at is None


# TEST-210
def test_registration_preserves_username(registration_data):
    user = register_user(**registration_data)

    assert user.username == "NewCustodes"


# TEST-211
def test_registration_normalizes_email(registration_data):
    registration_data["email"] = (
        "  CUSTODES@EXAMPLE.COM  "
    )

    user = register_user(**registration_data)

    assert user.email == "custodes@example.com"


# TEST-212
def test_registration_hashes_password(registration_data):
    user = register_user(**registration_data)

    assert user.password != registration_data["password"]

    assert user.check_password(
        registration_data["password"]
    )


# TEST-213
def test_registration_creates_regular_user(registration_data):
    user = register_user(**registration_data)

    assert user.is_staff is False
    assert user.is_superuser is False


# TEST-214
def test_registration_creates_two_acceptances(
    registration_data,
):
    user = register_user(**registration_data)

    assert user.legal_acceptances.count() == 2


# TEST-215
def test_registration_records_exact_documents(
    registration_data,
    legal_documents,
):
    user = register_user(**registration_data)

    accepted_ids = set(
        user.legal_acceptances.values_list(
            "document_id",
            flat=True,
        )
    )

    assert accepted_ids == {
        legal_documents["terms"].pk,
        legal_documents["privacy"].pk,
    }


# TEST-216
def test_acceptance_timestamps_recorded(registration_data):
    user = register_user(**registration_data)

    assert all(
        acceptance.accepted_at is not None
        for acceptance in user.legal_acceptances.all()
    )


# TEST-217
def test_registration_requires_age_confirmation(
    registration_data,
):
    registration_data["age_confirmed"] = False

    with pytest.raises(ValidationError) as error:
        register_user(**registration_data)

    assert error.value.code == "age_confirmation_required"
    assert User.objects.count() == 0


# TEST-218
def test_registration_requires_terms_acceptance(
    registration_data,
):
    registration_data["terms_accepted"] = False

    with pytest.raises(ValidationError) as error:
        register_user(**registration_data)

    assert error.value.code == "terms_acceptance_required"
    assert User.objects.count() == 0


# TEST-219
def test_registration_requires_privacy_acknowledgement(
    registration_data,
):
    registration_data["privacy_acknowledged"] = False

    with pytest.raises(ValidationError) as error:
        register_user(**registration_data)

    assert (
        error.value.code
        == "privacy_acknowledgement_required"
    )

    assert User.objects.count() == 0


# TEST-220
def test_invalid_terms_document_rejected(registration_data):
    registration_data["terms_document_id"] = 0

    with pytest.raises(ValidationError) as error:
        register_user(**registration_data)

    assert error.value.code == "legal_documents_changed"
    assert User.objects.count() == 0


# TEST-221
def test_invalid_privacy_document_rejected(registration_data):
    registration_data["privacy_document_id"] = 0

    with pytest.raises(ValidationError) as error:
        register_user(**registration_data)

    assert error.value.code == "legal_documents_changed"
    assert User.objects.count() == 0


# TEST-222
def test_swapped_legal_documents_rejected(registration_data):
    (
        registration_data["terms_document_id"],
        registration_data["privacy_document_id"],
    ) = (
        registration_data["privacy_document_id"],
        registration_data["terms_document_id"],
    )

    with pytest.raises(ValidationError) as error:
        register_user(**registration_data)

    assert error.value.code == "legal_documents_changed"


# TEST-223
def test_duplicate_username_rejected(registration_data):
    User.objects.create_user(
        username="NEWCUSTODES",
        email="existing@example.com",
        password="a separate password for automated tests",
    )

    with pytest.raises(ValidationError) as error:
        register_user(**registration_data)

    assert error.value.code == "registration_conflict"
    assert User.objects.count() == 1


# TEST-224
def test_duplicate_email_rejected(registration_data):
    User.objects.create_user(
        username="ExistingCustodes",
        email="CUSTODES@EXAMPLE.COM",
        password="a separate password for automated tests",
    )

    with pytest.raises(ValidationError) as error:
        register_user(**registration_data)

    assert error.value.code == "registration_conflict"
    assert User.objects.count() == 1


# TEST-225
def test_password_validation_failure_prevents_registration(
    registration_data,
    mock_password_validation,
):
    mock_password_validation.side_effect = ValidationError(
        "Compromised password.",
        code="password_compromised",
    )

    with pytest.raises(ValidationError) as error:
        register_user(**registration_data)

    assert error.value.code == "password_compromised"
    assert User.objects.count() == 0
    assert LegalAcceptance.objects.count() == 0


# TEST-226
def test_registration_transaction_rollback(registration_data):
    with patch.object(
        LegalAcceptance.objects,
        "bulk_create",
        side_effect=IntegrityError(
            "Simulated acceptance failure."
        ),
    ):
        with pytest.raises(ValidationError) as error:
            register_user(**registration_data)

    assert error.value.code == "registration_conflict"
    assert User.objects.count() == 0
    assert LegalAcceptance.objects.count() == 0


# TEST-227
def test_outdated_legal_document_rejected(
    registration_data,
    legal_documents,
):
    LegalDocument.objects.filter(
        pk=legal_documents["terms"].pk,
    ).update(
        status="archived",
        updated_at=timezone.now(),
    )

    LegalDocument.objects.create(
        document_type="terms",
        version="2.0.0",
        language="fr",
        title="Updated legal document",
        content="Updated test content.",
        status="published",
        published_at=timezone.now(),
    )

    with pytest.raises(ValidationError) as error:
        register_user(**registration_data)

    assert error.value.code == "legal_documents_changed"
    assert User.objects.count() == 0
    assert LegalAcceptance.objects.count() == 0


# TEST-228
def test_registration_without_current_documents(
    registration_data,
    legal_documents,
):
    LegalDocument.objects.filter(
        pk=legal_documents["privacy"].pk,
    ).update(
        status="archived",
        updated_at=timezone.now(),
    )

    with pytest.raises(ValidationError) as error:
        register_user(**registration_data)

    assert error.value.code == "legal_documents_unavailable"
    assert User.objects.count() == 0
