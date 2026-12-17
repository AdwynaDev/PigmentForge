"""EX-058: normalized identities, stale decisions, aliases and transactional integrity."""

from itertools import combinations
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth.models import Permission
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import Client
from django.urls import reverse

from apps.accounts.test_account_administration import sign_in
from apps.accounts.test_account_lifecycle import make_painter

from .contributions import shared_matches
from .duplicates import CandidatePairs, candidates, compare
from .models import Brand, Category, ColourFamily, Paint, PaintMerge, PrivatePaint

pytestmark = pytest.mark.django_db


def make_paint(brand, category, name, reference="", **fields):
    return Paint.objects.create(
        brand=brand,
        category=category,
        name=name,
        reference=reference,
        source="Printed label",
        status=Paint.Status.PUBLISHED,
        **fields,
    )


@pytest.fixture
def pair():
    brand = Brand.objects.create(name="Éclat Studio")
    category = Category.objects.create(name="Paints")
    return (
        make_paint(brand, category, "Cobalt", "CS-063"),
        make_paint(brand, category, "Deep Blue", "cs.063", barcode="036000291452"),
    )


def reviewer(client, name):
    actor = make_painter(name)
    actor.is_staff = True
    actor.save(update_fields=["is_staff"])
    actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="catalog", codename="merge_paints")
    )
    sign_in(client, actor)
    return actor


@pytest.fixture
def editor(client):
    return reviewer(client, "PigmentEditor")


def prepare(browser, keep, other):
    url = reverse("catalog:duplicate_preview", args=[keep.pk, other.pk])
    page = browser.get(url)
    assert page.status_code == 200
    return url, {"token": page.context["form"]["token"].value(), "confirm": "on"}


def link(owner, paint):
    return PrivatePaint.objects.create(
        owner=owner,
        name="Personal",
        source="Bottle",
        category="Oil",
        brand="Private",
        status="linked",
        shared_paint=paint,
        notes="Not for the merge log",
    )


# TEST-EX-058-01 and 02
def test_gtin_matches_upc_and_ean_without_changing_original_codes(pair):
    _, upc = pair
    ean = make_paint(
        Brand.objects.create(name="Other"), upc.category, "Sea", barcode="0036000291452"
    )
    result = compare(upc, ean)
    assert result.exact and len(result.reasons) == 1
    assert (upc.barcode, ean.barcode) == ("036000291452", "0036000291452")


def test_conflicting_barcodes_prevent_an_exact_reference_match(pair):
    first, _ = pair
    first.barcode = "4006381333931"
    first.save()
    [result] = candidates()[:]
    assert not result.exact and len(result.reasons) == 2


def test_normalized_name_and_brand_match_even_without_codes(pair):
    first, second = pair
    first.name = "Café du Nord"
    second.brand = Brand.objects.create(name="ECLAT-STUDIO")
    second.name = "CAFE du-nord"
    second.reference = ""
    assert not compare(first, second).exact
    second.reference = "cs / 063"
    assert compare(first, second).exact


@pytest.mark.parametrize("reference", ["", " ", "-", "_.", "CS0630", "CS63"])
def test_empty_identifiers_or_different_significant_digits_are_not_evidence(pair, reference):
    first, second = pair
    second.barcode = ""
    second.reference = reference
    if not any(c.isalnum() for c in reference):
        first.reference = ""
    assert compare(first, second) is None


def test_brand_is_required_for_reference_or_name_matches(pair):
    first, second = pair
    second.brand = Brand.objects.create(name="Another Studio")
    second.name = first.name
    assert compare(first, second) is None


def test_index_counts_pairs_once_across_overlapping_keys_and_pages(pair, django_assert_num_queries):
    first, second = pair
    third = make_paint(first.brand, first.category, second.name, "CS 063", barcode="0036000291452")
    fourth = make_paint(first.brand, first.category, "Deep-Blue")
    fifth = make_paint(first.brand, first.category, first.name)
    all_paints = (*pair, third, fourth, fifth)
    expected = {frozenset((a.pk, b.pk)) for a, b in combinations(all_paints, 2) if compare(a, b)}
    with django_assert_num_queries(1):
        index = candidates()
        pages = [result for k in range(0, len(index), 2) for result in index[k : k + 2]]
        assert len(index) == len(expected) == len(pages)
        assert {frozenset((result.keep.pk, result.other.pk)) for result in pages} == expected
        assert [(p.keep.pk, p.other.pk) for p in pages] == [
            (p.keep.pk, p.other.pk) for p in index[:]
        ]


