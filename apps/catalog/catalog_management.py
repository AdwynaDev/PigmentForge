"""Transactional administration of shared brands, ranges and categories."""

import json

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, IntegerField, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.http import Http404
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.translation import gettext as _

from .access import can_manage
from .models import Brand, CatalogChange, Category, Paint, PaintRange

Kind = CatalogChange.Kind
Action = CatalogChange.Action
MODELS = {Kind.BRAND: Brand, Kind.RANGE: PaintRange, Kind.CATEGORY: Category}


class Conflict(Exception):
    """The proposed operation is no longer valid for this record."""


class StaleForm(Conflict):
    """The reviewed version must be reloaded before making a decision."""


def check_operation(kind, action):
    if kind not in MODELS:
        raise Http404
    states = (Action.DELETE,) if kind == Kind.CATEGORY else (Action.ARCHIVE, Action.RESTORE)
    if action not in (Action.CREATE, Action.UPDATE, *states):
        raise Http404


def _count(model, field):
    # Independent counts avoid multiplying ranges by paints in a brand listing.
    rows = (
        model.objects.filter(**{field: OuterRef("pk")})
        .order_by()
        .values(field)
        .annotate(n=Count("pk"))
        .values("n")
    )
    return Coalesce(Subquery(rows, output_field=IntegerField()), 0)


def entries(kind):
    if kind == Kind.BRAND:
        return Brand.objects.annotate(
            paint_count=_count(Paint, "brand"), range_count=_count(PaintRange, "brand")
        ).order_by("name", "pk")
    if kind == Kind.RANGE:
        return (
            PaintRange.objects.select_related("brand")
            .annotate(paint_count=_count(Paint, "paint_range"))
            .order_by("brand__name", "name", "pk")
        )
    if kind == Kind.CATEGORY:
        return (
            Category.objects.select_related("parent")
            .annotate(paint_count=_count(Paint, "category"), child_count=_count(Category, "parent"))
            .order_by("name", "pk")
        )
    raise Http404


def snapshot(item):
    data = {"name": item.name}
    if isinstance(item, Category):
        data.update(
            name_fr=item.name_fr,
            parent_id=item.parent_id,
            parent=item.parent.name if item.parent_id else "",
        )
    else:
        data["is_archived"] = item.is_archived
        if isinstance(item, PaintRange):
            data.update(
                brand_id=item.brand_id, brand=item.brand.name, brand_archived=item.brand.is_archived
            )
    return data


def _dependents(category, *, lock=False):
    paints = Paint.objects.filter(category=category).order_by("pk")
    if lock:
        paints = paints.select_for_update()
    return {
        "paint_ids": [str(pk) for pk in paints.values_list("pk", flat=True)],
        "child_ids": list(category.children.order_by("pk").values_list("pk", flat=True)),
    }


def version_token(user, kind, item, action, dependents=None):
    """Bind the form to this actor, operation, object and reviewed state."""
    revision = (
        CatalogChange.objects.filter(kind=kind, object_id=item.pk)
        .values_list("pk", flat=True)
        .first()
    )
    bits = [str(user.pk), kind, item.pk, action, revision, snapshot(item), item.paint_count]
    if kind == Kind.BRAND:
        bits.append(item.range_count)
    if kind == Kind.CATEGORY:
        # A destination can move or be renamed while the confirmation tab is open.
        # Include the hierarchy that supplied the user's choices, not just the source.
        bits.append(
            list(Category.objects.order_by("pk").values_list("pk", "parent_id", "name", "name_fr"))
        )
    if action == Action.DELETE:
        bits.append(dependents if dependents is not None else _dependents(item))
    payload = json.dumps(bits, sort_keys=True, separators=(",", ":"))
    return salted_hmac("catalog.management.v1", payload, algorithm="sha256").hexdigest()


def _lock_rows(kind, pk, data):
    # Match the order used by publication: categories, brands, ranges, paints.
    # All category moves share a lock order, including moves between different roots.
    if kind == Kind.CATEGORY:
        list(Category.objects.order_by("pk").select_for_update().values_list("pk", flat=True))
    elif kind == Kind.RANGE:
        ids = set()
        if data.get("brand"):
            ids.add(data["brand"].pk)
        if pk is not None:
            ids.add(PaintRange.objects.filter(pk=pk).values_list("brand_id", flat=True).first())
        list(
            Brand.objects.filter(pk__in=ids)
            .order_by("pk")
            .select_for_update()
            .values_list("pk", flat=True)
        )
    if pk is None:
        return None
    item = entries(kind).select_for_update(of=("self",)).filter(pk=pk).first()
    if item is None:
        raise Http404
    return item


