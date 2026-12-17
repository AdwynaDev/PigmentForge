"""EX-003, EX-014, EX-020, EX-028, EX-099: owner journeys through inventory pages."""

from urllib.parse import parse_qs, urljoin, urlsplit

import pytest
from django.test import Client
from django.urls import reverse

from apps.accounts.preference_models import AccountPreferences
from apps.accounts.test_account_accessibility import Page
from apps.accounts.test_account_administration import sign_in
from apps.accounts.test_account_lifecycle import make_painter
from apps.catalog.models import Brand, Category, Paint, PrivatePaint

from .models import Inventory, StockEvent, StockLine

pytestmark = pytest.mark.django_db


def url(name, *args):
    return reverse("inventory:" + name, args=args)


def links(page):
    assert page.status_code == 200
    return [
        urlsplit(urljoin(page.wsgi_request.path, attrs["href"]))
        for tag, attrs in Page(page.content.decode()).elements
        if tag == "a" and attrs.get("href")
    ]


def hidden(page, *names):
    assert page.status_code == 200
    fields = {
        attrs["name"]: attrs.get("value")
        for tag, attrs in Page(page.content.decode()).elements
        if tag == "input" and attrs.get("type") == "hidden" and attrs.get("name")
    }
    assert fields["csrfmiddlewaretoken"]
    return {name: fields[name] for name in names}


def add(client, product, quantity, **fields):
    kind = "private" if isinstance(product, PrivatePaint) else "shared"
    path = url("add", kind, product.pk)
    data = hidden(client.get(path), "inventory_id", "revision")
    assert client.post(path, {**data, "quantity": quantity, **fields}).status_code == 302


@pytest.fixture
def owner():
    return make_painter("StudioOwner")


@pytest.fixture
def member(client, owner):
    client.force_login(owner)
    return owner


@pytest.fixture
def inventory(owner):
    return Inventory.objects.create(owner=owner, name="Workshop shelf", is_active=True)


@pytest.fixture
def paint():
    return Paint.objects.create(
        name="Winter Sky",
        brand=Brand.objects.create(name="Horizon"),
        category=Category.objects.create(name="Glazes"),
        reference="W-401",
        source="Box label",
        status=Paint.Status.PUBLISHED,
    )


@pytest.fixture
def personal(owner):
    return PrivatePaint.objects.create(
        owner=owner,
        name="Private Indigo",
        brand="Secret Atelier",
        category="Ink",
        reference="I-700",
        notes="My private recipe",
        source="Bottle",
        status="rejected",
    )


@pytest.fixture
def line(inventory, paint):
    return StockLine.objects.create(
        inventory=inventory,
        paint=paint,
        quantity=1,
        location="Drawer 4",
        notes="For my diorama",
    )


def test_guest_cannot_read_or_change_inventory(client, inventory, line, personal):
    for path in (
        url("index"),
        url("list"),
        url("history"),
        url("create"),
        url("edit", inventory.pk),
        url("archive", inventory.pk),
        url("restore", inventory.pk),
        url("add", "shared", line.paint_id),
        url("add", "private", personal.pk),
        url("line_edit", line.pk),
        url("remove", line.pk),
    ):
        page = client.get(path)
        assert page.status_code == 302 and urlsplit(page.url).path == reverse("accounts:login")
    for path in (url("activate", inventory.pk), url("adjust", line.pk), url("create")):
        response = client.post(path, {"revision": 1, "delta": 1, "name": "Forged"})
        assert response.status_code == 302 and urlsplit(response.url).path == reverse(
            "accounts:login"
        )
    assert Inventory.objects.count() == 1 and StockLine.objects.get().quantity == 1


