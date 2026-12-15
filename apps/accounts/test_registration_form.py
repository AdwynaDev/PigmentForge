from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model

from .forms import RegistrationForm


pytestmark = pytest.mark.django_db

User = get_user_model()


@pytest.fixture
def registration_data():
    return {
        "username": "NewCustodes",
        "email": "custodes@example.com",
        "password": "the forge awakens beneath distant stars",
        "password_confirmation": (
            "the forge awakens beneath distant stars"
        ),
        "age_confirmed": True,
        "terms_accepted": True,
        "privacy_acknowledged": True,
        "terms_document_id": 1,
        "privacy_document_id": 2,
    }


@pytest.fixture(autouse=True)
def mock_password_validation():
    with patch(
        "apps.accounts.forms.validate_password"
    ) as validator:
        yield validator


# TEST-179
def test_valid_registration_form(registration_data):
    form = RegistrationForm(data=registration_data)

    assert form.is_valid(), form.errors


# TEST-180
def test_username_required(registration_data):
    registration_data["username"] = ""

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "username" in form.errors


# TEST-181
def test_username_too_short(registration_data):
    registration_data["username"] = "AB"

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "username" in form.errors


# TEST-182
def test_username_too_long(registration_data):
    registration_data["username"] = "A" * 31

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "username" in form.errors


# TEST-183
def test_invalid_username_characters(registration_data):
    registration_data["username"] = "Invalid@User"

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "username" in form.errors


# TEST-184
def test_username_with_spaces_rejected(registration_data):
    registration_data["username"] = "New Custodes"

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "username" in form.errors


# TEST-185
def test_duplicate_username_case_insensitive(
    registration_data,
):
    User.objects.create_user(
        username="NEWCUSTODES",
        email="existing@example.com",
        password="a separate password for automated tests",
    )

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()

    assert (
        form.errors.as_data()["username"][0].code
        == "username_unavailable"
    )


# TEST-186
def test_email_required(registration_data):
    registration_data["email"] = ""

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "email" in form.errors


# TEST-187
def test_invalid_email_rejected(registration_data):
    registration_data["email"] = "invalid-email"

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "email" in form.errors


# TEST-188
def test_email_normalization(registration_data):
    registration_data["email"] = (
        "  CUSTODES@EXAMPLE.COM  "
    )

    form = RegistrationForm(data=registration_data)

    assert form.is_valid(), form.errors

    assert (
        form.cleaned_data["email"]
        == "custodes@example.com"
    )


# TEST-189
def test_password_required(registration_data):
    registration_data["password"] = ""

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "password" in form.errors


# TEST-190
def test_password_minimum_length(registration_data):
    registration_data["password"] = "A" * 14
    registration_data["password_confirmation"] = "A" * 14

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "password" in form.errors


# TEST-191
def test_password_maximum_length(registration_data):
    registration_data["password"] = "A" * 129
    registration_data["password_confirmation"] = "A" * 129

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "password" in form.errors


# TEST-192
def test_password_spaces_preserved(registration_data):
    password = "  a password containing spaces  "

    registration_data["password"] = password
    registration_data["password_confirmation"] = password

    form = RegistrationForm(data=registration_data)

    assert form.is_valid(), form.errors

    assert form.cleaned_data["password"] == password


# TEST-193
def test_password_confirmation_required(registration_data):
    registration_data["password_confirmation"] = ""

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "password_confirmation" in form.errors


# TEST-194
def test_password_confirmation_mismatch(registration_data):
    registration_data["password_confirmation"] = (
        "a completely different password"
    )

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()

    assert (
        form.errors.as_data()[
            "password_confirmation"
        ][0].code
        == "password_mismatch"
    )


# TEST-195
def test_age_confirmation_required(registration_data):
    registration_data["age_confirmed"] = False

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "age_confirmed" in form.errors


# TEST-196
def test_terms_acceptance_required(registration_data):
    registration_data["terms_accepted"] = False

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "terms_accepted" in form.errors


# TEST-197
def test_privacy_acknowledgement_required(registration_data):
    registration_data["privacy_acknowledged"] = False

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "privacy_acknowledged" in form.errors


# TEST-198
def test_terms_document_id_required(registration_data):
    registration_data.pop("terms_document_id")

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "terms_document_id" in form.errors


# TEST-199
def test_privacy_document_id_required(registration_data):
    registration_data.pop("privacy_document_id")

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "privacy_document_id" in form.errors


# TEST-200
def test_negative_document_id_rejected(registration_data):
    registration_data["terms_document_id"] = -1

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()
    assert "terms_document_id" in form.errors


# TEST-201
def test_password_validator_called(
    registration_data,
    mock_password_validation,
):
    form = RegistrationForm(data=registration_data)

    assert form.is_valid(), form.errors

    mock_password_validation.assert_called_once()

    candidate = (
        mock_password_validation.call_args.kwargs["user"]
    )

    assert candidate.username == registration_data["username"]
    assert candidate.email == registration_data["email"]


# TEST-202
def test_password_validator_error_displayed(
    registration_data,
    mock_password_validation,
):
    from django.core.exceptions import ValidationError

    mock_password_validation.side_effect = ValidationError(
        "Compromised password.",
        code="password_compromised",
    )

    form = RegistrationForm(data=registration_data)

    assert not form.is_valid()

    assert (
        form.errors.as_data()["password"][0].code
        == "password_compromised"
    )


# TEST-203
def test_form_validation_does_not_create_user(
    registration_data,
):
    initial_count = User.objects.count()

    form = RegistrationForm(data=registration_data)

    assert form.is_valid(), form.errors

    assert User.objects.count() == initial_count