def _category_target(selected, item):
    if selected is None:
        return None
    target = Category.objects.filter(pk=selected.pk).first()
    if not target:
        raise StaleForm(_("The selected category no longer exists."))
    seen = {item.pk} if item.pk else set()
    node = target
    while node:
        if node.pk in seen:
            raise Conflict(_("Choose a category outside this branch of the tree."))
        seen.add(node.pk)
        node = node.parent
    return target


def _labels(category):
    return category.name.casefold(), (category.name_fr or category.name).casefold()


def _check_siblings(siblings):
    names, french = set(), set()
    for entry in siblings:
        name, label = _labels(entry)
        if name in names or label in french:
            raise Conflict(_("Two categories at the same level cannot have the same name."))
        names.add(name)
        french.add(label)


def _edit(kind, item, data):
    item.name = data["name"]
    if kind == Kind.CATEGORY:
        item.name_fr = data["name_fr"]
        item.parent = _category_target(data["parent"], item)
        others = Category.objects.filter(parent=item.parent).exclude(pk=item.pk)
        _check_siblings([*others, item])
    else:
        others = MODELS[kind].objects.exclude(pk=item.pk)
        if kind == Kind.RANGE:
            brand = Brand.objects.filter(pk=data["brand"].pk).first()
            if brand is None or (brand.is_archived and item.brand_id != brand.pk):
                raise Conflict(_("Choose an active brand."))
            if item.pk and item.brand_id != brand.pk and item.paint_count:
                raise Conflict(_("A range with linked paints cannot change brands."))
            item.brand = brand
            others = others.filter(brand=brand)
        if others.filter(name__iexact=item.name).exists():
            raise Conflict(_("This name is already in use, including archived records."))
    item.save()


def _delete(item, selected, dependents):
    details = {}
    if dependents["paint_ids"] or dependents["child_ids"]:
        target = _category_target(selected, item)
        if target is None:
            raise Conflict(
                _("Choose a destination before deleting a category that is still in use.")
            )
        children = list(item.children.order_by("pk"))
        if children:
            _check_siblings([*target.children.all(), *children])
        moved = Paint.objects.filter(category=item).update(
            category=target, updated_at=timezone.now()
        )
        reparented = item.children.update(parent=target)
        if moved != len(dependents["paint_ids"]) or reparented != len(dependents["child_ids"]):
            raise StaleForm(_("The category contents changed. Reload the page before continuing."))
        details.update(
            replacement_name=target.name,
            paints_moved=moved,
            children_moved=reparented,
            reassignment={"target_id": target.pk, **dependents},
        )
    item.delete()
    return details


@transaction.atomic
def _apply(request, kind, pk, action, data):
    actor = get_user_model().objects.select_for_update().filter(pk=request.user.pk).first()
    if actor is None or not can_manage(request, actor):
        raise PermissionDenied
    item = _lock_rows(kind, pk, data)
    before, details = {}, {}
    if item is not None:
        before = snapshot(item)
        affected = _dependents(item, lock=True) if action == Action.DELETE else None
        expected = version_token(actor, kind, item, action, affected)
        if not constant_time_compare(data.get("token", ""), expected):
            raise StaleForm(_("This entry has changed. Reload the page before continuing."))
    if action in (Action.CREATE, Action.UPDATE):
        if item is None:
            item = MODELS[kind]()
        _edit(kind, item, data)
        pk = item.pk
    else:
        if data.get("confirm") is not True:
            raise PermissionDenied
        if action == Action.DELETE:
            details = _delete(item, data.get("replacement"), affected)
        else:
            archived = action == Action.ARCHIVE
            if item.is_archived == archived:
                raise StaleForm(_("The status has already changed. Reload the page."))
            item.is_archived = archived
            item.save(update_fields=["is_archived"])
    return CatalogChange.objects.create(
        actor=actor,
        kind=kind,
        action=action,
        object_id=pk,
        before=before,
        after={} if action == Action.DELETE else snapshot(item),
        **details,
    )


def apply_change(request, kind, pk, action, data):
    """Accept only the cleaned fields of the exact operation selected in the URL."""
    if not can_manage(request):
        raise PermissionDenied
    check_operation(kind, action)
    if (action == Action.CREATE) != (pk is None):
        raise Http404
    try:
        return _apply(request, kind, pk, action, data)
    except (ValidationError, IntegrityError) as exc:
        # Catch outside the transaction, including deferred PostgreSQL constraints.
        raise Conflict(
            _("Cannot save this change. Check for duplicate names or linked records.")
        ) from exc