def test_large_name_group_can_jump_to_last_page_without_expanding_all_pairs(pair):
    first, _ = pair
    paints = [Paint(brand=first.brand, name="Black") for _ in range(1000)]
    index = CandidatePairs(paints)
    assert len(index) == 499500
    [last] = index[499499:]
    assert last.keep == paints[-2] and last.other == paints[-1]


# TEST-EX-058-03 and 06
@pytest.mark.parametrize("change", ["name", "brand", "category", "family", "swap_link", "archive"])
def test_new_review_required_even_when_counts_are_unchanged(client, editor, pair, change):
    keep, other = pair
    family = ColourFamily.objects.create(name="Indigo")
    other.families.add(family)
    item = link(editor, other)
    path, data = prepare(client, *pair)
    if change == "name":
        Paint.objects.filter(pk=keep.pk).update(name="Renamed without touching updated_at")
    elif change == "brand":
        Brand.objects.filter(pk=keep.brand_id).update(name="New brand")
    elif change == "category":
        Category.objects.filter(pk=other.category_id).update(name_fr="Peintures")
    elif change == "family":
        other.families.set([ColourFamily.objects.create(name="Blue")])
    elif change == "swap_link":
        item.delete()
        link(editor, other)
    elif change == "archive":
        Brand.objects.filter(pk=keep.brand_id).update(is_archived=True)
    page = client.post(path, data)
    assert page.status_code == 409 and "token" not in page.context
    assert not PaintMerge.objects.exists()
    assert PrivatePaint.objects.get().shared_paint == other


def test_preview_is_bound_to_the_reviewer_even_with_the_same_permission(client, editor, pair):
    path, data = prepare(client, *pair)
    second = Client()
    reviewer(second, "OtherEditor")
    assert second.post(path, data).status_code == 409
    assert not PaintMerge.objects.exists()


@pytest.mark.parametrize("confirm", ["true", "1", "yes", "off", ["off", "on"]])
def test_unexpected_checkbox_values_are_never_confirmation(client, editor, pair, confirm):
    path, data = prepare(client, *pair)
    page = client.post(path, {**data, "confirm": confirm})
    assert page.status_code == 200 and "confirm" in page.context["form"].errors
    assert not PaintMerge.objects.exists()


# TEST-EX-058-04 and 05
def test_audit_failure_rolls_back_every_change_and_allows_clean_retry(client, editor, pair):
    keep, other = pair
    item = link(editor, other)
    family = ColourFamily.objects.create(name="Blue")
    other.families.add(family)
    path, data = prepare(client, *pair)
    with patch.object(PaintMerge.objects, "create", side_effect=IntegrityError):
        assert client.post(path, data).status_code == 409
    assert not PaintMerge.objects.exists()
    assert set(Paint.objects.published()) == set(pair)
    assert not keep.families.exists() and other.families.get() == family
    item.refresh_from_db()
    assert item.shared_paint == other
    assert client.post(path, data).status_code == 302
    assert item.notes not in str(PaintMerge.objects.values().get())


