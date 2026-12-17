"""Every read is scoped to the signed-in owner, including catalogue stock indicators."""

from django.db.models import Case, Count, Q, Sum, When
from django.db.models.functions import Coalesce
from django.http import Http404
from django.shortcuts import get_object_or_404

from apps.catalog.models import Paint, PrivatePaint

from .models import Inventory, StockLine


def current_inventory(user):
    return Inventory.objects.filter(owner=user, is_active=True, is_archived=False).first()


def inventories(user, archived):
    visible = Q(lines__is_removed=False) & (
        Q(lines__private_paint__isnull=True) | Q(lines__private_paint__owner=user)
    )
    return (
        Inventory.objects.filter(owner=user, is_archived=archived)
        .annotate(
            line_count=Count("lines", filter=visible),
            total_quantity=Sum("lines__quantity", filter=visible, default=0),
        )
        .order_by("-is_active", "name", "pk")
    )


def stock(user, inventory):
    return StockLine.objects.filter(
        Q(private_paint__isnull=True) | Q(private_paint__owner=user),
        inventory=inventory,
        inventory__owner=user,
        is_removed=False,
    )


def details(lines):
    published = Paint.objects.published()
    return (
        lines.select_related("inventory", "paint__brand", "paint__paint_range", "private_paint")
        .annotate(
            is_available=Case(
                When(private_paint__isnull=False, then=True),
                When(paint__in=published, then=True),
                When(paint__retirement__target__in=published, then=True),
                default=False,
            )
        )
        .order_by("-updated_at", "pk")
    )


LOW = Q(quantity__lte=Coalesce("threshold", "inventory__threshold"))


def totals(lines):
    return lines.aggregate(
        line_count=Count("pk"),
        total_quantity=Sum("quantity", default=0),
        low_count=Count("pk", filter=LOW),
    )


def filtered(lines, query, state):
    if state == "low":
        lines = lines.filter(LOW)
    elif state == "zero":
        lines = lines.filter(quantity=0)
    if query:
        lines = lines.filter(
            Q(paint__name__icontains=query)
            | Q(paint__brand__name__icontains=query)
            | Q(paint__paint_range__name__icontains=query)
            | Q(paint__reference__icontains=query)
            | Q(private_paint__name__icontains=query)
            | Q(private_paint__brand__icontains=query)
            | Q(private_paint__paint_range__icontains=query)
            | Q(private_paint__reference__icontains=query)
            | Q(location__icontains=query)
        )
    return details(lines)


def source(user, kind, pk, *, lock=False):
    if kind == "shared":
        items = Paint.objects.published().select_related("brand", "paint_range")
    elif kind == "private":
        items = PrivatePaint.objects.filter(owner=user)
    else:
        raise Http404
    if lock:
        items = items.select_for_update(of=("self",))
    return get_object_or_404(items, pk=pk)


def source_key(product):
    if isinstance(product, PrivatePaint):
        return {"private_paint": product}
    return {"paint": product}


def attach_stock(user, products, *, private=False):
    """Attach counts in one batch. Never rewrite a line when its source is linked or merged."""
    inventory = current_inventory(user)
    if not inventory:
        return None
    by_id = {product.pk: product for product in products}
    for product in by_id.values():
        product.inventory_quantity = None
        product.direct_quantity = None
    lines = stock(user, inventory)
    if private:
        for key, quantity in lines.filter(private_paint_id__in=by_id).values_list(
            "private_paint_id", "quantity"
        ):
            by_id[key].direct_quantity = by_id[key].inventory_quantity = quantity
    else:
        rows = lines.filter(
            Q(paint_id__in=by_id)
            | Q(paint__retirement__target_id__in=by_id)
            | Q(private_paint__shared_paint_id__in=by_id)
        ).values_list(
            "paint_id", "paint__retirement__target_id", "private_paint__shared_paint_id", "quantity"
        )
        for direct, merged, linked, quantity in rows:
            product = by_id[merged or linked or direct]
            product.inventory_quantity = (product.inventory_quantity or 0) + quantity
            if direct == product.pk:
                product.direct_quantity = quantity
    return inventory