@pytest.mark.parametrize("staff", [False, True])
def test_foreign_inventory_and_stock_are_hidden_even_from_staff(
    client, member, inventory, personal, staff
):
    add(client, personal, 7, notes="For my diorama")
    line = StockLine.objects.get()
    archived = Inventory.objects.create(owner=member, name="Old stock", is_archived=True)
    visitor = make_painter("OtherStudio")
    Inventory.objects.create(owner=visitor, name="Own desk", is_active=True)
    other = Client()
    if staff:
        visitor.is_staff = visitor.is_superuser = True
        visitor.save(update_fields=["is_staff", "is_superuser"])
        sign_in(other, visitor)
    else:
        other.force_login(visitor)

    for page in (
        other.get(url("index")),
        other.get(url("list")),
        other.get(url("list"), {"archived": 1}),
        other.get(url("history")),
    ):
        assert page.status_code == 200
        html = page.content.decode()
        for value in (inventory.name, archived.name, personal.name, line.notes, str(line.pk)):
            assert value not in html
    forged = {
        "name": "Changed",
        "threshold": 0,
        "inventory_id": inventory.pk,
        "quantity": 0,
        "confirm": "on",
        "revision": line.revision,
    }
    for path in (
        url("edit", inventory.pk),
        url("archive", inventory.pk),
        url("restore", archived.pk),
        url("add", "private", personal.pk),
        url("line_edit", line.pk),
        url("remove", line.pk),
    ):
        assert other.get(path).status_code == 404
        assert other.post(path, forged).status_code == 404
    assert other.post(url("activate", inventory.pk), forged).status_code == 404
    assert other.post(url("adjust", line.pk), dict(forged, delta="-1")).status_code == 404
    assert list(client.get(url("index")).context["page_obj"]) == [line]
    assert StockLine.objects.get().quantity == 7


def test_read_only_methods_and_csrf_protect_the_stock(client, member, inventory, line):
    for path in (url("index"), url("history"), url("list")):
        response = client.get(path)
        assert response.status_code == 200 and "no-store" in response["Cache-Control"]
        assert client.post(path).status_code == 405
    assert client.get(url("activate", inventory.pk)).status_code == 405
    assert client.get(url("adjust", line.pk)).status_code == 405
    secure = Client(enforce_csrf_checks=True)
    secure.cookies = client.cookies.copy()
    for path, data in (
        (url("create"), {"name": "Forged", "threshold": 1}),
        (url("archive", inventory.pk), {"confirm": "on", "revision": inventory.revision}),
        (url("remove", line.pk), {"confirm": "on", "revision": line.revision}),
        (url("adjust", line.pk), {"delta": "1", "revision": line.revision}),
    ):
        assert secure.post(path, data).status_code == 403
    assert Inventory.objects.count() == 1 and StockLine.objects.get().quantity == 1
    assert not StockEvent.objects.exists()
    data = hidden(secure.get(url("remove", line.pk)), "csrfmiddlewaretoken", "revision")
    assert secure.post(url("remove", line.pk), dict(data, confirm="on")).status_code == 302
    assert StockLine.objects.get().is_removed


def test_create_edit_and_find_own_inventory_after_signing_in_again(client, member, paint):
    AccountPreferences.objects.update_or_create(user=member, defaults={"language": "fr"})
    dashboard = client.get(reverse("accounts:dashboard"), HTTP_ACCEPT_LANGUAGE="en")
    assert url("index") in [link.path for link in links(dashboard)]
    assert "Inventaire" in dashboard.content.decode()
    redirect = client.get(url("add", "shared", paint.pk))
    assert redirect.status_code == 302 and urlsplit(redirect.url).path == url("create")
    assert client.post(url("create"), {"name": "  ", "threshold": 1}).status_code == 200
    assert not Inventory.objects.exists()

    stranger = make_painter("AnotherOwner")
    data = {
        "name": "Brush desk",
        "description": "Living room",
        "threshold": 2,
        "owner": stranger.pk,
        "is_archived": "on",
    }
    assert client.post(url("create"), data).status_code == 302
    current = Inventory.objects.get()
    assert current.owner == member and current.is_active and not current.is_archived
    assert current.description == "Living room" and current.threshold == 2
    index = client.get(url("index"))
    assert index.context["current"] == current and not list(index.context["page_obj"])
    assert index.context["total_quantity"] == index.context["line_count"] == 0
    edit = url("edit", current.pk)
    data = hidden(client.get(edit), "revision")
    data.update(name="Main desk", description="Upstairs", threshold=3)
    assert client.post(edit, data).status_code == 302
    add(client, paint, 3, location="Tools")
    client.logout()
    client.force_login(member)
    stock = client.get(url("index"))
    loaded = stock.context["current"]
    assert loaded.pk == current.pk and loaded.name == "Main desk"
    assert loaded.description == "Upstairs" and loaded.threshold == 3
    [stored] = list(stock.context["page_obj"])
    assert stored.quantity == stored.effective_threshold == 3 and stored.location == "Tools"
    assert "Stock faible" in stock.content.decode()