def test_chained_merges_preserve_old_urls_identifiers_links_and_original_decisions(
    client, editor, pair
):
    middle, old = pair
    item = link(editor, old)
    latest = make_paint(middle.brand, middle.category, middle.name, "Final")
    for keep, other in ((middle, old), (latest, middle)):
        assert client.post(*prepare(client, keep, other)).status_code == 302
    original = PaintMerge.objects.get(other=old)
    assert original.keep == middle and original.target == latest
    assert original.keep_before["reference"] == middle.reference
    item.refresh_from_db()
    assert item.shared_paint == latest
    assert len(candidates()) == 0
    for former in (old, middle):
        response = client.get(reverse("catalog:detail", args=[former.pk]))
        assert response.url == reverse("catalog:detail", args=[latest.pk])
    for term in (old.reference, middle.reference, old.barcode, "Deep Blue"):
        page = client.get(reverse("catalog:index"), {"q": term})
        assert list(page.context["page_obj"]) == [latest]
    item.brand = old.brand.name
    for field in ("reference", "barcode", "name"):
        setattr(item, field, getattr(old, field))
        # Moderation locks only the selected paint even when the match came from an alias.
        assert shared_matches(item).select_for_update(of=("self",)).get() == latest
        setattr(item, field, "")
    with pytest.raises(ProtectedError), transaction.atomic():
        old.delete()
    latest.status = Paint.Status.ARCHIVED
    latest.save()
    assert client.get(reverse("catalog:detail", args=[old.pk])).status_code == 404
    item.barcode = old.barcode
    assert not shared_matches(item).exists()
    assert not list(client.get(reverse("catalog:index"), {"q": old.barcode}).context["page_obj"])


def test_archive_without_a_merge_never_creates_a_redirect_or_alias(client, editor, pair):
    keep, other = pair
    other.status = Paint.Status.ARCHIVED
    other.save()
    assert client.get(reverse("catalog:detail", args=[other.pk])).status_code == 404
    assert not list(client.get(reverse("catalog:index"), {"q": other.barcode}).context["page_obj"])
    assert Paint.objects.published().get() == keep


def test_original_and_current_brand_names_both_resolve_the_retired_reference(client, editor, pair):
    keep, other = pair
    assert client.post(*prepare(client, *pair)).status_code == 302
    Brand.objects.filter(pk=keep.brand_id).update(name="Renamed")
    for brand in [other.brand.name, "Renamed"]:
        item = PrivatePaint(name="Different", brand=brand, reference=other.reference)
        assert shared_matches(item).get() == keep
        page = client.get(reverse("catalog:index"), {"q": f"{brand} {other.reference}"})
        assert list(page.context["page_obj"]) == [keep]


def test_redirect_preserves_only_allowed_catalogue_parameters(client, editor, pair):
    keep, other = pair
    assert client.post(*prepare(client, *pair)).status_code == 302
    response = client.get(
        reverse("catalog:detail", args=[other.pk]),
        {"q": "Blue", "brand": ["10", "20"], "page": "3", "sort": "-price", "hidden": "private"},
    )
    target = urlsplit(response.url)
    assert target.path == reverse("catalog:detail", args=[keep.pk])
    params = parse_qs(target.query)
    assert params["q"] == ["Blue"] and params["brand"] == ["10", "20"]
    assert params["sort"] == ["-price"] and params["page"] == ["3"] and "hidden" not in params


@pytest.mark.parametrize("direction", ["same", "opposite", "shared_keeper"])
def test_only_first_reviewer_can_commit_overlapping_previews(client, editor, pair, direction):
    keep, other = pair
    third = make_paint(keep.brand, keep.category, keep.name, "Third")
    second = Client()
    reviewer(second, "DoubleCheck")
    first_choice = prepare(client, keep, other)
    next_pair = {
        "same": (keep, other),
        "opposite": (other, keep),
        "shared_keeper": (keep, third),
    }[direction]
    second_choice = prepare(second, *next_pair)
    assert client.post(*first_choice).status_code == 302
    assert second.post(*second_choice).status_code == 409
    assert PaintMerge.objects.get().actor == editor
    assert set(Paint.objects.published()) == {keep, third}


def test_preview_shows_earlier_redirects_without_exposing_private_details(client, editor, pair):
    middle, _ = pair
    assert client.post(*prepare(client, *pair)).status_code == 302
    final = make_paint(middle.brand, middle.category, middle.name, "Final")
    page = client.get(reverse("catalog:duplicate_preview", args=[final.pk, middle.pk]))
    assert page.context["redirect_count"] == 1
    assert not page.context["other_count"]


def test_rejected_post_does_not_precheck_later_consent(client, editor, pair):
    path, data = prepare(client, *pair)
    response = client.post(path, {"confirm": "on"})
    assert not response.context["form"]["confirm"].value()
    assert response.context["form"]["token"].value() == data["token"]
    assert not PaintMerge.objects.exists()
