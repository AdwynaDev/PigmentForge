from html.parser import HTMLParser

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .models import LegalAcceptance, LegalDocument
from .preference_models import AccountPreferences
from .services import publish_legal_documents
from .test_account_lifecycle import make_painter


pytestmark = pytest.mark.django_db


def document(kind="terms", *, language="en", version="2.0.0", status="published", required=True):
    label = f"{kind}-{language}-{version}"
    return LegalDocument.objects.create(
        document_type=kind, language=language, version=version, status=status,
        title=f"Title-{label}", content=f"Body-{label}",
        requires_reacceptance=required,
        published_at=None if status == "draft" else timezone.now(),
    )


@pytest.fixture
def owner(client):
    user = make_painter("LegalPainter")
    client.force_login(user)
    return user


def confirm(doc):
    return {"document_id": str(doc.pk), "confirm": "on"}


def pending(client):
    response = client.get(reverse("accounts:dashboard"))
    assert response.status_code == 200
    return response.context["legal_updates_pending"]


class ReviewForms(HTMLParser):
    """Read the fields from each review form, ignoring unrelated forms such as logout."""

    def __init__(self, response):
        super().__init__()
        self.forms = []
        self.current = None
        self.feed(response.content.decode())
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form" and attrs.get("action") == reverse("accounts:review_document"):
            assert attrs.get("method", "").lower() == "post"
            self.current = {}
            self.forms.append(self.current)
        if self.current is not None and tag == "input" and "name" in attrs:
            self.current[attrs["name"]] = attrs

    def handle_endtag(self, tag):
        if tag == "form":
            self.current = None

    def ids(self):
        return [fields["document_id"]["value"] for fields in self.forms]


def test_public_page_shows_current_translations_and_guest_language_switch(client):
    french = [document(kind, language="fr") for kind in ("terms", "privacy")]
    english = [document(kind) for kind in ("terms", "privacy")]
    page = reverse("accounts:legal_documents")
    switch = reverse("accounts:guest_language")
    response = client.get(page, HTTP_ACCEPT_LANGUAGE="es, fr-CA;q=0.8, en;q=0.4")
    assert response.status_code == 200 and response["Content-Language"] == "fr"
    html = response.content.decode()
    assert switch in html and "accounts:legal_documents" in html
    assert all(doc.content in html for doc in french)
    assert all(doc.content not in html for doc in english)
    assert not ReviewForms(response).forms

    response = client.post(switch, {"page": "accounts:legal_documents", "language": "en"})
    assert response.status_code == 302 and response.url == page
    result = client.get(page, HTTP_ACCEPT_LANGUAGE="fr")
    assert result["Content-Language"] == "en"
    assert all(doc.content.encode() in result.content for doc in english)
    assert all(doc.content.encode() not in result.content for doc in french)
    assert not LegalAcceptance.objects.exists()


def test_public_page_omits_drafts_archives_and_missing_translations(client):
    terms = document()
    hidden = [
        document(version="1.0.0", status="archived"),
        document("privacy", status="draft"),
        document("privacy", version="1.0.0", status="archived"),
        document("privacy", language="fr"),
    ]
    url = reverse("accounts:legal_documents")
    response = client.get(url, HTTP_ACCEPT_LANGUAGE="en")
    assert response.status_code == 200
    html = response.content.decode()
    assert terms.content in html
    for doc in hidden:
        assert doc.title not in html and doc.content not in html
    assert client.post(url, confirm(terms)).status_code == 405
    assert not LegalAcceptance.objects.exists()


def test_personal_history_and_review_require_authentication(client):
    terms = document()
    login = reverse("accounts:login")
    assert client.get(reverse("accounts:legal_center")).url == login
    assert client.post(reverse("accounts:review_document"), confirm(terms)).url == login
    assert not LegalAcceptance.objects.exists()


def test_history_includes_only_own_acceptances_even_for_archived_foreign_language(client, owner):
    other = make_painter("PrivateStudio")
    mine = document(version="1.2.3", language="fr", status="archived")
    theirs = document(version="1.1.7", status="archived")
    LegalAcceptance.objects.create(user=owner, document=mine)
    LegalAcceptance.objects.create(user=other, document=theirs)
    response = client.get(reverse("accounts:legal_center"), {"user_id": other.pk}, HTTP_ACCEPT_LANGUAGE="en")
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    html = response.content.decode()
    assert mine.version in html
    assert theirs.version not in html and other.username not in html and other.email not in html
    assert not ReviewForms(response).forms
    assert LegalAcceptance.objects.count() == 2


def test_reading_does_not_accept_and_only_required_updates_have_review_forms(client, owner):
    document("privacy", required=False)
    assert pending(client) is False
    terms = document()
    assert pending(client) is True
    center = reverse("accounts:legal_center")
    response = client.get(center)
    assert response.status_code == 200
    assert terms.content.encode() in response.content
    assert ReviewForms(response).ids() == [str(terms.pk)]
    assert client.post(center, confirm(terms)).status_code == 405
    assert client.get(reverse("accounts:review_document"), confirm(terms)).status_code == 405
    assert not LegalAcceptance.objects.exists()


