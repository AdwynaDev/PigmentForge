"""EX-004, EX-007, EX-057: owner and reviewer journeys through the real routes."""

from unittest.mock import patch

import pytest
from django.contrib.auth.models import Permission
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse

from apps.accounts.notification_models import Notification
from apps.accounts.preference_models import AccountPreferences
from apps.accounts.test_account_administration import sign_in
from apps.accounts.test_account_lifecycle import make_painter

from .models import Brand, Category, ContributionEvent, Paint, PaintRange, PrivatePaint

pytestmark = pytest.mark.django_db

PRODUCT = {
    "brand": "Lunar Works",
    "name": "Pine Ash",
    "paint_range": "Moonrise",
    "reference": "LW-17",
    "category": "Ink",
    "source": "Printed bottle label",
    "hex_colour": "#314047",
    "volume_ml": "17",
    "notes": "Personal recipe for the cloak",
}


def url(name, item=None):
    return reverse("catalog:" + name, args=[item.pk] if item else [])


@pytest.fixture
def owner(client):
    user = make_painter("InkPainter")
    client.force_login(user)
    return user


@pytest.fixture
def item(owner):
    return PrivatePaint.objects.create(owner=owner, **PRODUCT)


def submit(client, item):
    response = client.post(
        url("private_submit", item), {"revision": item.revision, "confirm": "on"}
    )
    assert response.status_code == 302
    item.refresh_from_db()
    assert item.status == "pending"


@pytest.fixture
def pending(client, item):
    submit(client, item)
    return item


def grant():
    return Permission.objects.get(
        content_type__app_label="catalog", codename="moderate_contributions"
    )


def staff_user():
    staff = make_painter("InkReviewer")
    staff.is_staff = True
    staff.save(update_fields=["is_staff"])
    return staff


@pytest.fixture
def moderator():
    staff = staff_user()
    staff.user_permissions.add(grant())
    browser = Client()
    sign_in(browser, staff)
    return browser


def feedback(item, *, kind="changes", message="Please check the label."):
    return {"revision": item.revision, "action": "feedback", "kind": kind, "message": message}


def notice(item, outcome):
    event = Notification.objects.get(user=item.owner, notification_type="catalog_" + outcome)
    assert event.category == Notification.Category.ACCOUNT
    assert event.read_at is None
    assert item.unread
    return event


def test_anonymous_pages_require_login(item):
    guest = Client()
    for path in [
        url("private_list"),
        url("private_new"),
        url("private_detail", item),
        url("private_edit", item),
        url("moderation_queue"),
        url("review", item),
    ]:
        response = guest.get(path)
        assert response.status_code == 302 and response.url == reverse("accounts:login")


def test_creation_is_private_even_with_forged_decision_fields(client, owner):
    other = make_painter("OtherPainter")
    data = dict(PRODUCT, owner=other.pk, status="linked", shared_paint=123, confirm="on")
    response = client.post(url("private_new"), data)
    assert response.status_code == 302
    item = PrivatePaint.objects.get()
    assert item.owner_id == owner.pk and item.status == "private"
    assert item.shared_paint_id is None
    for name in ("private_list", "private_detail"):
        page = client.get(url(name, item if name == "private_detail" else None))
        assert page.status_code == 200 and item.name in page.content.decode()
        assert "no-store" in page["Cache-Control"]
        assert "noindex" in page["X-Robots-Tag"]
    assert item.name not in client.get(url("index")).content.decode()
    assert not Brand.objects.filter(name=PRODUCT["brand"]).exists()
    assert not Paint.objects.exists()


def test_french_navigation_and_escaped_personal_notes(client, owner):
    AccountPreferences.objects.create(user=owner, language="fr")

    def get(path):
        return client.get(path, HTTP_ACCEPT_LANGUAGE="en").content.decode()

    assert url("private_list") in get(url("index"))
    listing = get(url("private_list"))
    assert "Mes peintures privées" in listing and url("private_new") in listing
    assert url("moderation_queue") not in listing
    assert client.post(url("private_new"), dict(PRODUCT, notes="<em>ink</em>")).status_code == 302
    detail = get(url("private_detail", PrivatePaint.objects.get()))
    assert "&lt;em&gt;ink&lt;/em&gt;" in detail and "<em>ink</em>" not in detail
    assert "Proposer au catalogue" in detail


@pytest.mark.parametrize(
    "field,invalid",
    [
        ("brand", "  "),
        ("name", ""),
        ("category", ""),
        ("source", " "),
        ("hex_colour", "red"),
        ("barcode", "12345678"),
        ("volume_ml", "-1"),
    ],
)
def test_create_rejects_bad_fields(client, owner, field, invalid):
    response = client.post(url("private_new"), {**PRODUCT, field: invalid})
    assert response.status_code == 200
    assert field in response.context["form"].errors
    assert not PrivatePaint.objects.exists()


