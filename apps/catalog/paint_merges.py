"""Read-only comparison and atomic retirement of a reviewed, published paint."""

import json
from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from .access import can_merge
from .browse import CategoryTree
from .duplicates import Pair, compare
from .models import Brand, Category, ColourFamily, Paint, PaintMerge, PaintRange, PrivatePaint


class StaleReview(Exception):
    """The pair or its dependencies no longer match the reviewed selection."""


@dataclass(frozen=True)
class Review:
    pair: Pair
    keep_before: dict
    other_before: dict
    keep_count: int
    other_count: int
    redirect_count: int
    token: str


def _snapshot(paint, tree):
    # Explicit public fields only. Include raw IDs and both languages in the version
    # so a changed parent or homonymous category cannot silently alter a decision.
    return {
        "id": str(paint.pk),
        "name": paint.name,
        "brand": paint.brand.name,
        "brand_id": paint.brand_id,
        "range": paint.paint_range.name if paint.paint_range_id else "",
        "range_id": paint.paint_range_id,
        "category_path": [(c.pk, c.name, c.name_fr) for c in tree.path(paint.category_id)],
        "reference": paint.reference,
        "barcode": paint.barcode,
        "volume_ml": str(paint.volume_ml) if paint.volume_ml is not None else "",
        "families": sorted((c.pk, c.name, c.name_fr) for c in paint.families.all()),
        "hex_colour": paint.hex_colour,
        "description": paint.description,
        "source": paint.source,
        "source_url": paint.source_url,
        "price_eur": str(paint.price_eur) if paint.price_eur is not None else "",
        "price_source": paint.price_source,
        "price_date": paint.price_date.isoformat() if paint.price_date else "",
        "updated_at": paint.updated_at.isoformat(),
    }


def _lock_ids(model, **filters):
    return list(
        model.objects.filter(**filters)
        .order_by("pk")
        .select_for_update()
        .values_list("pk", flat=True)
    )


def _lock_products(ids):
    # Use the same order as publication and metadata management. Lock FK rows
    # separately because the optional range is an outer join in the detail query.
    fields = ("category_id", "brand_id", "paint_range_id")
    scope = Paint.objects.filter(pk__in=ids).order_by("pk").values_list(*fields)
    related = list(scope)
    if len(related) != 2:
        raise StaleReview
    tree = CategoryTree()
    _lock_ids(Category, pk__in={c.pk for row in related for c in tree.path(row[0])})
    _lock_ids(Brand, pk__in={row[1] for row in related})
    _lock_ids(PaintRange, pk__in={row[2] for row in related if row[2]})
    _lock_ids(Paint, pk__in=ids)
    if list(scope.all()) != related:
        raise StaleReview
    links = (
        Paint.families.through.objects.filter(paint_id__in=ids)
        .order_by("pk")
        .select_for_update()
        .values_list("colourfamily_id", flat=True)
    )
    _lock_ids(ColourFamily, pk__in=set(links))
    _lock_ids(PaintMerge, target_id__in=ids)


def review(actor, keep_id, other_id, *, lock=False):
    """Bind the direction, actor, public records and exact sets of affected links."""
    ids = (keep_id, other_id)
    if lock:
        _lock_products(ids)
    paints = Paint.objects.published().with_details().in_bulk(ids)
    if len(paints) != 2:
        raise StaleReview
    pair = compare(paints[keep_id], paints[other_id])
    if pair is None:
        raise StaleReview

    tree = CategoryTree()
    first = _snapshot(pair.keep, tree)
    second = _snapshot(pair.other, tree)
    links = PrivatePaint.objects.filter(shared_paint_id__in=ids).order_by("pk")
    if lock:
        links = links.select_for_update()
    # Do not fetch owners, notes or personal fields. Private IDs only enter the
    # HMAC input, never a template, audit snapshot, URL or a signed cleartext token.
    members = {pk: [] for pk in ids}
    for pk, destination in links.values_list("pk", "shared_paint_id"):
        members[destination].append(str(pk))
    redirects = PaintMerge.objects.filter(target_id__in=ids).order_by("pk")
    aliases = [(pk, str(dest)) for pk, dest in redirects.values_list("pk", "target_id")]
    payload = json.dumps(
        [str(actor.pk), first, second, members[keep_id], members[other_id], aliases],
        sort_keys=True,
        separators=(",", ":"),
    )
    token = salted_hmac("catalog.paint-merge.v1", payload, algorithm="sha256").hexdigest()
    redirect_count = sum(dest == str(other_id) for _, dest in aliases)
    return Review(
        pair, first, second, len(members[keep_id]), len(members[other_id]), redirect_count, token
    )


@transaction.atomic
def _apply(request, keep_id, other_id, token):
    actor = get_user_model().objects.select_for_update().filter(pk=request.user.pk).first()
    if actor is None or not can_merge(request, actor):
        raise PermissionDenied
    current = review(actor, keep_id, other_id, lock=True)
    if not constant_time_compare(token, current.token):
        raise StaleReview

    keep, other = current.pair.keep, current.pair.other
    additions = set(other.families.all()) - set(keep.families.all())
    if additions:
        keep.families.add(*additions)
    moved = PrivatePaint.objects.filter(shared_paint=other).update(shared_paint=keep)
    if moved != current.other_count:
        raise StaleReview

    now = timezone.now()
    Paint.objects.filter(pk=other.pk).update(status=Paint.Status.ARCHIVED, updated_at=now)
    Paint.objects.filter(pk=keep.pk).update(updated_at=now)
    # A -> B -> C: point A's aliases to C without rewriting the A -> B decision.
    redirects = PaintMerge.objects.filter(target=other).update(target=keep)
    if redirects != current.redirect_count:
        raise StaleReview
    return PaintMerge.objects.create(
        actor=actor,
        keep=keep,
        other=other,
        target=keep,
        keep_before=current.keep_before,
        other_before=current.other_before,
        exact=current.pair.exact,
        moved_links=moved,
        added_families=len(additions),
    )


def merge(request, keep_id, other_id, data):
    if data.get("confirm") is not True or not can_merge(request):
        raise PermissionDenied
    try:
        return _apply(request, keep_id, other_id, data.get("token", ""))
    except IntegrityError as exc:
        # Even a late constraint failure must roll back links, families and archive.
        raise StaleReview from exc
