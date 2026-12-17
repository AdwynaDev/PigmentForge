"""EX-017, EX-055, EX-056: authenticated browser journeys for the shared catalogue."""

from unittest.mock import patch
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
    CatalogChange,
    Category,
    ContributionEvent,
    Paint,
    PaintRange,
    PrivatePaint,
)

pytestmark = pytest.mark.django_db

KINDS = ("brand", "range", "category")


def url(name, *args):
    return reverse("catalog:" + name, args=args)


def grant(code="manage_catalog"):
    return Permission.objects.get(content_type__app_label="catalog", codename=code)


def token(browser, path):
    page = browser.get(path)
    assert page.status_code == 200
    value = page.context["form"]["token"].value()
    assert value
    return value


def confirmed(browser, path, **fields):
    return browser.post(path, {"token": token(browser, path), "confirm": "on", **fields})


@pytest.fixture
def manager(client):
    user = make_painter("CatalogueManager")
    user.is_staff = True
    user.save(update_fields=["is_staff"])
    user.user_permissions.add(grant())
    sign_in(client, user)
    return user


@pytest.fixture
def paint():
    brand = Brand.objects.create(name="Dawn Workshop")
    return Paint.objects.create(
        name="Warm Ash",
        brand=brand,
        paint_range=PaintRange.objects.create(brand=brand, name="Pale Colours"),
        category=Category.objects.create(name="Glazes"),
        source="Box label",
        status=Paint.Status.PUBLISHED,
    )


@pytest.fixture
def routes(paint):
    return [
        url("manage"),
        url("manage_history"),
        url("manage_new", "range"),
        url("manage_edit", "category", paint.category_id),
        url("manage_state", "brand", paint.brand_id, "archive"),
    ]


@pytest.mark.parametrize("role", ["guest", "member", "review_only", "grant_only", "no_otp"])
def test_all_management_routes_require_staff_permission_and_verified_session(client, routes, role):
    if role != "guest":
        user = make_painter("PaletteViewer")
        if role in {"review_only", "no_otp"}:
            user.is_staff = True
            user.save(update_fields=["is_staff"])
        if role == "review_only":
            user.user_permissions.add(grant("moderate_contributions"))
        elif role in {"grant_only", "no_otp"}:
            user.user_permissions.add(grant())
        if role in {"review_only", "grant_only"}:
            sign_in(client, user)
        else:
            client.force_login(user)

    if role in {"member", "review_only", "grant_only"}:
        assert url("manage") not in client.get(url("index")).content.decode()
    for path in routes:
        page = client.get(path)
        if role in {"guest", "no_otp"}:
            target = "accounts:login" if role == "guest" else "accounts:two_factor_settings"
            assert page.status_code == 302 and page.url == reverse(target)
        else:
            assert page.status_code == 403
    if role in {"member", "review_only", "grant_only"}:
        for path in routes[2:]:
            assert client.post(path, {"name": "Forged", "confirm": "on"}).status_code == 403
    assert not CatalogChange.objects.exists()


def test_authorized_pages_are_uncached_and_refuse_unsupported_methods(client, manager, routes):
    for path in routes:
        response = client.get(path)
        assert response.status_code == 200 and "no-store" in response["Cache-Control"]
        assert client.put(path).status_code == 405
    for path in routes[:2]:
        assert client.post(path).status_code == 405
    assert not CatalogChange.objects.exists()


def test_session_and_signed_form_alone_do_not_replace_csrf(client, manager, paint):
    secure = Client(enforce_csrf_checks=True)
    secure.cookies = client.cookies.copy()
    path = url("manage_state", "brand", paint.brand_id, "archive")
    assert confirmed(secure, path).status_code == 403
    assert secure.post(url("manage_new", "brand"), {"name": "No token"}).status_code == 403
    assert not Brand.objects.get(pk=paint.brand_id).is_archived
    assert not CatalogChange.objects.exists()


def test_permission_is_checked_again_after_loading_the_form(client, manager, paint):
    path = url("manage_edit", "brand", paint.brand_id)
    data = {"token": token(client, path), "name": "New brand"}
    manager.user_permissions.remove(grant())
    assert client.post(path, data).status_code == 403
    assert client.get(url("manage_history")).status_code == 403
    assert Brand.objects.get(pk=paint.brand_id).name == paint.brand.name
    assert not CatalogChange.objects.exists()


