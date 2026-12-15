from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import LegalDocument


def check_legal_publication_permission(actor):
    if (
        not actor.is_authenticated
        or not actor.is_active
        or not actor.has_perm("accounts.publish_legaldocument")
    ):
        raise PermissionDenied(
            _("You do not have permission to publish legal documents.")
        )


def lock_legal_documents(document_type):
    lock_keys = {
        LegalDocument.DocumentType.TERMS: 1001,
        LegalDocument.DocumentType.PRIVACY: 1002,
    }

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(%s, %s)",
            [73001, lock_keys[document_type]],
        )


def validate_legal_document(document):
    if document.status != LegalDocument.Status.DRAFT:
        raise ValidationError(
            _("Only draft documents can be published."),
            code="document_not_draft",
        )

    if not document.title.strip():
        raise ValidationError(
            _("The document title must not be empty."),
            code="empty_document_title",
        )

    if not document.content.strip():
        raise ValidationError(
            _("The document content must not be empty."),
            code="empty_document_content",
        )

    document.full_clean()


def parse_legal_version(version):
    return tuple(
        int(part)
        for part in version.split(".")
    )


def validate_legal_version_order(document_type, version):
    historical_versions = (
        LegalDocument.objects.filter(
            document_type=document_type,
            status__in=[
                LegalDocument.Status.PUBLISHED,
                LegalDocument.Status.ARCHIVED,
            ],
        )
        .order_by()
        .values_list("version", flat=True)
        .distinct()
    )

    highest_version = max(
        (
            parse_legal_version(historical_version)
            for historical_version in historical_versions
        ),
        default=None,
    )

    requested_version = parse_legal_version(version)

    if (
        highest_version is not None
        and requested_version <= highest_version
    ):
        raise ValidationError(
            _(
                "The new legal document version must be higher "
                "than all previously published versions."
            ),
            code="legal_version_not_increasing",
        )


def publish_legal_documents(*, actor, document_type, version):
    check_legal_publication_permission(actor)

    if document_type not in LegalDocument.DocumentType.values:
        raise ValidationError(
            _("Invalid legal document type."),
            code="invalid_document_type",
        )

    try:
        with transaction.atomic():
            lock_legal_documents(document_type)

            documents = list(
                LegalDocument.objects.select_for_update()
                .filter(
                    document_type=document_type,
                    version=version,
                )
                .order_by("language")
            )

            expected_languages = set(
                LegalDocument.Language.values
            )

            actual_languages = {
                document.language
                for document in documents
            }

            if (
                len(documents) != len(expected_languages)
                or actual_languages != expected_languages
            ):
                raise ValidationError(
                    _(
                        "Both French and English versions "
                        "are required for publication."
                    ),
                    code="missing_document_translation",
                )

            for document in documents:
                validate_legal_document(document)

            if len({
                document.requires_reacceptance
                for document in documents
            }) != 1:
                raise ValidationError(
                    _(
                        "All translations must have the same "
                        "reacceptance requirement."
                    ),
                    code="inconsistent_reacceptance_requirement",
                )

            validate_legal_version_order(
                document_type,
                version,
            )

            publication_date = timezone.now()

            LegalDocument.objects.filter(
                document_type=document_type,
                status=LegalDocument.Status.PUBLISHED,
            ).update(
                status=LegalDocument.Status.ARCHIVED,
                updated_at=publication_date,
            )

            for document in documents:
                document.status = LegalDocument.Status.PUBLISHED
                document.published_at = publication_date

                document.full_clean()

                document.save(
                    update_fields=[
                        "status",
                        "published_at",
                        "updated_at",
                    ]
                )

            return documents

    except IntegrityError:
        raise ValidationError(
            _(
                "The legal documents could not be published "
                "because of a database conflict."
            ),
            code="legal_publication_conflict",
        ) from None
