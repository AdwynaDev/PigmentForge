from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST, require_safe, require_http_methods

from .preference_forms import ResetPreferencesForm, SECTIONS
from .preference_middleware import GUEST_PAGES, browser_language
from .preference_search import preference_search_context
from .preference_services import PreferenceConflict, save_preferences


def _private(response):
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Referrer-Policy"] = "same-origin"
    return response


@never_cache
@csrf_protect
@require_POST
def guest_language(request):
    if request.user.is_authenticated:
        return redirect("accounts:preference_section", section="region")
    language = request.POST.get("language")
    if language not in {"en", "fr", "auto"}:
        return HttpResponseBadRequest()
    page = request.POST.get("page", "")
    response = redirect(page if page in GUEST_PAGES else "core:home")
    cookie = settings.LANGUAGE_COOKIE_NAME
    if language == "auto":
        response.delete_cookie(
            cookie, path=settings.LANGUAGE_COOKIE_PATH, domain=settings.LANGUAGE_COOKIE_DOMAIN,
        )
    else:
        response.set_cookie(
            cookie, language, max_age=31536000,
            path=settings.LANGUAGE_COOKIE_PATH,
            domain=settings.LANGUAGE_COOKIE_DOMAIN,
            secure=settings.LANGUAGE_COOKIE_SECURE or request.is_secure(),
            httponly=True, samesite=settings.LANGUAGE_COOKIE_SAMESITE or "Lax",
        )
    return response


@never_cache
@require_safe
@login_required(login_url="accounts:login", redirect_field_name=None)
def preferences(request):
    context = preference_search_context(request.GET.get("q", ""))
    return _private(render(request, "accounts/preferences.html", context))


def _settings_form(request, section, title, form_type):
    prefs = request.account_preferences
    reset = section == "reset"
    options = {} if reset else {"instance": prefs}
    form = form_type(
        request.POST if request.method == "POST" else None,
        initial={"revision": prefs.revision},
        **options,
    )
    if request.method == "POST" and form.is_valid():
        try:
            saved = save_preferences(request, form, reset=reset)
        except PreferenceConflict:
            return _private(render(
                request, "accounts/preference_conflict.html", status=409,
            ))
        language = saved.language if saved.language != "auto" else browser_language(request)
        with translation.override(language):
            messages.success(
                request,
                _("Default preferences restored.") if reset else _("Preferences saved."),
            )
        if reset:
            return _private(redirect("accounts:preferences"))
        return _private(redirect("accounts:preference_section", section=section))

    return _private(render(request, "accounts/preference_section.html", {
        "section": section,
        "title": title,
        "form": form,
        "now": timezone.now(),
        "zone": timezone.get_current_timezone_name(),
    }))


@never_cache
@csrf_protect
@require_http_methods(["GET", "HEAD", "POST"])
@login_required(login_url="accounts:login", redirect_field_name=None)
def preference_section(request, section):
    if section not in SECTIONS:
        raise Http404
    title, form_type = SECTIONS[section]
    return _settings_form(request, section, title, form_type)


@never_cache
@csrf_protect
@require_http_methods(["GET", "HEAD", "POST"])
@login_required(login_url="accounts:login", redirect_field_name=None)
def preferences_reset(request):
    return _settings_form(request, "reset", _("Reset preferences"), ResetPreferencesForm)
