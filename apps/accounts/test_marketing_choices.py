from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import connections
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from .models import LegalAcceptance, LegalDocument, MarketingChoice
from .preference_models import AccountPreferences
from .session_models import UserSession
from .test_account_accessibility import Page
from .test_account_lifecycle import make_painter
from .test_legal_center import confirm, document


pytestmark = pytest.mark.django_db

SUBSCRIBE = {"revision": "0", "action": "subscribe", "opt_in": "on"}
WITHDRAW = {"revision": "1", "action": "withdraw"}


@pytest.fixture
def owner(client):
    user = make_painter("ChoicePainter")
    client.force_login(user)
    return user


@pytest.fixture
def endpoint():
    return reverse("accounts:marketing_choice")


def test_subscription_starts_off_and_separate_from_document_confirmations(client, owner, endpoint):
    current = document()
    center = reverse("accounts:legal_center")
    response = client.get(center)
    page = Page(response.content.decode())
    assert "checked" not in page.by_id("opt-in")
    assert "required" in page.by_id("opt-in")
    assert response.context["latest_choice"] is None
    assert response["X-Robots-Tag"] == "noindex, nofollow"
    assert client.get(endpoint, SUBSCRIBE).status_code == 405
    assert client.post(reverse("accounts:review_document"), {**confirm(current), **SUBSCRIBE}).url == center
    assert not MarketingChoice.objects.exists()
    assert LegalAcceptance.objects.count() == 1


def test_explicit_choice_then_withdrawal_preserve_history_and_do_not_send(
    client, owner, endpoint, mailoutbox, django_capture_on_commit_callbacks,
):
    AccountPreferences.objects.create(user=owner, language="fr", stock_email=True)
    center = reverse("accounts:legal_center")
    mailoutbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        assert client.post(endpoint, SUBSCRIBE).url == center
        enabled = client.get(center)
        assert enabled.context["latest_choice"].opted_in
        assert 'value="withdraw"' in enabled.content.decode()
        assert 'name="opt_in"' not in enabled.content.decode()
        assert client.post(endpoint, WITHDRAW).url == center
    assert not mailoutbox
    assert list(owner.marketing_choices.values_list("revision", "opted_in", "language")) == [
        (2, False, "fr"), (1, True, "fr"),
    ]
    assert not client.get(center).context["latest_choice"].opted_in
    assert AccountPreferences.objects.get(user=owner).stock_email
    assert not LegalAcceptance.objects.exists()


def test_old_form_cannot_restore_withdrawn_consent(client, owner, endpoint):
    assert client.post(endpoint, SUBSCRIBE).status_code == 302
    assert client.post(endpoint, SUBSCRIBE).status_code == 409
    assert client.post(endpoint, WITHDRAW).status_code == 302
    assert client.post(endpoint, SUBSCRIBE).status_code == 409
    assert not owner.marketing_choices.first().opted_in
    assert owner.marketing_choices.count() == 2


@pytest.mark.parametrize("data", [
    {"action": "subscribe", "revision": 0},
    {"action": "subscribe", "revision": 0, "opt_in": "off"},
    {**SUBSCRIBE, "action": ["subscribe", "withdraw"]},
    {**SUBSCRIBE, "revision": "0" * 100},
    {**SUBSCRIBE, "revision": "-1"},
    {**SUBSCRIBE, "revision": ["0", "1"]},
    {**SUBSCRIBE, "opt_in": ["off", "on"]},
    {**SUBSCRIBE, "action": "withdraw"},
])
def test_malformed_consent_forms_cannot_change_email_choices(client, owner, endpoint, data):
    assert client.post(endpoint, data).status_code == 400
    assert not MarketingChoice.objects.exists()


def test_anonymous_or_revoked_session_cannot_subscribe(client, owner, endpoint):
    login = reverse("accounts:login")
    assert Client().post(endpoint, SUBSCRIBE).url == login
    UserSession.objects.filter(user=owner).update(revoked_at=timezone.now())
    assert client.post(endpoint, SUBSCRIBE).url == login
    assert not MarketingChoice.objects.exists()


def test_consent_changes_require_csrf_in_both_directions(owner, endpoint):
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(owner)
    page = Page(browser.get(reverse("accounts:legal_center")).content.decode())
    token = next(attrs["value"] for tag, attrs in page.elements
                 if tag == "input" and attrs.get("name") == "csrfmiddlewaretoken")
    assert browser.post(endpoint, SUBSCRIBE).status_code == 403
    assert not MarketingChoice.objects.exists()
    assert browser.post(endpoint, {**SUBSCRIBE, "csrfmiddlewaretoken": token}).status_code == 302
    assert browser.post(endpoint, WITHDRAW).status_code == 403
    assert owner.marketing_choices.get().opted_in


def test_history_and_choice_owner_come_from_session_only(client, owner, endpoint):
    other = make_painter("SecondPainter")
    MarketingChoice.objects.create(user=other, revision=1, opted_in=True, language="fr")
    url = reverse("accounts:legal_center")
    page = client.get(url, {"user_id": other.pk, "choices": "9" * 200})
    assert page.context["latest_choice"] is None and not page.context["choices"]
    assert client.post(endpoint, {**SUBSCRIBE, "user_id": other.pk}).status_code == 302
    assert owner.marketing_choices.get().opted_in
    assert other.marketing_choices.count() == 1


def test_private_history_is_paginated_and_document_html_is_escaped(client, owner):
    for revision in range(1, 13):
        MarketingChoice.objects.create(
            user=owner, revision=revision, opted_in=bool(revision % 2), language="en",
        )
    payload = "<b>Example & text</b>"
    current = document()
    privacy = LegalDocument.objects.create(
        document_type="privacy", version="1.0.0", language="en", status="published",
        title=payload, content=payload, published_at=timezone.now(), requires_reacceptance=True,
    )
    for route in ["accounts:legal_documents", "accounts:legal_center"]:
        html = client.get(reverse(route), HTTP_ACCEPT_LANGUAGE="en").content.decode()
        assert str(escape(payload)) in html and payload not in html
        assert current.content in html
    assert client.post(reverse("accounts:review_document"), confirm(privacy)).status_code == 302
    page = client.get(reverse("accounts:legal_center"), {"choices": 2})
    assert [row.revision for row in page.context["choices"]] == [2, 1]
    assert payload not in page.content.decode() and str(escape(payload)) in page.content.decode()


def test_minor_release_does_not_hide_unanswered_major_update(client, owner):
    previous = document(version="1.9.0", status="archived")
    LegalAcceptance.objects.create(user=owner, document=previous)
    document(version="1.10.0", status="archived")
    latest = document(version="1.10.1", required=False)
    center = reverse("accounts:legal_center")
    assert client.get(center).context["pending"] == [latest]
    assert client.post(reverse("accounts:review_document"), confirm(latest)).url == center
    assert not client.get(center).context["pending"]


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("flow", ["marketing_choice", "review_document"])
def test_two_simultaneous_confirmations_record_only_one_decision(flow):
    owner = make_painter("ConcurrentChoices")
    browsers = [Client(), Client()]
    for browser in browsers:
        browser.force_login(owner)
    barrier = Barrier(2, timeout=15)
    data = SUBSCRIBE if flow == "marketing_choice" else confirm(document())
    endpoint = reverse("accounts:" + flow)

    def send(browser):
        try:
            barrier.wait()
            return browser.post(endpoint, data, HTTP_ACCEPT_LANGUAGE="en").status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(send, browsers))
    assert sorted(statuses) == [302, 409]
    assert owner.marketing_choices.count() + owner.legal_acceptances.count() == 1