def test_submission_requires_consent_and_csrf(client, item):
    path = url("private_submit", item)
    assert client.get(path).status_code == 405
    assert client.post(path, {"revision": item.revision}).status_code in (200, 400)
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(item.owner)
    assert browser.post(path, {"revision": item.revision, "confirm": "on"}).status_code == 403
    item.refresh_from_db()
    assert item.status == "private"
    assert not Paint.objects.exists()


def test_pending_owner_cannot_rewrite_submitted_fields(client, pending):
    data = dict(PRODUCT, name="Changed after submission", revision=pending.revision)
    assert client.post(url("private_edit", pending), data).status_code in (404, 409)
    pending.refresh_from_db()
    assert pending.status == "pending" and pending.name == PRODUCT["name"]
    assert client.get(url("private_detail", pending)).status_code == 200


def test_other_member_cannot_discover_read_modify_or_submit(item):
    browser = Client()
    other = make_painter("AnotherPainter")
    browser.force_login(other)
    assert item.name not in browser.get(url("private_list")).content.decode()
    for route in ("private_detail", "private_edit"):
        assert browser.get(url(route, item)).status_code == 404
    for route in ("private_edit", "private_submit", "mark_read"):
        data = dict(PRODUCT, revision=item.revision, confirm="on", name="Overwritten")
        assert browser.post(url(route, item), data).status_code == 404
    item.refresh_from_db()
    assert item.status == "private" and item.name == PRODUCT["name"]
    # A matching private reference on another account is neither a conflict nor a suggestion.
    assert browser.post(url("private_new"), dict(PRODUCT, notes="")).status_code == 302
    own = PrivatePaint.objects.get(owner=other)
    detail = browser.get(url("private_detail", own)).content.decode()
    assert str(item.pk) not in detail and item.notes not in detail


@pytest.mark.parametrize("role", ["member", "staff_without_grant", "member_with_grant"])
def test_moderation_needs_both_staff_and_specific_grant(client, pending, role):
    if role == "member":
        browser = client
    else:
        browser = Client()
        staff = staff_user() if role == "staff_without_grant" else make_painter("DelegatedPainter")
        if role == "member_with_grant":
            staff.user_permissions.add(grant())
        sign_in(browser, staff)
    assert browser.get(url("moderation_queue")).status_code == 403
    assert browser.get(url("review", pending)).status_code == 403
    assert browser.post(url("review", pending), feedback(pending)).status_code == 403
    pending.refresh_from_db()
    assert pending.status == "pending"


def test_staff_cannot_skip_two_factor_enrolment(client):
    staff = staff_user()
    staff.user_permissions.add(grant())
    client.force_login(staff)
    assert client.get(url("moderation_queue")).url == reverse("accounts:two_factor_settings")


def test_reviewer_loses_permission_between_loading_and_saving(pending):
    staff = staff_user()
    staff.user_permissions.add(grant())
    browser = Client()
    sign_in(browser, staff)
    assert browser.get(url("review", pending)).status_code == 200
    staff.user_permissions.remove(grant())
    assert browser.post(url("review", pending), feedback(pending)).status_code == 403
    pending.refresh_from_db()
    assert pending.status == "pending"


def test_reviewers_cannot_decide_their_own_submission():
    staff = staff_user()
    staff.user_permissions.add(grant())
    browser = Client()
    sign_in(browser, staff)
    item = PrivatePaint.objects.create(owner=staff, **PRODUCT)
    submit(browser, item)
    assert item.name not in browser.get(url("moderation_queue")).content.decode()
    assert browser.post(url("review", item), feedback(item)).status_code in (403, 404)
    item.refresh_from_db()
    assert item.status == "pending"


def test_moderation_only_exposes_submitted_product_information(pending, moderator):
    other = PrivatePaint.objects.create(
        owner=pending.owner, **dict(PRODUCT, name="Undisclosed Ochre", reference="Z")
    )
    for path in (url("moderation_queue"), url("review", pending)):
        page = moderator.get(path)
        assert page.status_code == 200 and "no-store" in page["Cache-Control"]
        html = page.content.decode()
        assert pending.name in html and pending.notes not in html
        assert pending.owner.email not in html and pending.owner.username not in html
        assert other.name not in html
    assert moderator.get(url("review", other)).status_code == 404
    assert moderator.get(url("private_detail", pending)).status_code == 404
    pending.owner.is_active = False
    pending.owner.save(update_fields=["is_active"])
    assert moderator.post(url("review", pending), feedback(pending)).status_code in (403, 404, 409)