def test_review_requires_csrf_and_explicit_confirmation_from_the_rendered_form(owner):
    terms = document()
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(owner)
    center = reverse("accounts:legal_center")
    review = reverse("accounts:review_document")
    [fields] = ReviewForms(browser.get(center)).forms
    assert fields["confirm"]["type"] == "checkbox" and "checked" not in fields["confirm"]
    assert fields["document_id"]["value"] == str(terms.pk)
    assert browser.post(review, confirm(terms)).status_code == 403
    data = {key: fields[key]["value"] for key in ("csrfmiddlewaretoken", "document_id")}
    assert browser.post(review, data).status_code == 400
    assert not LegalAcceptance.objects.exists()
    data["confirm"] = fields["confirm"].get("value", "on")
    response = browser.post(review, data)
    assert response.status_code == 302 and response.url == center
    assert LegalAcceptance.objects.get(user=owner).document == terms


def test_reviews_are_individual_per_document_type_version_and_user(client, owner):
    other = make_painter("SeparatePainter")
    old = document(version="1.0.0", status="archived")
    original = LegalAcceptance.objects.create(user=owner, document=old)
    terms, privacy = document(), document("privacy")
    center = reverse("accounts:legal_center")
    review = reverse("accounts:review_document")
    assert set(ReviewForms(client.get(center)).ids()) == {str(terms.pk), str(privacy.pk)}
    response = client.post(review, {**confirm(terms), "user_id": other.pk})
    assert response.status_code == 302 and response.url == center
    assert not other.legal_acceptances.exists()
    assert owner.legal_acceptances.get(document=old).pk == original.pk
    assert owner.legal_acceptances.filter(document=terms).exists()
    assert pending(client) is True
    assert ReviewForms(client.get(center)).ids() == [str(privacy.pk)]
    assert client.post(review, confirm(privacy)).url == center
    assert pending(client) is False
    assert not ReviewForms(client.get(center)).forms
    assert owner.legal_acceptances.count() == 3


def test_switching_language_cannot_duplicate_a_review_of_the_same_version(client, owner):
    english = document()
    french = document(language="fr")
    prefs = AccountPreferences.objects.create(user=owner, language="fr")
    center = reverse("accounts:legal_center")
    review = reverse("accounts:review_document")
    assert ReviewForms(client.get(center, HTTP_ACCEPT_LANGUAGE="en")).ids() == [str(french.pk)]
    assert client.post(review, confirm(english)).status_code in (400, 409)
    assert not LegalAcceptance.objects.exists()
    assert client.post(review, confirm(french)).url == center
    accepted = owner.legal_acceptances.get()

    prefs.language = "en"
    prefs.save(update_fields=["language"])
    assert pending(client) is False
    assert not ReviewForms(client.get(center)).forms
    client.post(review, confirm(english))
    record = owner.legal_acceptances.get()
    assert record.pk == accepted.pk and record.document == french
    assert record.accepted_at == accepted.accepted_at


@pytest.mark.parametrize("value", ["", "not-a-number", "-1", "99999999999999999999999999999"])
def test_invalid_document_id_never_creates_acceptance(client, owner, value):
    document()
    response = client.post(reverse("accounts:review_document"), {"document_id": value, "confirm": "on"})
    assert response.status_code in (400, 409)
    assert not LegalAcceptance.objects.exists()


@pytest.mark.parametrize(("status", "required"), [("draft", True), ("archived", True), ("published", False)])
def test_review_rejects_non_current_or_optional_documents(client, owner, status, required):
    item = document(status=status, required=required)
    response = client.post(reverse("accounts:review_document"), confirm(item))
    assert response.status_code in (400, 409)
    assert not LegalAcceptance.objects.exists()


def test_replacement_between_view_and_post_requires_reading_the_new_version(client, owner):
    current = document()
    document(language="fr")
    center = reverse("accounts:legal_center")
    assert ReviewForms(client.get(center)).ids() == [str(current.pk)]

    publisher = make_painter("LegalPublisher")
    publisher.is_superuser = True
    publisher.save(update_fields=["is_superuser"])
    new = document(version="3.0.0", status="draft")
    document(version="3.0.0", language="fr", status="draft")
    publish_legal_documents(actor=publisher, document_type="terms", version=new.version)

    response = client.post(reverse("accounts:review_document"), confirm(current))
    assert response.status_code in (400, 409)
    assert not LegalAcceptance.objects.exists()
    assert pending(client) is True
    assert ReviewForms(client.get(center)).ids() == [str(new.pk)]


def test_important_notice_reaches_all_personal_landing_pages_without_marking_it_read(client, owner):
    update = document()
    link = reverse("accounts:legal_center") + "#updates"
    pages = AccountPreferences._meta.get_field("start_page").choices
    for page, _ in pages:
        response = client.get(reverse("accounts:" + page), HTTP_ACCEPT_LANGUAGE="en")
        assert response.status_code == 200 and link in response.content.decode()
    assert not LegalAcceptance.objects.exists()
    assert client.post(reverse("accounts:review_document"), confirm(update)).status_code == 302
    assert link not in client.get(reverse("accounts:notifications")).content.decode()


def test_french_labels_match_the_private_and_public_pages(client, owner):
    AccountPreferences.objects.create(user=owner, language="fr")
    doc = document(language="fr")
    public = client.get(reverse("accounts:legal_documents")).content.decode()
    private = client.get(reverse("accounts:legal_center")).content.decode()
    assert "Conditions d’utilisation et confidentialité" in public
    assert doc.content in public and doc.content in private
    assert "Documents et préférences e-mail" in private
    assert "E-mails promotionnels" in private
    assert "Retirer mon consentement" not in private
