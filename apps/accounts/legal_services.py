"""Use the same publication locks as registration. A version spans both translations."""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction

from .models import LegalAcceptance, LegalDocument, MarketingChoice
from .reauthentication import has_valid_registered_session
from .services import lock_legal_documents, parse_legal_version


class ChoiceConflict(Exception):
    """The displayed document or email choice is no longer current."""


def published_documents(language):
    return LegalDocument.objects.filter(
        language=language, status=LegalDocument.Status.PUBLISHED,
    ).order_by("-document_type")


def accepted_documents(user):
    return LegalAcceptance.objects.filter(
        user=user,
        document__status__in=[LegalDocument.Status.PUBLISHED, LegalDocument.Status.ARCHIVED],
    ).select_related("document").order_by("-accepted_at", "-pk")


def pending_reviews(user, language):
    # A subsequent editorial release must not hide a missed mandatory release.
    # Compare numeric versions (1.10.0 > 1.9.0), never translation IDs or strings.
    required = {}
    updates = LegalDocument.objects.filter(
        language=language, requires_reacceptance=True,
        status__in=[LegalDocument.Status.PUBLISHED, LegalDocument.Status.ARCHIVED],
    ).order_by().values_list("document_type", "version")
    for kind, version in updates:
        required[kind] = max(required.get(kind, ()), parse_legal_version(version))
    if not required:
        return []
    accepted = accepted_documents(user).order_by().values_list(
        "document__document_type", "document__version",
    )
    for kind, version in accepted:
        if kind in required and parse_legal_version(version) >= required[kind]:
            del required[kind]
    if not required:
        return []
    return [
        document for document in published_documents(language).filter(document_type__in=required)
        if parse_legal_version(document.version) >= required[document.document_type]
    ]


def _locked_owner(request):
    user = get_user_model().objects.select_for_update().filter(
        pk=request.user.pk, is_active=True,
    ).first()
    if user is None or not has_valid_registered_session(request):
        raise PermissionDenied
    return user


@transaction.atomic
def confirm_document(request, document_id):
    # Take the publication locks in exactly the same order as register_user().
    lock_legal_documents(LegalDocument.DocumentType.TERMS)
    lock_legal_documents(LegalDocument.DocumentType.PRIVACY)
    owner = _locked_owner(request)
    for document in pending_reviews(owner, request.LANGUAGE_CODE):
        if document.pk == document_id:
            LegalAcceptance.objects.create(user=owner, document=document)
            return
    raise ChoiceConflict


@transaction.atomic
def record_marketing_choice(request, *, opted_in, revision):
    owner = _locked_owner(request)
    current = MarketingChoice.objects.filter(user=owner).first()
    if revision != (current.revision if current else 0):
        raise ChoiceConflict
    if not isinstance(opted_in, bool) or opted_in == bool(current and current.opted_in):
        raise ChoiceConflict
    MarketingChoice.objects.create(
        user=owner, revision=revision + 1, opted_in=opted_in, language=request.LANGUAGE_CODE,
    )
