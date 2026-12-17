"""Private counts, active catalogue indicators and changes across multiple tabs."""

from unittest.mock import patch
from urllib.parse import urlsplit

import pytest
from django.db import IntegrityError
from django.test import Client
from django.urls import reverse

from apps.accounts.test_account_lifecycle import make_painter
from apps.catalog import test_paint_merges as merges
from apps.catalog.models import Paint

from . import selectors
from . import test_pages as pages
from .forms import MAX_COUNT
from .models import Inventory, StockEvent, StockLine
from .test_pages import add, hidden, url

pytestmark = pytest.mark.django_db

owner = pages.owner
member = pages.member
inventory = pages.inventory
line = pages.line
paint = pages.paint
personal = pages.personal
pair = merges.pair


@pytest.mark.parametrize(
    "value",
    [
        "",
        "-1",
        "1.5",
        "2.0",
        "1,5",
        "1e3",
        "0x2",
        "NaN",
        "True",
        "1 2",
        str(MAX_COUNT + 1),
        "9" * 200,
    ],
)
def test_invalid_pot_counts_are_not_rounded_or_saved(client, member, inventory, paint, value):
    reply = client.post(
        url("add", "shared", paint.pk),
        {"quantity": value, "inventory_id": inventory.pk, "revision": inventory.revision},
    )
    assert reply.status_code == 200 and "quantity" in reply.context["form"].errors
    assert not StockLine.objects.exists() and not StockEvent.objects.exists()


def test_maximum_and_invalid_deltas_do_not_change_stock(client, member, inventory, paint):
    add(client, paint, MAX_COUNT)
    line = StockLine.objects.get()
    for delta in ("1", "2", "-2", "0", "1.0", "bogus"):
        assert (
            client.post(
                url("adjust", line.pk), {"revision": line.revision, "delta": delta}
            ).status_code
            == 409
        )
    line.refresh_from_db()
    assert line.quantity == MAX_COUNT and list(line.events.values_list("action", flat=True)) == [
        "add"
    ]


@pytest.mark.parametrize("kind", ["private", "shared"])
def test_first_paint_can_be_added_without_losing_the_detail_page(
    client, member, paint, personal, kind
):
    product = personal if kind == "private" else paint
    dest = url("add", kind, product.pk)
    start = client.get(dest)
    assert start.status_code == 302 and urlsplit(start.url).path == url("create")
    page = client.post(start.url, {"name": "My desk", "threshold": 1})
    assert page.status_code == 302 and urlsplit(page.url).path == dest
    data = hidden(client.get(page.url), "inventory_id", "revision")
    assert client.post(dest, dict(data, quantity=2)).status_code == 302
    assert StockLine.objects.get().product == product


def test_a_stale_add_or_archive_cannot_change_a_newer_inventory(client, member, inventory, paint):
    path = url("add", "shared", paint.pk)
    values = hidden(client.get(path), "inventory_id", "revision")
    stale = hidden(client.get(url("archive", inventory.pk)), "revision")
    assert client.post(path, dict(values, quantity=2)).status_code == 302
    assert client.post(path, dict(values, quantity=10)).status_code == 409
    assert client.post(url("archive", inventory.pk), dict(stale, confirm="on")).status_code == 409
    inventory.refresh_from_db()
    assert inventory.is_active and inventory.lines.get().quantity == 2


def test_forms_cannot_write_into_another_selected_inventory(client, member, inventory, personal):
    path = url("add", "private", personal.pk)
    old = hidden(client.get(path), "inventory_id", "revision")
    assert client.post(url("create"), {"name": "Club", "threshold": 1}).status_code == 302
    assert client.post(path, dict(old, quantity=3)).status_code == 409
    assert not StockLine.objects.exists()
    assert Inventory.objects.get(is_active=True).name == "Club"


def test_removing_and_readding_starts_a_new_record_with_separate_history(
    client, member, inventory, paint
):
    add(client, paint, 2, location="Case", notes="Old")
    first = StockLine.objects.get()
    assert (
        client.post(url("remove", first.pk), {"confirm": "false", "revision": 1}).status_code == 200
    )
    assert client.post(url("remove", first.pk), {"confirm": "on", "revision": 1}).status_code == 302
    assert client.get(url("line_edit", first.pk)).status_code == 404
    add(client, paint, 0)
    current = inventory.lines.get(is_removed=False)
    assert current.pk != first.pk and not current.notes and not current.location
    assert list(
        inventory.events.order_by("pk").values_list("action", "before_quantity", "after_quantity")
    ) == [("add", None, 2), ("remove", 2, None), ("add", None, 0)]


