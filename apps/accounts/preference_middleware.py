from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.template.loader import render_to_string
from django.utils import timezone, translation
from django.utils.cache import patch_vary_headers
from django.utils.translation.trans_real import parse_accept_lang_header

from .preference_services import preferences_for


GUEST_PAGES = frozenset({
    "accounts:legal_documents",
    "accounts:restore_request", "accounts:restore_confirm",
    "core:home", "accounts:login", "accounts:register",
    "accounts:resend_activation", "accounts:password_reset",
})


DATE_FORMATS = {"dmy": "d/m/Y", "mdy": "m/d/Y", "iso": "Y-m-d"}


def browser_language(request):
    cookie = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME)
    if cookie in ("en", "fr"):
        return cookie
    for tag, quality in parse_accept_lang_header(request.META.get("HTTP_ACCEPT_LANGUAGE", "")):
        code = tag.split("-")[0]
        if quality > 0 and code in ("en", "fr"):
            return code
    existing = getattr(request, "LANGUAGE_CODE", "en").split("-")[0]
    return existing if existing in ("fr", "en") else "en"


class PreferenceMiddleware:
    """Apply language and time zone only during this request, after authentication."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        prefs = preferences_for(request.user)
        request.account_preferences = prefs
        request.guest_language_pages = GUEST_PAGES
        lang = prefs.language if prefs.language in ("fr", "en") else browser_language(request)
        request.LANGUAGE_CODE = lang
        pattern = DATE_FORMATS.get(prefs.date_format)
        request.forge_date = pattern or "DATE_FORMAT"
        request.forge_datetime = (pattern + " H:i") if pattern else "DATETIME_FORMAT"

        zone = None
        if prefs.time_zone:
            try:
                zone = ZoneInfo(prefs.time_zone)
            except (ZoneInfoNotFoundError, ValueError):
                pass

        with translation.override(lang), timezone.override(zone):
            response = self.get_response(request)
            if (
                response.status_code in {400, 429} and not response.streaming
                and request.method != "HEAD" and not response.content
                and response.get("Content-Type", "").split(";")[0] == "text/html"
            ):
                response.content = render_to_string(f"{response.status_code}.html")
                response["Content-Length"] = str(len(response.content))
        patch_vary_headers(response, ("Accept-Language", "Cookie"))
        response.setdefault("Content-Language", lang)
        return response