def test_add_shared_and_declined_private_paints_and_edit_only_stock(
    client, member, inventory, paint, personal
):
    for route, product, kind in (
        ("detail", paint, "shared"),
        ("private_detail", personal, "private"),
    ):
        detail = client.get(reverse("catalog:" + route, args=[product.pk]))
        assert url("add", kind, product.pk) in [link.path for link in links(detail)]
    add(client, paint, 4, location="Desk", notes="Reserve", threshold="")
    add(client, personal, 2, threshold=2)
    shared = StockLine.objects.get(paint=paint)
    private = StockLine.objects.get(private_paint=personal)
    assert shared.inventory == private.inventory == inventory
    assert shared.threshold is None and shared.quantity == 4 and shared.notes == "Reserve"
    index = client.get(url("index"))
    assert index.context["line_count"] == 2 and index.context["total_quantity"] == 6
    assert index.context["low_count"] == 1
    assert list(client.get(url("index"), {"state": "low"}).context["page_obj"]) == [private]
    assert list(client.get(url("index"), {"q": "w-40"}).context["page_obj"]) == [shared]
    history = client.get(url("history")).content.decode()
    assert paint.name in history and personal.name in history

    again = client.get(url("add", "shared", paint.pk))
    edit = url("line_edit", shared.pk)
    assert again.status_code == 302 and urlsplit(again.url).path == edit
    fields = hidden(client.get(edit), "inventory_id", "revision")
    assert fields == {"inventory_id": str(inventory.pk), "revision": str(shared.revision)}
    fields.update(quantity=3, location="Shelf", notes="New note", threshold=4)
    assert client.post(edit, fields).status_code == 302
    shared.refresh_from_db()
    assert shared.quantity == 3 and shared.location == "Shelf" and shared.threshold == 4
    assert shared.notes == "New note" and StockLine.objects.count() == 2
    paint.refresh_from_db()
    personal.refresh_from_db()
    assert paint.status == "published" and paint.name == "Winter Sky"
    assert personal.notes == "My private recipe" and personal.status == "rejected"


@pytest.mark.parametrize("state", ["draft", "archived", "hidden_brand"])
def test_hidden_shared_paints_cannot_be_added(client, member, inventory, paint, state):
    if state == "hidden_brand":
        paint.brand.is_archived = True
        paint.brand.save(update_fields=["is_archived"])
    else:
        paint.status = state
        paint.save(update_fields=["status"])
    path = url("add", "shared", paint.pk)
    assert client.get(path).status_code == 404
    data = {"inventory_id": inventory.pk, "revision": inventory.revision, "quantity": 2}
    assert client.post(path, data).status_code == 404
    assert not StockLine.objects.exists()