def test_rollback_of_change_if_history_fails(client, member, line):
    with (
        patch.object(StockEvent.objects, "create", side_effect=IntegrityError),
        pytest.raises(IntegrityError),
    ):
        client.post(url("adjust", line.pk), {"revision": 1, "delta": "1"})
    line.refresh_from_db()
    assert line.quantity == line.revision == line.inventory.revision == 1
    assert not line.events.exists()


def test_changing_the_default_recalculates_only_inherited_thresholds(
    client, member, inventory, paint, personal
):
    add(client, paint, 2)
    add(client, personal, 1, threshold="0")
    assert client.get(url("index")).context["low_count"] == 0
    inventory.refresh_from_db()
    assert (
        client.post(
            url("edit", inventory.pk),
            {"revision": inventory.revision, "name": "New", "threshold": 2},
        ).status_code
        == 302
    )
    reply = client.get(url("index"), {"state": "low"})
    assert reply.context["low_count"] == 1
    assert [entry.paint for entry in reply.context["page_obj"]] == [paint]
    assert reply.context["total_quantity"] == 3


def test_archiving_active_selects_another_and_restoring_switches_back(
    client, member, inventory, line
):
    old = Inventory.objects.create(owner=member, name="Old")
    assert (
        client.post(url("archive", inventory.pk), {"confirm": "on", "revision": 1}).status_code
        == 302
    )
    assert selectors.current_inventory(member) == old
    assert client.get(url("index")).context["total_quantity"] == 0
    inventory.refresh_from_db()
    assert (
        client.post(
            url("restore", inventory.pk), {"confirm": "on", "revision": inventory.revision}
        ).status_code
        == 302
    )
    assert selectors.current_inventory(member) == inventory
    assert list(client.get(url("index")).context["page_obj"]) == [line]


def test_catalogue_distinguishes_absent_zero_and_positive_stock_by_owner(
    client, member, inventory, paint
):
    path = reverse("catalog:detail", args=[paint.pk])

    def counts():
        item = client.get(path).context["paint"]
        return item.inventory_quantity, item.direct_quantity

    other = Inventory.objects.create(
        owner=make_painter("OtherPainter"), name="Other", is_active=True
    )
    StockLine.objects.create(inventory=other, paint=paint, quantity=45)
    assert counts() == (None, None)
    add(client, paint, 0)
    assert counts() == (0, 0)
    line = inventory.lines.get()
    assert client.post(url("adjust", line.pk), {"revision": 1, "delta": "1"}).status_code == 302
    assert counts() == (1, 1)
    [card] = list(client.get(reverse("catalog:index")).context["page_obj"])
    assert card.inventory_quantity == 1
    assert client.post(url("remove", line.pk), {"confirm": "on", "revision": 2}).status_code == 302
    assert counts() == (None, None)


def test_real_catalogue_merge_keeps_original_lines_and_sums_links_once(
    client, member, inventory, pair
):
    keep, other = pair
    private = merges.link(member, other)
    add(client, keep, 3, location="Desk")
    add(client, other, 2, location="Box")
    add(client, private, 4, notes="Private mix")
    moderator = Client()
    merges.reviewer(moderator, "PaintReviewer")
    path, fields = merges.prepare(moderator, keep, other)
    assert moderator.post(path, fields).status_code == 302
    detail = reverse("catalog:detail", args=[keep.pk])
    assert moderator.get(detail).context["current_inventory"] is None
    response = client.get(detail)
    total = response.context["paint"]
    assert (total.inventory_quantity, total.direct_quantity) == (9, 3)
    assert "Private mix" not in response.content.decode()
    assert inventory.lines.get(paint=other).location == "Box"
    assert inventory.lines.get(private_paint=private).notes == "Private mix"
    assert all(row.is_available for row in client.get(url("index")).context["page_obj"])
    private_page = client.get(reverse("catalog:private_detail", args=[private.pk]))
    assert private_page.context["item"].inventory_quantity == 4
    assert client.get(url("index")).context["total_quantity"] == 9


def test_hiding_a_paint_does_not_destroy_existing_stock(client, member, line):
    Paint.objects.filter(pk=line.paint_id).update(status="archived")
    [entry] = list(client.get(url("index")).context["page_obj"])
    assert entry == line and not entry.is_available
    assert client.post(url("adjust", line.pk), {"delta": "1", "revision": 1}).status_code == 302
    line.refresh_from_db()
    assert line.quantity == 2 and line.paint.status == "archived"


def test_stock_badges_are_batched(owner, inventory, paint, django_assert_num_queries):
    products = [merges.make_paint(paint.brand, paint.category, "Teal", str(i)) for i in range(12)]
    StockLine.objects.bulk_create(
        [StockLine(inventory=inventory, paint=item, quantity=i) for i, item in enumerate(products)]
    )
    with django_assert_num_queries(2):
        selectors.attach_stock(owner, products)
    assert [item.inventory_quantity for item in products] == list(range(12))
