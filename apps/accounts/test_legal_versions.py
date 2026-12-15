import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import LegalDocument
from .services import (
    parse_legal_version,
    publish_legal_documents,
)


pytestmark = pytest.mark.django_db


@pytest.fixture
def publisher():
    User = get_user_model()

    return User.objects.create_superuser(
        username="VersionPublisher",
        email="versions@example.com",
        password="the forge awakens beneath distant stars",
    )


@pytest.fixture
def pair_factory():
    def create_pair(version, document_type="terms", **overrides):
        documents = []

        for language in ("fr", "en"):
            data = {
                "document_type": document_type,
                "version": version,
                "language": language,
                "title": "Legal document",
                "content": "Content reserved for automated tests.",
                "status": "draft",
            }

            data.update(overrides)

            documents.append(
                LegalDocument.objects.create(**data)
            )

        return documents

    return create_pair


def publish(actor, version, document_type="terms"):
    return publish_legal_documents(
        actor=actor,
        document_type=document_type,
        version=version,
    )


# TEST-169
def test_legal_version_parsing():
    assert parse_legal_version("1.10.2") == (1, 10, 2)


# TEST-170
def test_numeric_version_comparison():
    assert (
        parse_legal_version("1.10.0")
        > parse_legal_version("1.9.0")
    )


# TEST-171
def test_patch_version_publication(
    publisher,
    pair_factory,
):
    pair_factory("1.0.0")
    publish(publisher, "1.0.0")

    pair_factory("1.0.1")
    documents = publish(publisher, "1.0.1")

    assert all(
        document.status == "published"
        for document in documents
    )


# TEST-172
def test_minor_version_publication(
    publisher,
    pair_factory,
):
    pair_factory("1.9.0")
    publish(publisher, "1.9.0")

    pair_factory("1.10.0")
    documents = publish(publisher, "1.10.0")

    assert all(
        document.status == "published"
        for document in documents
    )


# TEST-173
def test_major_version_publication(
    publisher,
    pair_factory,
):
    pair_factory("1.99.99")
    publish(publisher, "1.99.99")

    pair_factory("2.0.0")
    documents = publish(publisher, "2.0.0")

    assert all(
        document.status == "published"
        for document in documents
    )


# TEST-174
def test_older_version_publication_rejected(
    publisher,
    pair_factory,
):
    pair_factory("2.0.0")
    publish(publisher, "2.0.0")

    older_documents = pair_factory("1.0.0")

    with pytest.raises(ValidationError) as error:
        publish(publisher, "1.0.0")

    assert error.value.code == "legal_version_not_increasing"

    for document in older_documents:
        document.refresh_from_db()

        assert document.status == "draft"


# TEST-175
def test_archived_version_prevents_downgrade(
    publisher,
    pair_factory,
):
    pair_factory(
        "3.0.0",
        status="archived",
        published_at=timezone.now(),
    )

    pair_factory("2.0.0")

    with pytest.raises(ValidationError) as error:
        publish(publisher, "2.0.0")

    assert error.value.code == "legal_version_not_increasing"


# TEST-176
def test_independent_document_type_versions(
    publisher,
    pair_factory,
):
    pair_factory("5.0.0", document_type="terms")
    publish(publisher, "5.0.0", document_type="terms")

    pair_factory("1.0.0", document_type="privacy")

    documents = publish(
        publisher,
        "1.0.0",
        document_type="privacy",
    )

    assert all(
        document.status == "published"
        for document in documents
    )


# TEST-177
def test_first_publication_without_history(
    publisher,
    pair_factory,
):
    pair_factory("0.1.0")

    documents = publish(publisher, "0.1.0")

    assert len(documents) == 2

    assert all(
        document.status == "published"
        for document in documents
    )


# TEST-178
def test_rejected_version_preserves_current_documents(
    publisher,
    pair_factory,
):
    pair_factory("2.0.0")
    current_documents = publish(publisher, "2.0.0")

    pair_factory("1.5.0")

    with pytest.raises(ValidationError):
        publish(publisher, "1.5.0")

    for document in current_documents:
        document.refresh_from_db()

        assert document.status == "published"
