"""EX-003, EX-014, EX-020, EX-028: inventory invariants outside the HTTP layer."""

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from apps.accounts.test_account_lifecycle import make_painter

from . import test_pages as fixtures
from .models import Inventory, StockEvent, StockLine

pytestmark = pytest.mark.django_db

# Share the records used by the browser journeys without requesting a signed-in client.
owner = fixtures.owner
inventory = fixtures.inventory
paint = fixtures.paint
personal = fixtures.personal
line = fixtures.line


def reject_update(record, **changes):
    """Go straight to SQL, bypassing forms, save() and full_clean()."""
    with pytest.raises(IntegrityError), transaction.atomic():
        type(record).objects.filter(pk=record.pk).update(**changes)


def test_one_active_inventory_per_owner(inventory):
    second = Inventory.objects.create(owner=inventory.owner, name="Travel case")
    other = make_painter("SeparateShelf")
    Inventory.objects.create(owner=other, name="Travel case", is_active=True)
    reject_update(second, is_active=True)
    assert Inventory.objects.get(owner=inventory.owner, is_active=True) == inventory


def test_inventory_must_have_a_name_valid_settings_and_consistent_status(inventory):
    reject_update(inventory, is_archived=True)
    reject_update(inventory, name="   ")
    reject_update(inventory, revision=0)
    reject_update(inventory, threshold=-1)


def test_stock_line_requires_exactly_one_source_even_when_removed(line, personal):
    reject_update(line, paint=None)
    reject_update(line, private_paint=personal)
    reject_update(line, paint=None, is_removed=True)
    reject_update(line, private_paint=personal, is_removed=True)


def test_stock_line_rejects_negative_counts_invalid_revisions_and_unsupported_modes(line):
    reject_update(line, quantity=-1)
    reject_update(line, threshold=-1)
    reject_update(line, revision=0)
    reject_update(line, mode="unknown")


@pytest.mark.parametrize("private", [False, True])
def test_one_current_line_per_reference_per_inventory(inventory, paint, personal, private):
    source = {"private_paint": personal} if private else {"paint": paint}
    original = StockLine.objects.create(inventory=inventory, quantity=0, **source)
    other = Inventory.objects.create(owner=inventory.owner, name="Travel case")
    StockLine.objects.create(inventory=other, **source)
    with pytest.raises(IntegrityError), transaction.atomic():
        StockLine.objects.create(inventory=inventory, **source)
    original.is_removed = True
    original.save(update_fields=["is_removed"])
    replacement = StockLine.objects.create(inventory=inventory, **source)
    reject_update(original, is_removed=False)
    assert inventory.lines.get(is_removed=False) == replacement


def test_private_paint_must_belong_to_inventory_owner(inventory, personal):
    candidate = StockLine(inventory=inventory, private_paint=personal)
    candidate.full_clean()
    candidate.inventory = Inventory.objects.create(owner=make_painter("Visitor"), name="Desk")
    with pytest.raises(ValidationError):
        candidate.full_clean()
    with pytest.raises(ValidationError):
        candidate.save()


def test_zero_threshold_overrides_inheritance_and_zero_stock_is_low(line):
    assert line.threshold is None and line.effective_threshold == 1
    assert line.quantity == 1 and line.is_low
    line.threshold = 0
    assert line.effective_threshold == 0 and not line.is_low
    line.quantity = 0
    assert line.is_low


def test_inventory_events_cannot_contain_stock_line_or_quantity_data(line):
    event = StockEvent.objects.create(
        inventory=line.inventory, name=line.inventory.name, action="create"
    )
    reject_update(event, line=line)
    reject_update(event, before_quantity=0)
    reject_update(event, after_quantity=0)
    reject_update(event, action="unknown")


def test_line_events_distinguish_zero_and_missing_quantities(line):
    fields = {"inventory": line.inventory, "line": line, "name": line.product.name}
    added = StockEvent.objects.create(**fields, action="add", after_quantity=0)
    reject_update(added, before_quantity=0)
    reject_update(added, after_quantity=None)
    updated = StockEvent.objects.create(
        **fields, action="update", before_quantity=0, after_quantity=1
    )
    reject_update(updated, before_quantity=None)
    reject_update(updated, after_quantity=None)
    removed = StockEvent.objects.create(**fields, action="remove", before_quantity=1)
    reject_update(removed, after_quantity=0)
    reject_update(removed, before_quantity=None)
    for event in (added, updated, removed):
        reject_update(event, line=None)


def test_history_protects_the_line_and_original_product_after_removal(line):
    line.is_removed = True
    line.save(update_fields=["is_removed"])
    StockEvent.objects.create(
        inventory=line.inventory,
        line=line,
        name=line.product.name,
        action="remove",
        before_quantity=line.quantity,
    )
    for record in (line, line.paint, line.inventory):
        with pytest.raises(ProtectedError):
            record.delete()