def test_french_navigation_search_and_pagination_preserve_the_selected_kind(client, manager, paint):
    AccountPreferences.objects.update_or_create(
        user=manager, defaults={"language": "fr", "page_size": 50}
    )
    html = client.get(url("index"), HTTP_ACCEPT_LANGUAGE="en").content.decode()
    assert url("manage") in html and "Gérer le catalogue" in html
    assert url("moderation_queue") not in html
    page = client.get(url("manage"))
    assert page.context["page_obj"].paginator.per_page == 50
    assert list(page.context["page_obj"]) == [paint.brand]
    PaintRange.objects.bulk_create(
        [PaintRange(name=f"Tide {i:02}", brand=paint.brand) for i in range(26)]
    )
    query = {"kind": "range", "q": "tIdE", "size": "25"}
    first = client.get(url("manage"), query)
    items = list(first.context["page_obj"])
    assert len(items) == 25 and paint.paint_range not in items
    links = [
        urlsplit(urljoin(url("manage"), attrs["href"]))
        for tag, attrs in Page(first.content.decode()).elements
        if tag == "a" and attrs.get("href")
    ]
    second = next(link for link in links if parse_qs(link.query).get("page") == ["2"])
    params = parse_qs(second.query)
    assert params["kind"] == ["range"] and params["size"] == ["25"]
    assert params["q"][0].lower() == "tide"
    [last] = list(client.get(second.geturl()).context["page_obj"])
    assert last not in items and last.name.startswith("Tide")


def test_create_and_update_every_kind_with_audited_actor_and_no_overposting(client, manager):
    stranger = make_painter("StudioVisitor")
    data = {"name": "Sea Glass", "is_archived": "on", "actor": stranger.pk, "action": "archive"}
    assert client.post(url("manage_new", "brand"), data).status_code == 302
    brand = Brand.objects.get()
    assert brand.name == "Sea Glass" and not brand.is_archived
    assert (
        client.post(url("manage_new", "range"), {"name": "Zen", "brand": brand.pk}).status_code
        == 302
    )
    series = PaintRange.objects.get()
    assert series.brand == brand
    root = Category.objects.create(name="Colours")
    category = {"name": "Transparent", "name_fr": "Transparente", "parent": root.pk}
    assert client.post(url("manage_new", "category"), category).status_code == 302
    child = Category.objects.get(parent=root)
    assert child.name_fr == category["name_fr"]
    target = Category.objects.create(name="Mediums")
    for kind, obj, changes in (
        ("brand", brand, {"name": "Sea Spray", "is_archived": "on"}),
        ("range", series, {"name": "Zinc", "brand": brand.pk}),
        ("category", child, {"name": "Glaze", "name_fr": "Glacis", "parent": target.pk}),
    ):
        old = obj.name
        path = url("manage_edit", kind, obj.pk)
        assert client.post(path, {"token": token(client, path), **changes}).status_code == 302
        obj.refresh_from_db()
        assert obj.name == changes["name"]
        log = CatalogChange.objects.filter(kind=kind, object_id=obj.pk)
        assert log.get(action="create").actor_id == manager.pk
        edit = log.get(action="update")
        assert edit.actor_id == manager.pk
        assert edit.before["name"] == old and edit.after["name"] == obj.name
    assert child.name_fr == "Glacis" and child.parent_id == target.pk
    assert not brand.is_archived
    assert CatalogChange.objects.count() == 6


@pytest.mark.parametrize("kind", KINDS)
def test_duplicates_are_detected_with_normalized_case_and_whitespace(client, manager, paint, kind):
    model = {"brand": Brand, "range": PaintRange, "category": Category}[kind]
    related = {"brand": paint.brand} if kind == "range" else {}
    model.objects.create(name="Ocean Grey", **related)
    fields = {"brand": paint.brand_id} if kind == "range" else {}
    duplicate = {"name": " Ocean    GREY  ", **fields}
    previous = model.objects.count()
    assert client.post(url("manage_new", kind), duplicate).status_code in (200, 409)
    assert model.objects.count() == previous
    assert not CatalogChange.objects.exists()


def test_duplicate_checks_do_not_cross_brands_or_category_parents(client, manager, paint):
    other = Brand.objects.create(name="New Moon")
    data = {"name": paint.paint_range.name, "brand": other.pk}
    assert client.post(url("manage_new", "range"), data).status_code == 302
    parent = Category.objects.create(name="Other media")
    data = {"name": paint.category.name, "parent": parent.pk}
    assert client.post(url("manage_new", "category"), data).status_code == 302
    assert Category.objects.filter(name=paint.category.name).count() == 2


