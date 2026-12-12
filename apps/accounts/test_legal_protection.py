import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from .models import LegalDocument


pytestmark = pytest.mark.django_db


@pytest.fixture
def document_factory():
    def create_document(**overrides):
        data = {
            "document_type": "terms",
            "version": "1.0.0",
            "language": "fr",
            "title": "Original legal title",
            "content": "Original legal content.",
            "status": "draft",
        }

        data.update(overrides)

        return LegalDocument.objects.create(**data)

    return create_document


@pytest.fixture
def published_document(document_factory):
    return document_factory(
        status="published",
        published_at=timezone.now(),
    )


@pytest.fixture
def archived_document(document_factory):
    return document_factory(
        status="archived",
        published_at=timezone.now(),
    )


def assert_update_rejected(document, **changes):
    with pytest.raises(IntegrityError) as error:
        with transaction.atomic():
            LegalDocument.objects.filter(
                pk=document.pk,
            ).update(**changes)

    assert error.value.__cause__.sqlstate == "23514"


# TEST-136
def test_legal_protection_trigger_enabled():
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT tgenabled
            FROM pg_trigger
            WHERE tgname = %s
              AND tgrelid = 'accounts_legaldocument'::regclass
              AND NOT tgisinternal
            """,
            ["pigmentforge_legal_document_protection"],
        )

        result = cursor.fetchone()

    assert result == ("O",)


# TEST-137
def test_draft_content_can_be_modified(document_factory):
    document = document_factory()

    document.content = "Updated draft content."
    document.save()

    document.refresh_from_db()

    assert document.content == "Updated draft content."


# TEST-138
def test_draft_can_be_deleted(document_factory):
    document = document_factory()
    document_id = document.pk

    document.delete()

    assert not LegalDocument.objects.filter(
        pk=document_id,
    ).exists()


# TEST-139
def test_published_title_is_immutable(published_document):
    assert_update_rejected(
        published_document,
        title="Modified title",
    )

    published_document.refresh_from_db()

    assert published_document.title == "Original legal title"


# TEST-140
def test_published_content_is_immutable(published_document):
    assert_update_rejected(
        published_document,
        content="Modified content.",
    )

    published_document.refresh_from_db()

    assert published_document.content == "Original legal content."


# TEST-141
def test_published_version_is_immutable(published_document):
    assert_update_rejected(
        published_document,
        version="2.0.0",
    )


# TEST-142
def test_published_language_is_immutable(published_document):
    assert_update_rejected(
        published_document,
        language="en",
    )


# TEST-143
def test_published_document_type_is_immutable(published_document):
    assert_update_rejected(
        published_document,
        document_type="privacy",
    )


# TEST-144
def test_published_reacceptance_requirement_is_immutable(
    published_document,
):
    assert_update_rejected(
        published_document,
        requires_reacceptance=True,
    )


# TEST-145
def test_published_document_cannot_return_to_draft(
    published_document,
):
    assert_update_rejected(
        published_document,
        status="draft",
        published_at=None,
    )


# TEST-146
def test_published_document_cannot_be_deleted(
    published_document,
):
    with pytest.raises(IntegrityError) as error:
        with transaction.atomic():
            LegalDocument.objects.filter(
                pk=published_document.pk,
            ).delete()

    assert error.value.__cause__.sqlstate == "23514"

    assert LegalDocument.objects.filter(
        pk=published_document.pk,
    ).exists()


# TEST-147
def test_published_document_can_be_archived(
    published_document,
):
    original_publication_date = published_document.published_at

    LegalDocument.objects.filter(
        pk=published_document.pk,
    ).update(
        status="archived",
        updated_at=timezone.now(),
    )

    published_document.refresh_from_db()

    assert published_document.status == "archived"
    assert (
        published_document.published_at
        == original_publication_date
    )


# TEST-148
def test_archived_document_cannot_be_republished(
    archived_document,
):
    assert_update_rejected(
        archived_document,
        status="published",
    )


# TEST-149
def test_archived_document_content_is_immutable(
    archived_document,
):
    assert_update_rejected(
        archived_document,
        content="Modified archived content.",
    )


# TEST-150
def test_archived_document_cannot_be_deleted(
    archived_document,
):
    with pytest.raises(IntegrityError) as error:
        with transaction.atomic():
            LegalDocument.objects.filter(
                pk=archived_document.pk,
            ).delete()

    assert error.value.__cause__.sqlstate == "23514"

    assert LegalDocument.objects.filter(
        pk=archived_document.pk,
    ).exists()
