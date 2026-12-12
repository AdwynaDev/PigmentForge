from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.exceptions import ValidationError
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .models import LegalDocument
from .views import LEGAL_SIGNATURE_SALT


pytestmark = pytest.mark.django_db

User = get_user_model()


@pytest.fixture
def registration_url():
    return reverse("accounts:register")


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


@pytest.fixture(autouse=True)
def mock_breach_detection():
    with patch(
        "apps.accounts.validators.CompromisedPasswordValidator.validate",
        return_value=None,
    ) as validator:
        yield validator


def build_registration_data(response):
    return {
        "username": "SecureCustodes",
        "email": "secure@example.com",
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


# TEST-255
def test_expired_legal_signature_rejected(
    client,
    registration_url,
    legal_documents,
):
    response = client.get(registration_url)
    data = build_registration_data(response)

    signed_data = signing.loads(
        data["legal_signature"],
        salt=LEGAL_SIGNATURE_SALT,
    )

    with patch(
        "django.core.signing.time.time",
        return_value=1000,
    ):
        data["legal_signature"] = signing.dumps(
            signed_data,
            salt=LEGAL_SIGNATURE_SALT,
        )

    with patch(
        "django.core.signing.time.time",
        return_value=4601,
    ):
        response = client.post(
            registration_url,
            data,
        )

    assert response.status_code == 400
    assert User.objects.count() == 0


# TEST-256
def test_changed_legal_documents_require_new_review(
    client,
    registration_url,
    legal_documents,
):
    response = client.get(registration_url)
    data = build_registration_data(response)

    for language in ("fr", "en"):
        previous = legal_documents["terms", language]

        LegalDocument.objects.filter(
            pk=previous.pk,
        ).update(
            status="archived",
            updated_at=timezone.now(),
        )

        LegalDocument.objects.create(
            document_type="terms",
            version="2.0.0",
            language=language,
            title="Updated terms",
            content="Updated automated test document.",
            status="published",
            published_at=timezone.now(),
        )

    response = client.post(
        registration_url,
        data,
    )

    assert response.status_code == 400
    assert response.context["legal_review_required"] is True
    assert response.context["terms"].version == "2.0.0"
    assert User.objects.count() == 0


# TEST-257
def test_compromised_password_rejected_over_http(
    client,
    registration_url,
    legal_documents,
    mock_breach_detection,
):
    response = client.get(registration_url)
    data = build_registration_data(response)

    mock_breach_detection.side_effect = ValidationError(
        "Compromised password.",
        code="password_compromised",
    )

    response = client.post(
        registration_url,
        data,
    )

    assert "password" in response.context["form"].errors
    assert User.objects.count() == 0


# TEST-258
def test_legal_document_html_is_escaped(
    client,
    registration_url,
):
    for language in ("fr", "en"):
        for document_type in ("terms", "privacy"):
            LegalDocument.objects.create(
                document_type=document_type,
                version="1.0.0",
                language=language,
                title="Security test",
                content="<script>alert('test')</script>",
                status="published",
                published_at=timezone.now(),
            )

    response = client.get(registration_url)

    assert response.status_code == 200
    assert b"<script>alert(" not in response.content
    assert b"&lt;script&gt;" in response.content


# TEST-259
def test_registration_with_valid_csrf_token(
    registration_url,
    legal_documents,
):
    protected_client = Client(
        enforce_csrf_checks=True,
    )

    response = protected_client.get(registration_url)
    data = build_registration_data(response)

    data["csrfmiddlewaretoken"] = (
        protected_client.cookies["csrftoken"].value
    )

    response = protected_client.post(
        registration_url,
        data,
    )

    assert response.status_code == 302

    assert User.objects.filter(
        username="SecureCustodes",
        is_active=False,
    ).exists()