def test_corrected_publication_requires_checked_source_and_preserves_original(
    client, pending, moderator
):
    category = Category.objects.create(name="Inks")
    path = url("review", pending)
    data = {
        "action": "approve",
        "revision": pending.revision,
        "category_id": category.pk,
        "brand": pending.brand,
        "name": "Pine Ash Ink",
        "reference": "LW-017",
        "source": "Manufacturer sheet",
    }
    assert moderator.post(path, data).status_code == 200
    assert not Paint.objects.exists()
    assert moderator.post(path, dict(data, verified="on")).status_code == 302
    pending.refresh_from_db()
    published = Paint.objects.published().get()
    assert published.name == data["name"] and published.reference == data["reference"]
    assert pending.shared_paint_id == published.pk and pending.status == "linked"
    assert pending.name == PRODUCT["name"] and pending.notes == PRODUCT["notes"]
    assert pending.notes not in client.get(url("detail", published)).content.decode()
    assert url("detail", published) in client.get(url("private_detail", pending)).content.decode()
    event = notice(pending, "approved")
    outsider = Client()
    outsider.force_login(make_painter("OtherPainter"))
    mark_read = url("mark_read", pending)
    assert outsider.post(mark_read, {"revision": pending.revision}).status_code == 404
    assert client.get(mark_read).status_code == 405
    event.refresh_from_db()
    assert event.read_at is None
    assert client.post(mark_read, {"revision": pending.revision}).status_code == 302
    event.refresh_from_db()
    assert event.read_at is not None


def test_link_existing_paint_rejects_unrelated_or_hidden_targets(client, pending, moderator):
    brand = Brand.objects.create(name=pending.brand)
    category = Category.objects.create(name="Inks")
    path = url("review", pending)
    data = {"action": "link", "revision": pending.revision, "verified": "on"}
    common = {"brand": brand, "category": category, "source": "Label"}
    hidden = Paint.objects.create(name=pending.name, status="draft", **common)
    other = Paint.objects.create(name="Granite", status="published", **common)
    match = Paint.objects.create(
        name="Mist", reference=pending.reference, status="published", **common
    )
    page = client.get(url("private_detail", pending)).content.decode()
    assert url("detail", match) in page and str(hidden.pk) not in page
    for invalid in [hidden, other]:
        assert moderator.post(path, dict(data, target=invalid.pk)).status_code in (200, 409)
    assert moderator.post(path, dict(data, target=match.pk)).status_code == 302
    pending.refresh_from_db()
    assert pending.shared_paint_id == match.pk and pending.notes == PRODUCT["notes"]
    assert Paint.objects.count() == 3
    notice(pending, "linked")


@pytest.mark.parametrize("kind", ["changes", "rejected"])
def test_feedback_is_explained_and_owner_can_revise_and_resubmit(client, pending, moderator, kind):
    path = url("review", pending)
    assert moderator.post(path, feedback(pending, kind=kind, message=" ")).status_code == 200
    assert not Paint.objects.exists()
    message = "Please specify the range."
    decision = feedback(pending, kind=kind, message=message)
    assert moderator.post(path, decision).status_code == 302
    pending.refresh_from_db()
    assert pending.status == kind and pending.notes == PRODUCT["notes"]
    assert ContributionEvent.objects.filter(private_paint=pending, message=message).exists()
    assert message in client.get(url("private_detail", pending)).content.decode()
    notice(pending, kind)
    data = dict(PRODUCT, revision=pending.revision, paint_range="Moonrise II")
    assert client.post(url("private_edit", pending), data).status_code == 302
    pending.refresh_from_db()
    assert pending.paint_range == "Moonrise II"
    submit(client, pending)
    assert moderator.post(path, decision).status_code in (404, 409)
    pending.refresh_from_db()
    assert pending.status == "pending"
    assert not Paint.objects.exists()


def test_stale_private_form_does_not_replace_newer_values(client, item):
    old = dict(PRODUCT, revision=item.revision)
    path = url("private_edit", item)
    assert client.post(path, dict(old, notes="Updated recipe")).status_code == 302
    assert client.post(path, old).status_code == 409
    assert (
        client.post(
            url("private_submit", item), {"revision": old["revision"], "confirm": "on"}
        ).status_code
        == 409
    )
    item.refresh_from_db()
    assert item.notes == "Updated recipe" and item.status == "private"
    assert not item.events.exists()


def test_similar_paints_suggest_only_own_records_and_published_matches(client, item):
    matching = PrivatePaint.objects.create(
        owner=item.owner, **dict(PRODUCT, name="Another label", reference="lw-17")
    )
    hidden = PrivatePaint.objects.create(owner=make_painter("SecondPainter"), **PRODUCT)
    page = client.get(url("private_detail", item)).content.decode()
    assert url("private_detail", matching) in page
    assert url("private_detail", hidden) not in page
    assert PrivatePaint.objects.filter(owner=item.owner).count() == 2


