from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import LegalAcceptance, LegalDocument
from .registration import register_user


pytestmark = pytest.mark.django_db

User = get_user_model()


@pytest.fixture
def registration_data():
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

    return {
        "username": "SecurityCustodes",
        "email": "security@example.com",
        "password": "the forge awakens beneath distant stars",
        "language": "fr",
        "age_confirmed": True,
        "terms_accepted": True,
        "privacy_acknowledged": True,
        "terms_document_id": documents["terms"].pk,
        "privacy_document_id": documents["privacy"].pk,
    }


@pytest.fixture(autouse=True)
def mock_password_validation():
    with patch(
        "apps.accounts.registration.validate_password"
    ) as validator:
        yield validator


# TEST-229
def test_age_confirmation_recorded(registration_data):
    user = register_user(**registration_data)

    user.refresh_from_db()

    assert user.age_confirmed_at is not None


# TEST-230
def test_age_confirmation_timestamp_is_current(
    registration_data,
):
    before = timezone.now()

    user = register_user(**registration_data)

    after = timezone.now()

    user.refresh_from_db()

    assert before <= user.age_confirmed_at <= after


# TEST-231
def test_age_confirmation_timestamp_is_timezone_aware(
    registration_data,
):
    user = register_user(**registration_data)

    user.refresh_from_db()

    assert timezone.is_aware(user.age_confirmed_at)


# TEST-232
def test_direct_user_creation_does_not_invent_confirmation():
    user = User.objects.create_user(
        username="DirectCustodes",
        email="direct@example.com",
        password="a separate password for automated tests",
    )

    assert user.age_confirmed_at is None


# TEST-233
def test_superuser_creation_does_not_invent_confirmation():
    user = User.objects.create_superuser(
        username="AdminCustodes",
        email="admin@example.com",
        password="a separate password for automated tests",
    )

    assert user.age_confirmed_at is None


# TEST-234
@pytest.mark.parametrize(
    "invalid_confirmation",
    [None, 1, "true", "yes"],
)
def test_age_confirmation_requires_explicit_boolean(
    registration_data,
    invalid_confirmation,
):
    registration_data["age_confirmed"] = invalid_confirmation

    with pytest.raises(ValidationError) as error:
        register_user(**registration_data)

    assert error.value.code == "age_confirmation_required"

    assert User.objects.count() == 0
    assert LegalAcceptance.objects.count() == 0


# TEST-235
def test_registration_acceptances_follow_age_confirmation(
    registration_data,
):
    user = register_user(**registration_data)

    assert user.legal_acceptances.count() == 2

    assert all(
        acceptance.accepted_at >= user.age_confirmed_at
        for acceptance in user.legal_acceptances.all()
    )


# TEST-236
def test_unsupported_registration_language(
    registration_data,
):
    registration_data["language"] = "de"

    with pytest.raises(ValidationError) as error:
        register_user(**registration_data)

    assert error.value.code == "unsupported_language"

    assert User.objects.count() == 0
    assert LegalAcceptance.objects.count() == 0
