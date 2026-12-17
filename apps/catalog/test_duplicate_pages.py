"""EX-058: review, preview and confirm a directional merge as a verified member of staff."""

import re
from urllib.parse import parse_qs, urljoin, urlsplit

import pytest
from django.contrib.auth.models import Permission
from django.test import Client
from django.urls import reverse

from apps.accounts.preference_models import AccountPreferences
from apps.accounts.test_account_accessibility import Page
from apps.accounts.test_account_administration import sign_in
from apps.accounts.test_account_lifecycle import make_painter

from .models import (
    Brand,
    Category,
    ColourFamily,
    ContributionEvent,
    Paint,
    PaintMerge,
    PaintRange,
    PrivatePaint,
)

pytestmark = pytest.mark.django_db


def url(name, *args):
    return reverse("catalog:" + name, args=args)


def preview(keep, other):
    return url("duplicate_preview", keep.pk, other.pk)


def links(response):
    return [
        urljoin(response.wsgi_request.path, attrs["href"])
        for tag, attrs in Page(response.content.decode()).elements
        if tag == "a" and attrs.get("href")
    ]


def submission(client, path):
    page = client.get(path)
    assert page.status_code == 200
    fields = {
        attrs["name"]: attrs
        for tag, attrs in Page(page.content.decode()).elements
        if tag == "input" and attrs.get("name")
    }
    token = fields["token"]["value"]
    assert token and fields["token"]["type"] == "hidden"
    assert fields["csrfmiddlewaretoken"]["value"]
    assert fields["confirm"]["type"] == "checkbox" and "checked" not in fields["confirm"]
    return {"token": token, "confirm": "on"}


def grant(code="merge_paints"):
    return Permission.objects.get(content_type__app_label="catalog", codename=code)


@pytest.fixture
def operator(client):
    user = make_painter("MergeOperator")
    user.is_staff = True
    user.save(update_fields=["is_staff"])
    user.user_permissions.add(grant())
    sign_in(client, user)
    return user


@pytest.fixture
def pair():
    brand = Brand.objects.create(name="Winter Studio")
    category = Category.objects.create(name="Glazes")
    keep = Paint.objects.create(
        name="Pale Sand",
        reference="AC-01",
        brand=brand,
        category=category,
        source="Brand leaflet",
        status=Paint.Status.PUBLISHED,
        hex_colour="#ECC981",
    )
    other = Paint.objects.create(
        name="Light Ochre",
        reference="AC 01",
        brand=brand,
        category=category,
        source="Trade catalogue",
        status=Paint.Status.PUBLISHED,
        hex_colour="#DDC080",
        paint_range=PaintRange.objects.create(brand=brand, name="Traditional"),
    )
    return keep, other


@pytest.fixture
def private_links(pair):
    keep, other = pair
    owner = make_painter("PrivateCollector")
    another = make_painter("HiddenStudio")
    records = []
    for i, (user, product) in enumerate(((owner, keep), (owner, other), (another, other))):
        item = PrivatePaint.objects.create(
            owner=user,
            name=f"My recipe {i}",
            brand="Handwritten brand",
            category="Ink",
            source="Personal notebook",
            notes=f"Secret mixture {i}",
            status="linked",
            revision=3,
            shared_paint=product,
        )
        event = ContributionEvent.objects.create(
            private_paint=item,
            revision=3,
            kind="linked",
            snapshot={"name": item.name, "product": str(product.pk)},
        )
        records.append((item, event))
    return records


def assert_private_data_absent(response, private_links):
    assert response.status_code == 200
    html = response.content.decode().replace("<wbr>", "")
    for item, _ in private_links:
        for value in (
            item.owner.username,
            item.owner.email,
            str(item.pk),
            item.name,
            item.source,
            item.notes,
        ):
            assert value not in html


@pytest.mark.parametrize("role", ["guest", "member", "grant_only", "other_grants", "no_otp"])
def test_all_duplicate_routes_require_their_own_permission_and_verified_staff(client, pair, role):
    if role != "guest":
        user = make_painter("PaletteVisitor")
        if role in {"other_grants", "no_otp"}:
            user.is_staff = True
            user.save(update_fields=["is_staff"])
        if role == "other_grants":
            user.user_permissions.add(grant("manage_catalog"), grant("moderate_contributions"))
        elif role in {"no_otp", "grant_only"}:
            user.user_permissions.add(grant())
        if role in {"grant_only", "other_grants"}:
            sign_in(client, user)
        else:
            client.force_login(user)

    for path in (url("duplicates"), preview(*pair), url("duplicate_history")):
        response = client.get(path)
        if role in {"guest", "no_otp"}:
            target = "accounts:login" if role == "guest" else "accounts:two_factor_settings"
            assert response.status_code == 302 and response.url == reverse(target)
        else:
            assert response.status_code == 403
    if role in {"member", "grant_only", "other_grants"}:
        assert url("duplicates") not in client.get(url("index")).content.decode()
        assert client.post(preview(*pair), {"confirm": "on"}).status_code == 403
    assert not PaintMerge.objects.exists()


