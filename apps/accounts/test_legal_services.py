from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.utils import timezone

from .models import LegalDocument
from .services import publish_legal_documents


pytestmark = pytest.mark.django_db


@pytest.fixture
def publisher():
    User = get_user_model()

    return User.objects.create_superuser(
        username="LegalPublisher",
        email="publisher@example.com",
        password="the forge awakens beneath distant stars",
    )


@pytest.fixture
def regular_user():
    User = get_user_model()

    return User.objects.create_user(
        username="RegularCustodes",
        email="regular@example.com",
        password="the forge awakens beneath distant stars",
        is_active=True,
    )


@pytest.fixture
def document_factory():
    def create_document(**overrides):
        data = {
            "document_type": "terms",
            "version": "1.0.0",
            "language": "fr",
            "title": "Legal document",
            "content": "Content reserved for automated tests.",
            "status": "draft",
        }

        data.update(overrides)

        return LegalDocument.objects.create(**data)

    return create_document


@pytest.fixture
def pair_factory(document_factory):
    def create_pair(version="1.0.0", **overrides):
        return [
            document_factory(
                version=version,
                language=language,
                **overrides,
            )
            for language in ("fr", "en")
        ]

    return create_pair


def publish(actor, version="1.0.0", document_type="terms"):
    return publish_legal_documents(
        actor=actor,
        document_type=document_type,
        version=version,
    )


# TEST-151
def test_anonymous_publication_rejected(pair_factory):
    pair_factory()

    with pytest.raises(PermissionDenied):
        publish(AnonymousUser())


# TEST-152
def test_unauthorized_publication_rejected(
    regular_user,
    pair_factory,
):
    pair_factory()

    with pytest.raises(PermissionDenied):
        publish(regular_user)


# TEST-153
def test_inactive_publisher_rejected(
    publisher,
    pair_factory,
):
    pair_factory()

    publisher.is_active = False
    publisher.save(update_fields=["is_active"])

    with pytest.raises(PermissionDenied):
        publish(publisher)


# TEST-154
def test_custom_publication_permission(
    regular_user,
    pair_factory,
):
    pair_factory()

    permission = Permission.objects.get(
        content_type__app_label="accounts",
        content_type__model="legaldocument",
        codename="publish_legaldocument",
    )

    regular_user.user_permissions.add(permission)

    documents = publish(regular_user)

    assert len(documents) == 2


# TEST-155
def test_invalid_document_type_rejected(publisher):
    with pytest.raises(ValidationError) as error:
        publish(
            publisher,
            document_type="invalid",
        )

    assert error.value.code == "invalid_document_type"


# TEST-156
def test_missing_translation_rejected(
    publisher,
    document_factory,
):
    document = document_factory(language="fr")

    with pytest.raises(ValidationError) as error:
        publish(publisher)

    assert error.value.code == "missing_document_translation"

    document.refresh_from_db()

    assert document.status == "draft"


# TEST-157
def test_nonexistent_version_rejected(publisher):
    with pytest.raises(ValidationError) as error:
        publish(publisher, version="9.0.0")

    assert error.value.code == "missing_document_translation"


# TEST-158
def test_bilingual_publication(
    publisher,
    pair_factory,
):
    pair_factory()

    documents = publish(publisher)

    assert len(documents) == 2

    assert {
        document.language
        for document in documents
    } == {"fr", "en"}

    assert all(
        document.status == "published"
        for document in documents
    )

    assert LegalDocument.objects.filter(
        status="published",
    ).count() == 2


# TEST-159
def test_publication_timestamps_are_identical(
    publisher,
    pair_factory,
):
    pair_factory()

    documents = publish(publisher)

    assert documents[0].published_at is not None

    assert (
        documents[0].published_at
        == documents[1].published_at
    )


# TEST-160
def test_previous_version_automatically_archived(
    publisher,
    pair_factory,
):
    previous_documents = pair_factory()

    publish(publisher)

    pair_factory(version="2.0.0")

    publish(publisher, version="2.0.0")

    for document in previous_documents:
        document.refresh_from_db()

        assert document.status == "archived"

    assert LegalDocument.objects.filter(
        version="2.0.0",
        status="published",
    ).count() == 2


# TEST-161
def test_archival_preserves_original_publication_date(
    publisher,
    pair_factory,
):
    pair_factory()

    previous_documents = publish(publisher)

    original_date = previous_documents[0].published_at

    pair_factory(version="2.0.0")

    publish(publisher, version="2.0.0")

    for document in previous_documents:
        document.refresh_from_db()

        assert document.published_at == original_date


# TEST-162
def test_published_version_cannot_be_republished(
    publisher,
    pair_factory,
):
    pair_factory()

    publish(publisher)

    with pytest.raises(ValidationError) as error:
        publish(publisher)

    assert error.value.code == "document_not_draft"


# TEST-163
def test_archived_version_cannot_be_republished(
    publisher,
    pair_factory,
):
    pair_factory(
        status="archived",
        published_at=timezone.now(),
    )

    with pytest.raises(ValidationError) as error:
        publish(publisher)

    assert error.value.code == "document_not_draft"


# TEST-164
def test_whitespace_title_rejected(
    publisher,
    pair_factory,
):
    pair_factory(title="   ")

    with pytest.raises(ValidationError) as error:
        publish(publisher)

    assert error.value.code == "empty_document_title"


# TEST-165
def test_whitespace_content_rejected(
    publisher,
    pair_factory,
):
    pair_factory(content="   ")

    with pytest.raises(ValidationError) as error:
        publish(publisher)

    assert error.value.code == "empty_document_content"


# TEST-166
def test_inconsistent_reacceptance_requirement_rejected(
    publisher,
    document_factory,
):
    document_factory(
        language="fr",
        requires_reacceptance=True,
    )

    document_factory(
        language="en",
        requires_reacceptance=False,
    )

    with pytest.raises(ValidationError) as error:
        publish(publisher)

    assert (
        error.value.code
        == "inconsistent_reacceptance_requirement"
    )


# TEST-167
def test_publication_preserves_other_document_type(
    publisher,
    pair_factory,
):
    pair_factory(document_type="privacy")

    publish(
        publisher,
        document_type="privacy",
    )

    pair_factory(document_type="terms")

    publish(publisher)

    assert LegalDocument.objects.filter(
        document_type="privacy",
        status="published",
    ).count() == 2

    assert LegalDocument.objects.filter(
        document_type="terms",
        status="published",
    ).count() == 2


# TEST-168
def test_publication_transaction_rollback(
    publisher,
    pair_factory,
):
    pair_factory()

    publish(publisher)

    pair_factory(version="2.0.0")

    original_save = LegalDocument.save

    def failing_save(instance, *args, **kwargs):
        if instance.language == "fr":
            raise IntegrityError(
                "Simulated publication failure."
            )

        return original_save(
            instance,
            *args,
            **kwargs,
        )

    with patch.object(
        LegalDocument,
        "save",
        new=failing_save,
    ):
        with pytest.raises(ValidationError) as error:
            publish(
                publisher,
                version="2.0.0",
            )

    assert error.value.code == "legal_publication_conflict"

    assert LegalDocument.objects.filter(
        version="1.0.0",
        status="published",
    ).count() == 2

    assert LegalDocument.objects.filter(
        version="2.0.0",
        status="draft",
    ).count() == 2
