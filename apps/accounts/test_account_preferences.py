from datetime import datetime, timezone as dt_timezone
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone, translation

from .preference_models import AccountPreferences
from .profile_models import UserProfile
from .two_factor_models import TwoFactorSettings


pytestmark = pytest.mark.django_db

PASSWORD = "the forge awakens beneath distant stars"
REGION = {
    "language": "fr", "time_zone": "Europe/Paris",
    "currency": "CHF", "date_format": "iso",
}
DISPLAY = {
    "start_page": "profile_edit", "page_size": 10, "theme": "system",
    "accent": "jade", "text_size": "large", "density": "compact",
    "reduce_motion": "on",
}


def painter(name):
    return get_user_model().objects.create_user(
        username=name, email=f"{name.lower()}@example.com", password=PASSWORD,
        is_active=True, email_verified_at=timezone.now(), age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def owner():
    return painter("CopperStudio")


@pytest.fixture
def editor(client, owner):
    client.force_login(owner)
    return client


def section(name):
    return reverse("accounts:preference_section", kwargs={"section": name})


def test_preferences_require_sign_in(client):
    for url in (reverse("accounts:preferences"), section("region"), reverse("accounts:preferences_reset")):
        response = client.get(url)
        assert response.status_code == 302
        assert response.url == reverse("accounts:login")
    assert client.post(section("region"), {**REGION, "revision": 0}).status_code == 302
    assert not AccountPreferences.objects.exists()


def test_reading_settings_and_defaults_is_private_and_does_not_create_rows(editor):
    urls = [reverse("accounts:preferences"), reverse("accounts:preferences_reset")]
    urls += [section(name) for name in ("region", "display", "notifications")]
    for url in urls:
        response = editor.get(url)
        assert response.status_code == 200
        assert "no-store" in response["Cache-Control"]
    assert editor.get(section("missing")).status_code == 404
    assert not AccountPreferences.objects.exists()


def test_language_change_and_private_writes_require_csrf(owner):
    browser = Client(enforce_csrf_checks=True)
    assert browser.post(reverse("accounts:guest_language"), {"language": "fr"}).status_code == 403
    browser.force_login(owner)
    assert browser.post(section("region"), {**REGION, "revision": 0}).status_code == 403
    response = browser.post(reverse("accounts:preferences_reset"), {"revision": 0, "confirm": "on"})
    assert response.status_code == 403
    assert not AccountPreferences.objects.exists()


def test_visitor_language_cookie_overrides_browser_and_redirect_stays_local(client):
    url = reverse("accounts:guest_language")
    login = reverse("accounts:login")
    assert client.get(login, HTTP_ACCEPT_LANGUAGE="de,fr-CA;q=0.8,en;q=0.5")["Content-Language"] == "fr"
    response = client.post(url, {"language": "en", "page": "https://outside.example.com/"})
    assert response.status_code == 302
    assert response.url == reverse("core:home")
    assert response.cookies[settings.LANGUAGE_COOKIE_NAME].value == "en"
    assert client.get(login, HTTP_ACCEPT_LANGUAGE="fr")["Content-Language"] == "en"
    assert not AccountPreferences.objects.exists()


def test_invalid_visitor_language_does_not_set_cookie(client):
    url = reverse("accounts:guest_language")
    assert client.get(url).status_code == 405
    response = client.post(url, {"language": "xx", "page": "accounts:login"})
    assert response.status_code == 400
    assert settings.LANGUAGE_COOKIE_NAME not in response.cookies


def test_region_persists_across_browsers_and_only_affects_current_request(editor, owner):
    timestamp = datetime(2025, 6, 12, 23, 45, tzinfo=dt_timezone.utc)
    get_user_model().objects.filter(pk=owner.pk).update(email_verified_at=timestamp)
    assert editor.post(section("region"), {**REGION, "revision": 0}).status_code == 302
    other_browser = Client()
    other_browser.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"
    other_browser.force_login(owner)
    before = (translation.get_language(), timezone.get_current_timezone())
    response = other_browser.get(reverse("accounts:account_overview"), HTTP_ACCEPT_LANGUAGE="en")
    assert response["Content-Language"] == "fr"
    assert b"2025-06-13 01:45" in response.content
    assert (translation.get_language(), timezone.get_current_timezone()) == before
    assert Client().get(reverse("accounts:login"), HTTP_ACCEPT_LANGUAGE="en")["Content-Language"] == "en"


def test_changes_are_scoped_to_user_and_section(editor, owner):
    other = painter("SilverStudio")
    foreign = AccountPreferences.objects.create(user=other, currency="USD")
    data = {**REGION, "revision": 0, "user_id": other.pk, "user": other.pk, "theme": "light"}
    assert editor.post(section("region"), data).status_code == 302
    current = AccountPreferences.objects.get(user=owner)
    assert (current.theme, current.currency, current.revision) == ("dark", "CHF", 1)
    assert editor.post(section("display"), {**DISPLAY, "revision": 1, "currency": "USD"}).status_code == 302
    current.refresh_from_db()
    foreign.refresh_from_db()
    assert (current.theme, current.accent, current.page_size) == ("system", "jade", 10)
    assert current.reduce_motion and current.density == "compact" and current.text_size == "large"
    assert (current.currency, current.revision) == ("CHF", 2)
    assert (foreign.currency, foreign.revision) == ("USD", 0)
    assert editor.get(section("region")).context["form"]["revision"].value() in (2, "2")


@pytest.mark.parametrize(("name", "field", "bad"), [
    ("region", "language", "xx"),
    ("region", "time_zone", "Unknown/Place"),
    ("region", "currency", "ZZZ"),
    ("region", "date_format", "arbitrary"),
    ("display", "page_size", -50),
    ("display", "start_page", "https://example.com"),
])
def test_invalid_section_leaves_stored_settings_untouched(editor, owner, name, field, bad):
    prefs = AccountPreferences.objects.create(user=owner)
    data = REGION if name == "region" else DISPLAY
    response = editor.post(section(name), {**data, "revision": 0, field: bad})
    assert response.status_code == 200
    assert field in response.context["form"].errors
    prefs.refresh_from_db()
    assert (prefs.language, prefs.revision, prefs.page_size) == ("auto", 0, 25)


def test_reset_is_confirmed_and_stale_tabs_cannot_undo_it(editor, owner):
    profile = UserProfile.objects.create(user=owner, bio="Studio profile")
    reset = reverse("accounts:preferences_reset")
    assert editor.post(section("region"), {**REGION, "revision": 0}).status_code == 302
    assert editor.post(reset, {"revision": 1}).status_code == 200
    assert editor.post(reset, {"revision": 0, "confirm": "on"}).status_code == 409
    assert AccountPreferences.objects.get(user=owner).currency == "CHF"
    assert editor.post(reset, {"revision": 1, "confirm": "on"}).status_code == 302
    assert editor.post(section("display"), {**DISPLAY, "revision": 1}).status_code == 409
    prefs = AccountPreferences.objects.get(user=owner)
    assert (prefs.revision, prefs.language, prefs.currency, prefs.time_zone) == (2, "auto", "EUR", "")
    assert prefs.start_page == "dashboard"
    profile.refresh_from_db()
    assert profile.bio == "Studio profile"


def test_notification_filter_and_pagination_can_be_overridden_for_one_visit(editor, owner):
    assert editor.post(section("display"), {**DISPLAY, "revision": 0}).status_code == 302
    data = {"notification_filter": "unread", "digest": "weekly", "stock_email": "on", "revision": 1}
    assert editor.post(section("notifications"), data).status_code == 302
    center = reverse("accounts:notifications")
    context = editor.get(center).context
    assert context["selected_status"] == "unread"
    assert context["page_obj"].paginator.per_page == 10
    assert editor.get(center, {"status": "all"}).context["selected_status"] == "all"
    assert editor.get(center).context["selected_status"] == "unread"
    history = editor.get(reverse("accounts:security_history"))
    assert history.context["page_obj"].paginator.per_page == 10
    prefs = AccountPreferences.objects.get(user=owner)
    assert prefs.stock_email and not prefs.collaboration_email
    assert prefs.digest == "weekly"


@pytest.mark.parametrize("with_two_factor", [False, True])
def test_preferred_landing_page_only_after_completed_sign_in(client, owner, with_two_factor):
    AccountPreferences.objects.create(user=owner, start_page="profile_edit")
    if with_two_factor:
        TwoFactorSettings.objects.create(user=owner, enabled=True, enabled_at=timezone.now())
    with patch("apps.accounts.two_factor_challenges.generate_two_factor_code", return_value="641235"):
        response = client.post(
            reverse("accounts:login"),
            {"username": owner.username, "password": PASSWORD, "next": "https://example.com/"},
        )
    if with_two_factor:
        assert response.url == reverse("accounts:two_factor_login")
        assert "_auth_user_id" not in client.session
        response = client.post(reverse("accounts:two_factor_login"), {"code": "641235"})
    assert response.status_code == 302
    assert response.url == reverse("accounts:profile_edit")


def test_settings_translation_and_saved_feedback_in_new_language(editor):
    result = editor.post(section("region"), {**REGION, "revision": 0}, follow=True)
    assert result.status_code == 200
    assert b'<html lang="fr">' in result.content
    assert b'Langue et r\xc3\xa9gion' in result.content
    assert "Préférences enregistrées.".encode() in result.content
    assert "Gérer mon avatar".encode() in editor.get(reverse("accounts:preferences")).content
    result = editor.post(
        section("region"), {**REGION, "language": "en", "revision": 1}, follow=True,
    )
    assert b'<html lang="en">' in result.content
    assert b'Preferences saved.' in result.content


def test_public_language_switch_and_return_to_browser(client):
    page = reverse("accounts:login")
    url = reverse("accounts:guest_language")
    first = client.get(page, HTTP_ACCEPT_LANGUAGE="es, fr-CA;q=0.9, en;q=0.3")
    assert url.encode() in first.content
    assert "Se connecter".encode() in first.content
    client.post(url, {"page": "accounts:login", "language": "en"})
    assert b"Sign in" in client.get(page, HTTP_ACCEPT_LANGUAGE="fr").content
    client.post(url, {"page": "accounts:login", "language": "auto"})
    assert client.get(page, HTTP_ACCEPT_LANGUAGE="fr")["Content-Language"] == "fr"


def test_private_preferences_do_not_expose_security_switches(editor, owner):
    response = editor.post(section("notifications"), {
        "notification_filter": "all", "digest": "off", "revision": 0,
        "security_email": "off", "is_staff": "on", "is_active": "off",
    })
    assert response.status_code == 302
    owner.refresh_from_db()
    assert owner.is_active and not owner.is_staff
    assert "security_email" not in editor.get(section("notifications")).context["form"].fields