def test_preview_does_not_authorize_a_post_after_revocation(client, operator, pair):
    path = preview(*pair)
    data = submission(client, path)
    operator.user_permissions.remove(grant())
    assert client.post(path, data).status_code == 403
    assert not PaintMerge.objects.exists()


def test_read_only_routes_method_restrictions_and_csrf(client, operator, pair):
    path = preview(*pair)
    for route in (url("duplicates"), url("duplicate_history"), path):
        response = client.get(route)
        assert response.status_code == 200 and "no-store" in response["Cache-Control"]
        assert client.put(route).status_code == 405
        if route != path:
            assert client.post(route).status_code == 405
    secure = Client(enforce_csrf_checks=True)
    secure.cookies = client.cookies.copy()
    assert secure.post(path, submission(secure, path)).status_code == 403
    assert not PaintMerge.objects.exists()


@pytest.mark.parametrize("reason", ["same", "unrelated", "draft", "archived", "brand", "range"])
def test_only_visible_distinct_matching_products_are_offered(client, operator, pair, reason):
    keep, other = pair
    if reason == "same":
        assert client.get(preview(keep, keep)).status_code == 404
        return
    if reason == "unrelated":
        other.reference = "ZZ-20"
        other.save(update_fields=["reference"])
    elif reason in {"draft", "archived"}:
        other.status = reason
        other.save(update_fields=["status"])
    else:
        obj = other.brand if reason == "brand" else other.paint_range
        obj.is_archived = True
        obj.save(update_fields=["is_archived"])
    assert not list(client.get(url("duplicates")).context["page_obj"])
    for path in (preview(keep, other), preview(other, keep)):
        assert client.get(path).status_code == 404


def test_french_navigation_comparison_in_both_directions_and_cancel(client, operator, pair):
    AccountPreferences.objects.update_or_create(
        user=operator, defaults={"language": "fr", "page_size": 50}
    )
    index = client.get(url("index"), HTTP_ACCEPT_LANGUAGE="en")
    assert url("duplicates") + "#main-content" in links(index)
    assert "Doublons de peinture" in index.content.decode()
    listing = client.get(url("duplicates"))
    assert listing.context["page_obj"].paginator.per_page == 50
    [candidate] = list(listing.context["page_obj"])
    assert candidate.exact and candidate.reasons
    assert {candidate.keep, candidate.other} == set(pair)
    assert "Correspondance exacte" in listing.content.decode()
    assert url("duplicate_history") + "#main-content" in links(listing)

    first = preview(candidate.keep, candidate.other)
    second = preview(candidate.other, candidate.keep)
    assert first + "#main-content" in links(listing)
    for path, swapped in ((first, second), (second, first)):
        page = client.get(path)
        html = page.content.decode()
        assert "Comparer les peintures" in html and "Confirmer la fusion" in html
        assert swapped + "#main-content" in links(page)
        assert any(
            tag == "form"
            and attrs.get("method", "").lower() == "post"
            and attrs.get("action") == path
            for tag, attrs in Page(html).elements
        )
        for product in pair:
            assert product.name in html and product.reference in html and product.source in html
    cancel = url("duplicates") + "#main-content"
    assert cancel in links(page) and "Annuler" in html
    assert client.get(cancel).status_code == 200
    assert not PaintMerge.objects.exists() and Paint.objects.published().count() == 2


def test_possible_duplicate_needs_explicit_confirmation_just_like_an_exact_match(
    client, operator, pair
):
    keep, other = pair
    other.name, other.reference = keep.name.lower(), ""
    other.save(update_fields=["name", "reference"])
    AccountPreferences.objects.update_or_create(user=operator, defaults={"language": "fr"})
    listing = client.get(url("duplicates"))
    [candidate] = list(listing.context["page_obj"])
    assert not candidate.exact and candidate.reasons
    assert "Doublon potentiel" in listing.content.decode()
    path = preview(other, keep)
    data = submission(client, path)
    for field in ("token", "confirm"):
        response = client.post(path, {k: v for k, v in data.items() if k != field})
        assert response.status_code == 200 and field in response.context["form"].errors
        assert not PaintMerge.objects.exists()
    assert client.post(path, data).status_code == 302
    merge = PaintMerge.objects.get()
    assert not merge.exact and merge.keep_id == other.pk and merge.other_id == keep.pk