def publication(item, category):
    return {
        "action": "approve",
        "revision": item.revision,
        "category_id": category.pk,
        "brand": item.brand,
        "paint_range": item.paint_range,
        "name": item.name,
        "reference": item.reference,
        "source": item.source,
        "verified": "on",
    }


def test_verification_requires_explicit_checkbox(pending, moderator):
    data = publication(pending, Category.objects.create(name="Inks"))
    response = moderator.post(url("review", pending), dict(data, verified="no"))
    assert response.status_code == 200 and "verified" in response.context["publish_form"].errors
    assert not Paint.objects.exists()


@pytest.mark.parametrize("by", ["barcode", "reference"])
def test_hidden_duplicate_blocks_publication_without_disclosure(client, pending, moderator, by):
    category = Category.objects.create(name="Inks")
    other = Paint.objects.create(
        name="Reserved factory prototype",
        brand=Brand.objects.create(name=pending.brand if by == "reference" else "Other brand"),
        category=category,
        source="Test record",
        reference=pending.reference.lower() if by == "reference" else "",
        barcode="4006381333931" if by == "barcode" else "",
        status="draft",
    )
    data = publication(pending, category)
    data["barcode"] = other.barcode
    response = moderator.post(url("review", pending), data)
    assert response.status_code == 409
    assert other.name not in response.content.decode()
    assert other.name not in client.get(url("private_detail", pending)).content.decode()
    pending.refresh_from_db()
    assert pending.status == "pending" and pending.last_notice_id is None
    assert Paint.objects.count() == 1 and not PaintRange.objects.exists()
    assert Brand.objects.count() == 1


def test_failed_notice_rolls_back_publication_and_all_side_effects(pending, moderator):
    data = publication(pending, Category.objects.create(name="Inks"))
    with patch.object(Notification.objects, "create", side_effect=RuntimeError("Notice failed")):
        with pytest.raises(RuntimeError, match="Notice failed"):
            moderator.post(url("review", pending), data)
    pending.refresh_from_db()
    assert pending.status == "pending" and pending.shared_paint_id is None
    assert not Brand.objects.exists() and not PaintRange.objects.exists()
    assert not Paint.objects.exists() and pending.last_notice_id is None
    assert pending.events.get().kind == "submitted"


def test_journal_preserves_both_versions_excluding_notes(pending, moderator):
    data = publication(pending, Category.objects.create(name="Inks"))
    data.update(name="Corrected name", notes="Injected note")
    assert moderator.post(url("review", pending), data).status_code == 302
    pending.refresh_from_db()
    first, last = pending.events.order_by("revision")
    assert first.kind == "submitted" and first.actor_id == pending.owner_id
    assert first.snapshot["name"] == PRODUCT["name"]
    assert last.kind == "approved" and last.actor_id != pending.owner_id
    assert last.snapshot["name"] == "Corrected name"
    assert last.snapshot["catalogue_id"] == str(pending.shared_paint_id)
    for event in (first, last):
        assert "notes" not in event.snapshot and pending.notes not in str(event.snapshot)
    assert pending.notes == PRODUCT["notes"]


@pytest.mark.parametrize(
    "change",
    [
        {"brand": " "},
        {"source": ""},
        {"name": ""},
        {"category": " "},
        {"revision": 0},
        {"volume_ml": 0},
        {"hex_colour": "#123XYZ"},
        {"status": "linked"},
        {"status": "unknown"},
    ],
)
def test_database_constraints_apply_even_without_forms(owner, change):
    item = PrivatePaint(owner=owner, **{**PRODUCT, **change})
    with pytest.raises(IntegrityError), transaction.atomic():
        PrivatePaint.objects.bulk_create([item])
    assert not PrivatePaint.objects.exists()


def test_decision_is_visible_in_the_authors_french_notification_center(client, pending, moderator):
    AccountPreferences.objects.create(user=pending.owner, language="fr")
    request = feedback(pending, kind="rejected", message="Unknown source.")
    assert moderator.post(url("review", pending), request).status_code == 302
    center = reverse("accounts:notifications")
    message = "Votre proposition a été refusée. Votre peinture reste privée."
    page = client.get(center)
    assert page.status_code == 200 and message in page.content.decode()
    assert pending.notes not in page.content.decode()
    assert client.get(url("index")).context["unread_count"] == 1
    assert message not in moderator.get(center, HTTP_ACCEPT_LANGUAGE="fr").content.decode()
    pending.refresh_from_db()
    assert client.post(url("mark_read", pending), {"revision": pending.revision}).status_code == 302
    assert client.get(url("index")).context["unread_count"] == 0