def test_a_range_in_use_cannot_be_moved_to_another_brand(client, manager, paint):
    path = url("manage_edit", "range", paint.paint_range_id)
    other = Brand.objects.create(name="Graphite Workshop")
    data = {"name": "Reassigned", "brand": other.pk, "token": token(client, path)}
    assert client.post(path, data).status_code in (200, 409)
    series = PaintRange.objects.get(pk=paint.paint_range_id)
    assert series.brand_id == paint.brand_id and series.name == paint.paint_range.name
    assert not CatalogChange.objects.exists()


@pytest.fixture
def personal(paint):
    member = make_painter("PrivateStudio")
    item = PrivatePaint.objects.create(
        owner=member,
        name=paint.name,
        brand=paint.brand.name,
        paint_range=paint.paint_range.name,
        category=paint.category.name,
        notes="For the centre of my shield",
        source="Label",
        status="linked",
        shared_paint=paint,
        revision=3,
    )
    ContributionEvent.objects.create(
        private_paint=item, actor=member, kind="submitted", revision=2, snapshot={"name": item.name}
    )
    return item


@pytest.mark.parametrize("kind", ["brand", "range"])
def test_archiving_and_restoring_keeps_paints_personal_data_and_history(
    client, manager, paint, personal, kind
):
    viewer = Client()
    viewer.force_login(personal.owner)
    obj = paint.brand if kind == "brand" else paint.paint_range
    state = url("manage_state", kind, obj.pk, "archive")
    product = url("detail", paint.pk)
    own = url("private_detail", personal.pk)
    original_event = personal.events.get()
    assert viewer.get(product).status_code == 200
    assert client.post(state, {"token": token(client, state)}).status_code in (200, 409)
    assert not CatalogChange.objects.exists()
    assert confirmed(client, state).status_code == 302
    obj.refresh_from_db()
    assert obj.is_archived and viewer.get(product).status_code == 404
    assert not list(viewer.get(url("index")).context["page_obj"])
    private_page = viewer.get(own).content.decode()
    assert personal.notes in private_page and product not in private_page
    assert confirmed(client, url("manage_state", kind, obj.pk, "restore")).status_code == 302
    obj.refresh_from_db()
    assert not obj.is_archived and viewer.get(product).status_code == 200
    assert product in viewer.get(own).content.decode()
    assert list(viewer.get(url("index")).context["page_obj"]) == [paint]
    personal.refresh_from_db()
    assert personal.shared_paint_id == paint.pk and personal.notes == "For the centre of my shield"
    assert personal.events.get() == original_event
    assert personal.events.get().snapshot == original_event.snapshot
    log = CatalogChange.objects.filter(kind=kind, object_id=obj.pk).order_by("pk")
    assert list(log.values_list("action", flat=True)) == ["archive", "restore"]


@pytest.mark.parametrize("cycle", ["self", "descendant"])
def test_category_edit_must_not_create_a_cycle(client, manager, paint, cycle):
    root = paint.category
    child = Category.objects.create(name="Glitter", parent=root)
    leaf = Category.objects.create(name="Copper", parent=child)
    path = url("manage_edit", "category", root.pk)
    parent = root if cycle == "self" else leaf
    data = {"name": root.name, "parent": parent.pk, "token": token(client, path)}
    assert client.post(path, data).status_code in (200, 409)
    root.refresh_from_db()
    assert root.parent_id is None and not CatalogChange.objects.exists()


def test_only_confirmed_deletion_removes_an_empty_category(client, manager):
    empty = Category.objects.create(name="Wash")
    path = url("manage_state", "category", empty.pk, "delete")
    assert client.post(path, {"token": token(client, path)}).status_code in (200, 409)
    assert Category.objects.filter(pk=empty.pk).exists()
    assert confirmed(client, path).status_code == 302
    assert not Category.objects.filter(pk=empty.pk).exists()
    event = CatalogChange.objects.get(action="delete", object_id=empty.pk)
    assert event.before["name"] == empty.name
    assert event.paints_moved == event.children_moved == 0


@pytest.mark.parametrize("invalid", ["blank", "self", "child", "descendant"])
def test_nonempty_category_requires_a_replacement_outside_its_subtree(
    client, manager, paint, invalid
):
    child = Category.objects.create(name="Warm shades", parent=paint.category)
    leaf = Category.objects.create(name="Ochre", parent=child)
    path = url("manage_state", "category", paint.category_id, "delete")
    target = {"blank": "", "self": paint.category_id, "child": child.pk, "descendant": leaf.pk}[
        invalid
    ]
    assert confirmed(client, path, replacement=target).status_code in (200, 409)
    assert Category.objects.filter(pk=paint.category_id).exists()
    child.refresh_from_db()
    assert child.parent_id == paint.category_id
    assert not CatalogChange.objects.exists()


