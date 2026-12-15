import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from .models import LegalAcceptance, LegalDocument


pytestmark = pytest.mark.django_db


@pytest.fixture
def legal_user():
    User = get_user_model()

    return User.objects.create_user(
        username="LegalCustodes",
        email="legal@example.com",
        password="the forge awakens beneath distant stars",
    )


@pytest.fixture
def document_factory():
    def create_document(**overrides):
        data = {
            "document_type": LegalDocument.DocumentType.TERMS,
            "version": "1.0.0",
            "language": LegalDocument.Language.FRENCH,
            "title": "Test legal document",
            "content": "Content reserved for automated tests.",
            "status": LegalDocument.Status.DRAFT,
        }

        data.update(overrides)

        return LegalDocument.objects.create(**data)

    return create_document


@pytest.fixture
def published_document(document_factory):
    return document_factory(
        status=LegalDocument.Status.PUBLISHED,
        published_at=timezone.now(),
    )


# TEST-111
def test_legal_document_creation(document_factory):
    document = document_factory()

    assert document.pk is not None
    assert document.version == "1.0.0"
    assert document.language == "fr"


# TEST-112
def test_default_document_status(document_factory):
    document = document_factory()

    assert document.status == LegalDocument.Status.DRAFT
    assert document.published_at is None


# TEST-113
def test_document_creation_timestamps(document_factory):
    document = document_factory()

    assert document.created_at is not None
    assert document.updated_at is not None


# TEST-114
def test_default_reacceptance_requirement(document_factory):
    document = document_factory()

    assert document.requires_reacceptance is False


# TEST-115
def test_document_string_representation(document_factory):
    document = document_factory()

    assert str(document).endswith("v1.0.0 (FR)")


# TEST-116
def test_duplicate_document_version_rejected(document_factory):
    document_factory()

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            document_factory()


# TEST-117
def test_same_version_in_different_languages(document_factory):
    french_document = document_factory(language="fr")
    english_document = document_factory(language="en")

    assert french_document.pk != english_document.pk


# TEST-118
def test_same_version_for_different_document_types(document_factory):
    terms = document_factory(document_type="terms")
    privacy = document_factory(document_type="privacy")

    assert terms.pk != privacy.pk


# TEST-119
def test_multiple_draft_versions_allowed(document_factory):
    document_factory(version="1.0.0")
    document_factory(version="1.1.0")

    assert LegalDocument.objects.filter(
        status="draft",
    ).count() == 2


# TEST-120
def test_multiple_published_versions_rejected(
    published_document,
    document_factory,
):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            document_factory(
                version="2.0.0",
                status="published",
                published_at=timezone.now(),
            )


# TEST-121
def test_published_documents_in_different_languages(
    published_document,
    document_factory,
):
    english_document = document_factory(
        language="en",
        status="published",
        published_at=timezone.now(),
    )

    assert english_document.pk != published_document.pk


# TEST-122
def test_archived_and_published_versions_can_coexist(
    published_document,
    document_factory,
):
    archived_document = document_factory(
        version="0.9.0",
        status="archived",
        published_at=timezone.now(),
    )

    assert archived_document.status == "archived"
    assert published_document.status == "published"


# TEST-123
def test_invalid_document_type_rejected(document_factory):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            document_factory(document_type="invalid")


# TEST-124
def test_invalid_document_language_rejected(document_factory):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            document_factory(language="de")


# TEST-125
def test_invalid_document_status_rejected(document_factory):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            document_factory(status="invalid")


# TEST-126
def test_published_document_requires_publication_date(
    document_factory,
):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            document_factory(
                status="published",
                published_at=None,
            )


# TEST-127
def test_draft_document_cannot_have_publication_date(
    document_factory,
):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            document_factory(
                status="draft",
                published_at=timezone.now(),
            )


# TEST-128
def test_archived_document_requires_publication_date(
    document_factory,
):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            document_factory(
                status="archived",
                published_at=None,
            )


# TEST-129
def test_empty_document_title_rejected(document_factory):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            document_factory(title="")


# TEST-130
def test_empty_document_content_rejected(document_factory):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            document_factory(content="")


# TEST-131
def test_invalid_version_rejected_by_model_validation():
    document = LegalDocument(
        document_type="terms",
        version="1.0",
        language="fr",
        title="Test document",
        content="Test content.",
    )

    with pytest.raises(ValidationError) as error:
        document.full_clean()

    assert "version" in error.value.message_dict


# TEST-132
def test_invalid_version_rejected_by_database(document_factory):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            document_factory(version="1.0")


# TEST-133
def test_legal_acceptance_creation(
    legal_user,
    published_document,
):
    acceptance = LegalAcceptance.objects.create(
        user=legal_user,
        document=published_document,
    )

    assert acceptance.pk is not None
    assert acceptance.user_id == legal_user.pk
    assert acceptance.document_id == published_document.pk
    assert acceptance.accepted_at is not None

    assert legal_user.legal_acceptances.count() == 1
    assert published_document.acceptances.count() == 1


# TEST-134
def test_duplicate_legal_acceptance_rejected(
    legal_user,
    published_document,
):
    LegalAcceptance.objects.create(
        user=legal_user,
        document=published_document,
    )

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            LegalAcceptance.objects.create(
                user=legal_user,
                document=published_document,
            )


# TEST-135
def test_accepted_document_and_user_protected_from_deletion(
    legal_user,
    published_document,
):
    LegalAcceptance.objects.create(
        user=legal_user,
        document=published_document,
    )

    with pytest.raises(ProtectedError):
        published_document.delete()

    with pytest.raises(ProtectedError):
        legal_user.delete()
