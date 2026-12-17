"""Serialize stock changes per owner. The history entry commits with the change."""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext as _

from apps.accounts.reauthentication import has_valid_registered_session

from . import selectors
from .forms import MAX_COUNT
from .models import Inventory, StockEvent, StockLine

Action = StockEvent.Action


class Conflict(Exception):
    """The owner must refresh a stock count or selection before proceeding."""


def _owner(request):
    actor = (
        get_user_model()
        .objects.select_for_update()
        .filter(pk=request.user.pk, is_active=True)
        .first()
    )
    if actor is None or not has_valid_registered_session(request):
        raise PermissionDenied
    return actor


def _verify(obj, data):
    if obj.revision != data["revision"]:
        raise Conflict(_("This page is out of date. Check your inventory before trying again."))


def _touch(inventory):
    inventory.revision += 1
    inventory.save()


def _log(inventory, action):
    StockEvent.objects.create(
        inventory=inventory, actor=inventory.owner, name=inventory.name, action=action
    )


def _deselect(actor):
    current = Inventory.objects.select_for_update().filter(owner=actor, is_active=True).first()
    if current:
        current.is_active = False
        _touch(current)


@transaction.atomic
def save_inventory(request, data, pk=None):
    actor = _owner(request)
    if pk:
        item = get_object_or_404(
            Inventory.objects.select_for_update(), owner=actor, pk=pk, is_archived=False
        )
        _verify(item, data)
    else:
        item = Inventory(owner=actor, is_active=True)
    name = data["name"]
    if Inventory.objects.filter(owner=actor, name__iexact=name).exclude(pk=item.pk).exists():
        raise Conflict(
            _(
                "You already have an inventory with this name. Check your archives or choose another name."
            )
        )
    item.name = name
    item.description = data["description"]
    item.threshold = data["threshold"]
    if pk:
        _touch(item)
        _log(item, Action.EDIT)
    else:
        _deselect(actor)
        item.save()
        _log(item, Action.CREATE)
    return item


@transaction.atomic
def change_inventory(request, pk, action, data):
    actor = _owner(request)
    owned = Inventory.objects.select_for_update().filter(owner=actor)
    item = get_object_or_404(owned, pk=pk, is_archived=action == Action.RESTORE)
    _verify(item, data)
    if action == Action.ARCHIVE:
        was_current = item.is_active
        item.is_archived = True
        item.is_active = False
        _touch(item)
        if was_current:
            alternative = owned.filter(is_archived=False).order_by("-updated_at", "pk").first()
            if alternative:
                alternative.is_active = True
                _touch(alternative)
                _log(alternative, Action.ACTIVATE)
    elif action in (Action.RESTORE, Action.ACTIVATE):
        if item.is_active:
            return
        _deselect(actor)
        item.is_active = True
        item.is_archived = False
        _touch(item)
    else:
        raise ValueError("Invalid inventory action")
    _log(item, action)


def _record(line, action, before=None):
    if not line._state.adding:
        line.revision += 1
    line.save()
    _touch(line.inventory)
    StockEvent.objects.create(
        inventory=line.inventory,
        line=line,
        actor=line.inventory.owner,
        name=line.product.name,
        action=action,
        before_quantity=before,
        after_quantity=None if line.is_removed else line.quantity,
    )
    return line


@transaction.atomic
def change_stock(request, data, *, pk=None, kind=None, product_id=None, remove=False):
    actor = _owner(request)
    current = get_object_or_404(
        Inventory.objects.select_for_update(), owner=actor, is_active=True, is_archived=False
    )
    if "inventory_id" in data and current.pk != data["inventory_id"]:
        raise Conflict(
            _("Your active inventory has changed. Check where you want to add this paint.")
        )
    if pk:
        lines = selectors.stock(actor, current).select_for_update(of=("self",))
        line = get_object_or_404(lines, pk=pk)
        _verify(line, data)
        before = line.quantity
        if remove:
            line.is_removed = True
            return _record(line, Action.REMOVE, before)
        if "delta" in data:
            line.quantity += data["delta"]
            if not 0 <= line.quantity <= MAX_COUNT:
                raise Conflict(
                    _("This adjustment would take the quantity outside the allowed range.")
                )
            return _record(line, Action.UPDATE, before)
    else:
        _verify(current, data)
        product = selectors.source(actor, kind, product_id, lock=True)
        key = selectors.source_key(product)
        if selectors.stock(actor, current).filter(**key).exists():
            raise Conflict(_("This paint is already in your inventory. Edit its quantity instead."))
        line = StockLine(inventory=current, **key)
        before = None
    for field in ("quantity", "threshold", "notes", "location"):
        setattr(line, field, data[field])
    return _record(line, Action.UPDATE if pk else Action.ADD, before)