def test_reassign_all_direct_links_without_flattening_subtree_or_changing_private_text(
    client, manager, paint, personal
):
    old = paint.category
    child = Category.objects.create(name="Opaque", parent=old)
    leaf = Category.objects.create(name="Iridescent", parent=child)
    target = Category.objects.create(name="Acrylics")
    draft = Paint.objects.create(name="Unreleased", brand=paint.brand, category=old, source="Box")
    unrelated = Paint.objects.create(
        name="Silver", brand=paint.brand, category=leaf, source="Bottle"
    )
    path = url("manage_state", "category", old.pk, "delete")
    assert confirmed(client, path, replacement=target.pk).status_code == 302
    assert not Category.objects.filter(pk=old.pk).exists()
    for product in (paint, draft):
        product.refresh_from_db()
        assert product.category_id == target.pk
    child.refresh_from_db()
    leaf.refresh_from_db()
    unrelated.refresh_from_db()
    assert child.parent_id == target.pk
    assert leaf.parent_id == child.pk and unrelated.category_id == leaf.pk
    personal.refresh_from_db()
    assert personal.category == old.name and personal.shared_paint_id == paint.pk
    event = CatalogChange.objects.get(kind="category", object_id=old.pk, action="delete")
    assert event.actor_id == manager.pk and event.replacement_name == target.name
    assert event.paints_moved == 2 and event.children_moved == 1
    page = client.get(url("manage_history"))
    assert page.status_code == 200
    html = page.content.decode()
    assert old.name in html and target.name in html
    assert personal.notes not in html and personal.owner.email not in html
    reader = Client()
    reader.force_login(personal.owner)
    assert reader.get(url("manage_history")).status_code == 403


def test_stale_edit_after_archive_and_restore_cannot_replace_the_latest_version(
    client, manager, paint
):
    item = paint.brand
    edit = url("manage_edit", "brand", item.pk)
    original = token(client, edit)
    for action in ("archive", "restore"):
        assert confirmed(client, url("manage_state", "brand", item.pk, action)).status_code == 302
    assert client.post(edit, {"token": original, "name": "Old tab"}).status_code == 409
    item.refresh_from_db()
    assert item.name == "Dawn Workshop" and not item.is_archived
    assert CatalogChange.objects.count() == 2


def test_confirmations_are_bound_to_operation_record_and_manager(client, manager, paint):
    brand = paint.brand
    other = Brand.objects.create(name="Nightfall")
    archive = url("manage_state", "brand", brand.pk, "archive")
    edit = url("manage_edit", "brand", brand.pk)
    second = url("manage_state", "brand", other.pk, "archive")
    for path in (edit, second):
        assert (
            client.post(archive, {"token": token(client, path), "confirm": "on"}).status_code == 409
        )
    user = make_painter("SecondManager")
    user.is_staff = True
    user.save(update_fields=["is_staff"])
    user.user_permissions.add(grant())
    browser = Client()
    sign_in(browser, user)
    assert (
        browser.post(archive, {"token": token(client, archive), "confirm": "on"}).status_code == 409
    )
    assert (
        client.post(archive, {"token": token(client, archive), "confirm": "no"}).status_code == 200
    )
    assert not Brand.objects.filter(is_archived=True).exists()
    assert not CatalogChange.objects.exists()


def test_deletion_rechecks_membership_even_when_paint_count_is_unchanged(client, manager, paint):
    old = paint.category
    dest = Category.objects.create(name="Weathering")
    path = url("manage_state", "category", old.pk, "delete")
    original = token(client, path)
    paint.category = dest
    paint.save()
    replacement = Paint.objects.create(name="Ink", category=old, brand=paint.brand, source="Box")
    data = {"token": original, "replacement": dest.pk, "confirm": "on"}
    assert client.post(path, data).status_code == 409
    replacement.refresh_from_db()
    assert replacement.category_id == old.pk and not CatalogChange.objects.exists()


