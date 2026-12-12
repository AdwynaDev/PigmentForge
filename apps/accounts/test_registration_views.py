from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .models import LegalDocument


pytestmark = pytest.mark.django_db

User = get_user_model()


@pytest.fixture
def legal_documents():
    documents = {}

    for language in ("fr", "en"):
        for document_type in ("terms", "privacy"):
            documents[document_type, language] = (
                LegalDocument.objects.create(
                    document_type=document_type,
                    version="1.0.0",
                    language=language,
                    title=f"Test {document_type}",
                    content="Automated test document.",
                    status="published",
                    published_at=timezone.now(),
                )
            )

    return documents


@pytest.fixture
def registration_url():
    return reverse("accounts:register")


@pytest.fixture
def registration_data(
    client,
    registration_url,
    legal_documents,
):
    response = client.get(registration_url)

    assert response.status_code == 200

    return {
        "username": "HttpCustodes",
        "email": "http@example.com",
        "password": "the forge awakens beneath distant stars",
        "password_confirmation": (
            "the forge awakens beneath distant stars"
        ),
        "age_confirmed": "on",
        "terms_accepted": "on",
        "privacy_acknowledged": "on",
        "terms_document_id": response.context["terms"].pk,
        "privacy_document_id": response.context["privacy"].pk,
        "legal_signature": response.context["legal_signature"],
    }


@pytest.fixture(autouse=True)
def mock_breach_detection():
    with patch(
        "apps.accounts.validators.CompromisedPasswordValidator.validate",
        return_value=None,
    ):
        yield


# TEST-237
def test_registration_url(registration_url):
    assert registration_url == "/accounts/register/"


# TEST-238
def test_registration_page_available(
    client,
    registration_url,
    legal_documents,
):
    response = client.get(registration_url)

    assert response.status_code == 200


# TEST-239
def test_registration_template(
    client,
    registration_url,
    legal_documents,
):
    response = client.get(registration_url)

    assert "accounts/register.html" in [
        template.name
        for template in response.templates
    ]


# TEST-240
def test_registration_displays_legal_documents(
    client,
    registration_url,
    legal_documents,
):
    response = client.get(registration_url)

    assert b"Test terms" in response.content
    assert b"Test privacy" in response.content
    assert b"1.0.0" in response.content


# TEST-241
def test_registration_unavailable_without_documents(
    client,
    registration_url,
):
    response = client.get(registration_url)

    assert response.status_code == 503


# TEST-242
def test_registration_get_does_not_create_user(
    client,
    registration_url,
    legal_documents,
):
    client.get(registration_url)

    assert User.objects.count() == 0


# TEST-243
def test_successful_registration_redirects(
    client,
    registration_url,
    registration_data,
):
    response = client.post(
        registration_url,
        registration_data,
    )

    assert response.status_code == 302

    assert response.url == reverse(
        "accounts:registration_complete"
    )


# TEST-244
def test_http_registration_creates_inactive_user(
    client,
    registration_url,
    registration_data,
):
    client.post(
        registration_url,
        registration_data,
    )

    user = User.objects.get(
        username="HttpCustodes",
    )

    assert user.is_active is False
    assert user.email_verified_at is None
    assert user.age_confirmed_at is not None
    assert user.legal_acceptances.count() == 2


# TEST-245
def test_http_registration_hashes_password(
    client,
    registration_url,
    registration_data,
):
    client.post(
        registration_url,
        registration_data,
    )

    user = User.objects.get(
        username="HttpCustodes",
    )

    assert user.password.startswith("argon2$")

    assert user.check_password(
        registration_data["password"]
    )


# TEST-246
def test_invalid_signature_rejected(
    client,
    registration_url,
    registration_data,
):
    registration_data["legal_signature"] = "invalid"

    response = client.post(
        registration_url,
        registration_data,
    )

    assert response.status_code == 400
    assert User.objects.count() == 0


# TEST-247
def test_missing_signature_rejected(
    client,
    registration_url,
    registration_data,
):
    registration_data.pop("legal_signature")

    response = client.post(
        registration_url,
        registration_data,
    )

    assert response.status_code == 400
    assert User.objects.count() == 0


# TEST-248
def test_tampered_document_id_rejected(
    client,
    registration_url,
    registration_data,
):
    registration_data["terms_document_id"] += 1000

    client.post(
        registration_url,
        registration_data,
    )

    assert User.objects.count() == 0


# TEST-249
def test_missing_age_confirmation_rejected(
    client,
    registration_url,
    registration_data,
):
    registration_data.pop("age_confirmed")

    response = client.post(
        registration_url,
        registration_data,
    )

    assert "age_confirmed" in response.context["form"].errors
    assert User.objects.count() == 0


# TEST-250
def test_password_mismatch_rejected(
    client,
    registration_url,
    registration_data,
):
    registration_data["password_confirmation"] = (
        "a completely different password"
    )

    response = client.post(
        registration_url,
        registration_data,
    )

    assert (
        "password_confirmation"
        in response.context["form"].errors
    )

    assert User.objects.count() == 0


# TEST-251
def test_csrf_protection(
    registration_url,
    registration_data,
):
    protected_client = Client(
        enforce_csrf_checks=True,
    )

    response = protected_client.post(
        registration_url,
        registration_data,
    )

    assert response.status_code == 403
    assert User.objects.count() == 0


# TEST-252
def test_registration_rejects_put(
    client,
    registration_url,
):
    response = client.put(registration_url)

    assert response.status_code == 405


# TEST-253
def test_registration_response_is_not_cached(
    client,
    registration_url,
    legal_documents,
):
    response = client.get(registration_url)

    assert "no-store" in response["Cache-Control"]


# TEST-254
def test_registration_complete_page(client):
    response = client.get(
        reverse("accounts:registration_complete")
    )

    assert response.status_code == 200

    assert b"Registration complete" in response.content