@pytest.mark.parametrize("change", ["tamper", "reverse", "edit"])
def test_changed_pair_or_preview_cannot_be_confirmed(client, operator, pair, change):
    keep, other = pair
    path = preview(keep, other)
    data = submission(client, path)
    if change == "tamper":
        data["token"] = "x" + data["token"]
    elif change == "reverse":
        path = preview(other, keep)
    else:
        other.source = "New edition"
        other.save()
    assert client.post(path, data).status_code == 409
    assert not PaintMerge.objects.exists() and Paint.objects.published().count() == 2


def test_confirm_preserves_links_and_records_only_public_details_in_history(
    client, operator, pair, private_links
):
    keep, other = pair
    neutral = ColourFamily.objects.create(name="Neutral")
    yellow = ColourFamily.objects.create(name="Sunflower")
    keep.families.add(neutral)
    other.families.add(neutral, yellow)
    AccountPreferences.objects.update_or_create(user=operator, defaults={"language": "fr"})
    path = preview(keep, other)
    assert_private_data_absent(client.get(url("duplicates")), private_links)
    page = client.get(path)
    assert_private_data_absent(page, private_links)
    html = page.content.decode()
    assert neutral.name in html and yellow.name in html
    assert re.findall(r"Peintures privées liées\s*</dt>\s*<dd>\s*(\d+)", html) == ["1", "2"]
    data = submission(client, path)
    response = client.post(path, data)
    assert response.status_code == 302 and response.url == url("duplicates") + "#main-content"
    assert client.post(path, data).status_code == 409
    assert not list(client.get(url("duplicates")).context["page_obj"])

    keep.refresh_from_db()
    other.refresh_from_db()
    assert Paint.objects.count() == 2 and list(Paint.objects.published()) == [keep]
    assert keep.name == "Pale Sand" and keep.hex_colour == "#ECC981" and not keep.paint_range_id
    assert other.status == Paint.Status.ARCHIVED and other.name == "Light Ochre"
    assert set(keep.families.all()) == {neutral, yellow}
    log = PaintMerge.objects.get()
    assert log.actor_id == operator.pk and log.keep == keep and log.other == other and log.exact
    assert log.keep_before["name"] == keep.name and log.other_before["name"] == other.name
    assert log.moved_links == 2 and log.added_families == 1
    history = client.get(url("duplicate_history"))
    assert_private_data_absent(history, private_links)
    html = history.content.decode()
    assert "Historique des fusions" in html and keep.name in html and other.name in html

    for item, event in private_links:
        current = PrivatePaint.objects.get(pk=item.pk)
        assert current.shared_paint_id == keep.pk and current.owner_id == item.owner_id
        assert current.notes == item.notes and current.revision == item.revision
        original = current.events.get()
        assert original.pk == event.pk and original.snapshot == event.snapshot
    viewer = Client()
    moved = private_links[-1][0]
    viewer.force_login(moved.owner)
    old = viewer.get(url("detail", other.pk))
    assert old.status_code in (301, 302) and urlsplit(old.url).path == url("detail", keep.pk)
    assert viewer.get(old.url).status_code == 200
    own = viewer.get(url("private_detail", moved.pk)).content.decode()
    assert moved.notes in own and url("detail", keep.pk) in own
    assert viewer.get(url("duplicate_history")).status_code == 403


def test_pagination_displays_each_pair_once_and_preserves_page_size(client, operator):
    category = Category.objects.create(name="Acrylics")
    brands = Brand.objects.bulk_create([Brand(name=f"Studio {i}") for i in range(26)])
    Paint.objects.bulk_create(
        [
            Paint(
                name="Ocean Grey",
                brand=brand,
                category=category,
                source=source,
                status=Paint.Status.PUBLISHED,
            )
            for brand in brands
            for source in ("Catalogue", "Box")
        ]
    )
    page = client.get(url("duplicates"), {"size": "25", "owner": "forged"})
    first = list(page.context["page_obj"])
    assert len(first) == 25
    next_page = next(
        urlsplit(link)
        for link in links(page)
        if parse_qs(urlsplit(link).query).get("page") == ["2"]
    )
    assert parse_qs(next_page.query) == {"page": ["2"], "size": ["25"]}
    [last] = list(client.get(next_page.geturl()).context["page_obj"])
    pairs = first + [last]
    assert {item.keep.brand_id for item in pairs} == {brand.pk for brand in brands}
    assert all(
        item.other.brand_id == item.keep.brand_id and item.keep != item.other for item in pairs
    )
