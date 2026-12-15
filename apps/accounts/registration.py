from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import LegalAcceptance, LegalDocument
from .services import lock_legal_documents
from .username_security import validate_username_security


User = get_user_model()


def get_current_legal_documents(language):
    if language not in LegalDocument.Language.values:
        raise ValidationError(
            _("Unsupported language."),
            code="unsupported_language",
        )

    documents = {
        document.document_type: document
        for document in LegalDocument.objects.filter(
            language=language,
            status=LegalDocument.Status.PUBLISHED,
        )
    }

    expected_types = set(
        LegalDocument.DocumentType.values
    )

    if set(documents) != expected_types:
        raise ValidationError(
            _("Registration is temporarily unavailable."),
            code="legal_documents_unavailable",
        )

    return documents


def register_user(
    *,
    username,
    email,
    password,
    language,
    age_confirmed,
    terms_accepted,
    privacy_acknowledged,
    terms_document_id,
    privacy_document_id,
):
    if age_confirmed is not True:
        raise ValidationError(
            _("You must be at least 18 years old."),
            code="age_confirmation_required",
        )

    if terms_accepted is not True:
        raise ValidationError(
            _("You must accept the Terms of Service."),
            code="terms_acceptance_required",
        )

    if privacy_acknowledged is not True:
        raise ValidationError(
            _("You must acknowledge the Privacy Policy."),
            code="privacy_acknowledgement_required",
        )

    # Validate the same normalized name the user manager would persist.
    validate_username_security(User.normalize_username(username))

    email = User.objects.normalize_email(email)

    candidate = User(
        username=username,
        email=email,
    )

    validate_password(
        password,
        user=candidate,
    )

    try:
        with transaction.atomic():
            lock_legal_documents(
                LegalDocument.DocumentType.TERMS
            )

            lock_legal_documents(
                LegalDocument.DocumentType.PRIVACY
            )

            documents = get_current_legal_documents(
                language
            )

            terms = documents[
                LegalDocument.DocumentType.TERMS
            ]

            privacy = documents[
                LegalDocument.DocumentType.PRIVACY
            ]

            if (
                terms.pk != terms_document_id
                or privacy.pk != privacy_document_id
            ):
                raise ValidationError(
                    _(
                        "The legal documents have changed. "
                        "Please review the current versions."
                    ),
                    code="legal_documents_changed",
                )

            if (
                User.objects.filter(
                    username__iexact=username,
                ).exists()
                or User.objects.filter(
                    email__iexact=email,
                ).exists()
            ):
                raise ValidationError(
                    _("The account could not be created."),
                    code="registration_conflict",
                )

            user = User.objects.create_user(
                username=username,
                email=email,
                password=password,
                is_active=False,
                age_confirmed_at=timezone.now(),
            )

            LegalAcceptance.objects.bulk_create(
                [
                    LegalAcceptance(
                        user=user,
                        document=terms,
                    ),
                    LegalAcceptance(
                        user=user,
                        document=privacy,
                    ),
                ]
            )

            return user

    except IntegrityError:
        raise ValidationError(
            _("The account could not be created."),
            code="registration_conflict",
        ) from None