def test_switching_active_inventory_keeps_the_same_reference_independent(
    client, member, inventory, line
):
    assert client.post(url("create"), {"name": "Workshop bag", "threshold": 1}).status_code == 302
    second = Inventory.objects.get(is_active=True)
    assert second.pk != inventory.pk
    assert not list(client.get(url("index")).context["page_obj"])
    assert client.get(url("line_edit", line.pk)).status_code == 404
    assert (
        client.post(url("adjust", line.pk), {"revision": line.revision, "delta": "1"}).status_code
        == 404
    )
    add(client, line.paint, 9)
    inventory.refresh_from_db()
    assert not inventory.is_active
    assert (
        client.post(url("activate", inventory.pk), {"revision": inventory.revision}).status_code
        == 302
    )
    page = client.get(url("index"))
    assert page.context["current"] == inventory and list(page.context["page_obj"]) == [line]
    assert page.context["total_quantity"] == 1
    assert StockLine.objects.get(inventory=second).quantity == 9


def test_adjustment_to_zero_is_reversible_and_cannot_be_replayed(client, member, line):
    path = url("adjust", line.pk)
    decrease = {"delta": "-1", "revision": line.revision}
    assert client.post(path, decrease).status_code == 302
    assert client.post(path, decrease).status_code == 409
    line.refresh_from_db()
    assert line.quantity == 0 and not line.is_removed
    zero = client.get(url("index"), {"state": "zero"})
    assert list(zero.context["page_obj"]) == [line]
    assert [
        attrs["value"]
        for tag, attrs in Page(zero.content.decode()).elements
        if tag == "input" and attrs.get("name") == "delta"
    ] == ["1"]
    assert client.post(path, {"delta": "-1", "revision": line.revision}).status_code == 409
    assert client.post(path, {"delta": "1", "revision": line.revision}).status_code == 302
    line.refresh_from_db()
    assert line.quantity == 1 and StockLine.objects.count() == 1
    assert not list(client.get(url("index"), {"state": "zero"}).context["page_obj"])


def test_archive_restore_and_remove_are_confirmed_and_preserve_history(
    client, member, inventory, line
):
    for action, target in (("archive", inventory), ("restore", inventory), ("remove", line)):
        path = url(action, target.pk)
        data = hidden(client.get(path), "revision")
        assert client.post(path, data).status_code == 200
        target.refresh_from_db()
        if action == "remove":
            assert not target.is_removed
        else:
            assert target.is_archived == (action == "restore")
        assert client.post(path, dict(data, confirm="on")).status_code == 302
        target.refresh_from_db()
        if action == "archive":
            assert target.is_archived and not target.is_active
            assert inventory.name not in client.get(url("list")).content.decode()
            assert inventory.name in client.get(url("list"), {"archived": 1}).content.decode()
            assert client.get(url("line_edit", line.pk)).status_code == 404
        elif action == "restore":
            assert target.is_active and not target.is_archived
            assert list(client.get(url("index")).context["page_obj"]) == [line]
    assert line.is_removed and not list(client.get(url("index")).context["page_obj"])
    assert StockEvent.objects.filter(line=line).exists()
    assert line.paint.name in client.get(url("history")).content.decode()
    assert Paint.objects.filter(pk=line.paint_id).exists()


def test_stock_pagination_preserves_active_search_and_state(client, member, inventory, paint):
    items = Paint.objects.bulk_create(
        [
            Paint(
                name=f"Lagoon {n:02}",
                brand=paint.brand,
                category=paint.category,
                source="Bottle",
                status=Paint.Status.PUBLISHED,
            )
            for n in range(27)
        ]
    )
    StockLine.objects.bulk_create(
        [
            StockLine(inventory=inventory, paint=item, quantity=int(n == 26))
            for n, item in enumerate(items)
        ]
    )
    StockLine.objects.create(inventory=inventory, paint=paint, quantity=0)
    query = {"q": "lagoon", "state": "zero", "size": "25"}
    page = client.get(url("index"), query)
    first = list(page.context["page_obj"])
    assert len(first) == 25
    second = next(link for link in links(page) if parse_qs(link.query).get("page") == ["2"])
    assert parse_qs(second.query) == {key: [value] for key, value in dict(query, page="2").items()}
    [last] = list(client.get(second.geturl()).context["page_obj"])
    assert {row.paint_id for row in first + [last]} == {item.pk for item in items[:26]}
