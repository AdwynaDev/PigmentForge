"""Public error pages must be safe to render even without the application database."""

import pytest
from django.core.exceptions import BadRequest, PermissionDenied
from django.http import Http404
from django.template.loader import render_to_string
from django.test import Client
from django.urls import reverse
from django.utils import translation
from django.views import csrf, defaults


PRIVATE = "private-token-must-not-be-in-response"
PAGES = [
    ("400", "Invalid request", "Requête invalide"),
    ("403", "Access denied", "Accès refusé"),
    ("403_csrf", "Form verification failed", "Échec de la vérification du formulaire"),
    ("404", "Page not found", "Page introuvable"),
    ("429", "Too many requests", "Trop de demandes"),
    ("500", "Server error", "Erreur du serveur"),
]


@pytest.mark.parametrize("name,english,french", PAGES)
@pytest.mark.parametrize("language", ["en", "fr"])
def test_error_page_uses_only_localized_public_content(name, english, french, language):
    context = {
        "exception": PRIVATE,
        "request_path": PRIVATE,
        "reason": PRIVATE,
        "user": {"username": PRIVATE, "email": PRIVATE},
        "heading": PRIVATE,
        "instruction": PRIVATE,
    }
    with translation.override(language):
        html = render_to_string(f"{name}.html", context)

    heading = french if language == "fr" else english
    home = "Retour à l’accueil" if language == "fr" else "Back to home"
    assert f'<html lang="{language}">' in html
    assert f"<title>{name[:3]} — {heading} — PigmentForge</title>" in html
    assert f'<h1 id="error-heading">{name[:3]} — {heading}</h1>' in html
    assert '<p role="alert">' in html
    assert f'<a href="/">{home}</a>' in html
    assert PRIVATE not in html


@pytest.mark.parametrize(
    "handler,arguments,status,heading",
    [
        (defaults.bad_request, [BadRequest(PRIVATE)], 400, "Invalid request"),
        (defaults.permission_denied, [PermissionDenied(PRIVATE)], 403, "Access denied"),
        (csrf.csrf_failure, [PRIVATE], 403, "Form verification failed"),
        (defaults.page_not_found, [Http404(PRIVATE)], 404, "Page not found"),
        (defaults.server_error, [], 500, "Server error"),
    ],
)
def test_django_handlers_keep_status_and_hide_details(
    rf, settings, handler, arguments, status, heading,
):
    settings.DEBUG = False
    request = rf.get(f"/{PRIVATE}/", {"token": PRIVATE})
    with translation.override("en"):
        response = handler(request, *arguments)
    assert response.status_code == status
    assert heading.encode() in response.content
    assert b"PigmentForge" in response.content
    assert PRIVATE.encode() not in response.content


def test_missing_page_and_csrf_failure_use_visitor_language(settings):
    settings.DEBUG = False
    browser = Client(enforce_csrf_checks=True)
    missing = browser.get(f"/{PRIVATE}/", HTTP_ACCEPT_LANGUAGE="fr")
    assert missing.status_code == 404
    assert missing["Content-Language"] == "fr"
    assert b"Page introuvable" in missing.content
    assert PRIVATE.encode() not in missing.content
    denied = browser.post(
        reverse("accounts:login"), {"password": PRIVATE}, HTTP_ACCEPT_LANGUAGE="fr",
    )
    assert denied.status_code == 403
    assert denied["Content-Language"] == "fr"
    assert "Échec de la vérification du formulaire".encode() in denied.content
    assert PRIVATE.encode() not in denied.content


@pytest.mark.parametrize("status", [400, 429])
def test_empty_html_errors_get_localized_content_and_keep_headers(rf, status):
    from django.contrib.auth.models import AnonymousUser
    from django.http import HttpResponse

    from .preference_middleware import PreferenceMiddleware

    request = rf.get("/", HTTP_ACCEPT_LANGUAGE="fr")
    request.user = AnonymousUser()
    response = HttpResponse(status=status, headers={"Retry-After": "30"})
    result = PreferenceMiddleware(lambda req: response)(request)
    assert result.status_code == status and result["Retry-After"] == "30"
    assert result["Content-Language"] == "fr"
    expected = "Trop de demandes" if status == 429 else "Requête invalide"
    assert expected.encode() in result.content
    assert int(result["Content-Length"]) == len(result.content)


def test_empty_non_html_response_is_preserved(rf):
    from django.contrib.auth.models import AnonymousUser
    from django.http import HttpResponse

    from .preference_middleware import PreferenceMiddleware

    request = rf.get("/")
    request.user = AnonymousUser()
    response = HttpResponse(status=429, content_type="application/json")
    assert PreferenceMiddleware(lambda req: response)(request).content == b""
