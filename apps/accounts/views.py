from django.core import signing
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .forms import RegistrationForm
from .registration import get_current_legal_documents
from .registration_workflow import register_and_send_activation


LEGAL_SIGNATURE_SALT = "accounts.registration.legal"


@sensitive_post_parameters("password", "password_confirmation")
@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def register(request):
    language = getattr(
        request,
        "LANGUAGE_CODE",
        "en",
    ).split("-")[0]

    if language not in ("fr", "en"):
        language = "en"

    try:
        documents = get_current_legal_documents(language)

    except ValidationError:
        return render(
            request,
            "accounts/register.html",
            {"registration_unavailable": True},
            status=503,
        )

    terms = documents["terms"]
    privacy = documents["privacy"]

    legal_data = {
        "language": language,
        "terms_document_id": terms.pk,
        "privacy_document_id": privacy.pk,
    }

    initial = {
        "terms_document_id": terms.pk,
        "privacy_document_id": privacy.pk,
    }

    if request.method == "POST":
        form = RegistrationForm(request.POST)

        try:
            submitted_legal_data = signing.loads(
                request.POST.get("legal_signature", ""),
                salt=LEGAL_SIGNATURE_SALT,
                max_age=3600,
            )

        except signing.BadSignature:
            submitted_legal_data = None

        if submitted_legal_data != legal_data:
            form = RegistrationForm(initial=initial)

            return render(
                request,
                "accounts/register.html",
                {
                    "form": form,
                    "terms": terms,
                    "privacy": privacy,
                    "legal_signature": signing.dumps(
                        legal_data,
                        salt=LEGAL_SIGNATURE_SALT,
                    ),
                    "legal_review_required": True,
                },
                status=400,
            )

        if form.is_valid():
            data = form.cleaned_data

            try:
                register_and_send_activation(
                    username=data["username"],
                    email=data["email"],
                    password=data["password"],
                    language=language,
                    age_confirmed=data["age_confirmed"],
                    terms_accepted=data["terms_accepted"],
                    privacy_acknowledged=(
                        data["privacy_acknowledged"]
                    ),
                    terms_document_id=(
                        data["terms_document_id"]
                    ),
                    privacy_document_id=(
                        data["privacy_document_id"]
                    ),
                )

            except ValidationError:
                form.add_error(
                    None,
                    _(
                        "The account could not be created. "
                        "Please review your information."
                    ),
                )

            else:
                return redirect(
                    "accounts:registration_complete"
                )

    else:
        form = RegistrationForm(initial=initial)

    return render(
        request,
        "accounts/register.html",
        {
            "form": form,
            "terms": terms,
            "privacy": privacy,
            "legal_signature": signing.dumps(
                legal_data,
                salt=LEGAL_SIGNATURE_SALT,
            ),
        },
    )


@never_cache
@require_http_methods(["GET"])
def registration_complete(request):
    return render(
        request,
        "accounts/registration_complete.html",
    )