def test_conflicting_subcategory_names_leave_all_records_in_place(client, manager, paint):
    old = paint.category
    child = Category.objects.create(name="Dark", name_fr="Sombre", parent=old)
    target = Category.objects.create(name="Shades")
    Category.objects.create(name="Deep", name_fr="sombre", parent=target)
    path = url("manage_state", "category", old.pk, "delete")
    assert confirmed(client, path, replacement=target.pk).status_code == 409
    paint.refresh_from_db()
    child.refresh_from_db()
    assert paint.category_id == child.parent_id == old.pk
    assert not CatalogChange.objects.exists()


def test_history_failure_rolls_back_deletion_and_all_reassignments(client, manager, paint):
    old = paint.category
    child = Category.objects.create(name="Filters", parent=old)
    dest = Category.objects.create(name="Inks")
    path = url("manage_state", "category", old.pk, "delete")
    data = {"token": token(client, path), "confirm": "on", "replacement": dest.pk}
    with (
        patch.object(
            CatalogChange.objects, "create", side_effect=RuntimeError("History unavailable")
        ),
        pytest.raises(RuntimeError, match="History unavailable"),
    ):
        client.post(path, data)
    assert Category.objects.filter(pk=old.pk).exists()
    paint.refresh_from_db()
    child.refresh_from_db()
    assert paint.category_id == child.parent_id == old.pk
    assert not CatalogChange.objects.exists()


def test_archived_record_cannot_be_duplicated_or_used_for_a_new_range(client, manager, paint):
    brand = paint.brand
    assert confirmed(client, url("manage_state", "brand", brand.pk, "archive")).status_code == 302
    assert client.post(url("manage_new", "brand"), {"name": brand.name.upper()}).status_code == 409
    data = {"name": "New range", "brand": brand.pk}
    assert client.post(url("manage_new", "range"), data).status_code == 200
    assert PaintRange.objects.count() == Brand.objects.count() == CatalogChange.objects.count() == 1


def test_restoring_a_range_does_not_override_an_archived_brand(client, manager, paint):
    for kind, pk, action in (
        ("range", paint.paint_range_id, "archive"),
        ("brand", paint.brand_id, "archive"),
        ("range", paint.paint_range_id, "restore"),
    ):
        assert confirmed(client, url("manage_state", kind, pk, action)).status_code == 302
        assert not Paint.objects.published().exists()
    assert (
        confirmed(client, url("manage_state", "brand", paint.brand_id, "restore")).status_code
        == 302
    )
    assert Paint.objects.published().get() == paint


def test_free_range_can_change_brands_and_old_relationship_is_logged(client, manager, paint):
    unused = PaintRange.objects.create(name="Glitter", brand=paint.brand)
    new = Brand.objects.create(name="Lunar")
    path = url("manage_edit", "range", unused.pk)
    data = {"name": unused.name, "brand": new.pk, "token": token(client, path)}
    assert client.post(path, data).status_code == 302
    unused.refresh_from_db()
    assert unused.brand == new
    change = CatalogChange.objects.get()
    assert change.before["brand_id"] == paint.brand.pk
    assert change.after["brand_id"] == new.pk


@pytest.mark.parametrize(
    "kind,action",
    [
        ("brand", "delete"),
        ("range", "delete"),
        ("category", "archive"),
        ("category", "restore"),
        ("paint", "archive"),
        ("private", "delete"),
        ("brand", "update"),
    ],
)
def test_unavailable_operations_return_404_instead_of_mutating_records(
    client, manager, paint, kind, action
):
    path = url("manage_state", kind, paint.brand_id, action)
    assert client.get(path).status_code == 404
    assert client.post(path, {"confirm": "on"}).status_code == 404
    assert not CatalogChange.objects.exists()


def test_changed_destination_requires_fresh_confirmation(client, manager, paint):
    destination = Category.objects.create(name="Bottled")
    path = url("manage_state", "category", paint.category_id, "delete")
    data = {"token": token(client, path), "confirm": "on", "replacement": destination.pk}
    destination.name = "Renamed"
    destination.save()
    result = client.post(path, data)
    assert result.status_code == 409 and result.context["reload_required"]
    assert Paint.objects.get().category_id == paint.category_id
    assert not CatalogChange.objects.exists()


def test_correctable_duplicate_keeps_an_editable_form(client, manager, paint):
    other = Brand.objects.create(name="Precious Metals")
    path = url("manage_edit", "brand", other.pk)
    data = {"name": paint.brand.name, "token": token(client, path)}
    result = client.post(path, data)
    assert result.status_code == 409 and not result.context["reload_required"]
    assert result.context["form"]["name"].value() == data["name"]
    assert client.post(path, dict(data, name="New Metals")).status_code == 302
    other.refresh_from_db()
    assert other.name == "New Metals"
