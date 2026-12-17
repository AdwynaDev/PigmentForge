"""Private reference lifecycle. Persist product, decision and notice in one transaction."""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.utils.translation import gettext as _

from apps.accounts.notification_models import Notification
from apps.accounts.notifications import mark_notification_as_read
from apps.accounts.reauthentication import has_valid_registered_session
from apps.accounts.two_factor_session import has_verified_two_factor_session

from .models import Brand, Category, ContributionEvent, Paint, PaintRange, PrivatePaint

Status = PrivatePaint.Status
Kind = ContributionEvent.Kind
EDITABLE = (Status.PRIVATE, Status.CHANGES, Status.REJECTED)
PRODUCT = (
    "name",
    "brand",
    "paint_range",
    "reference",
    "source",
    "hex_colour",
    "volume_ml",
    "barcode",
)
PRIVATE = (*PRODUCT, "category", "notes")
PERMISSION = "catalog.moderate_contributions"


class Conflict(Exception):
    """The submitted version or selection is no longer actionable."""


def can_review(request, user=None):
    user = request.user if user is None else user
    return (
        user.is_authenticated
        and user.pk == request.user.pk
        and user.is_active
        and user.is_staff
        and user.email_verified_at is not None
        and user.has_perm(PERMISSION)
        and has_valid_registered_session(request)
        and has_verified_two_factor_session(request)
    )


def own_paints(user):
    return PrivatePaint.objects.filter(owner=user).select_related("last_notice")


def pending_for(user):
    return (
        PrivatePaint.objects.filter(status=Status.PENDING, owner__is_active=True)
        .exclude(owner=user)
        .defer("notes")
    )


def _matches(item, brand_field):
    by_product = Q(name__iexact=item.name)
    if item.reference:
        by_product |= Q(reference__iexact=item.reference)
    query = Q(**{brand_field: item.brand}) & by_product
    if item.barcode:
        query |= Q(barcode=item.barcode)
    return query


def shared_matches(item):
    return (
        Paint.objects.published()
        .filter(_matches(item, "brand__name__iexact"))
        .select_related("brand", "paint_range")
        .order_by("brand__name", "name", "pk")
    )


def personal_matches(item):
    return (
        PrivatePaint.objects.filter(_matches(item, "brand__iexact"), owner_id=item.owner_id)
        .exclude(pk=item.pk)
        .only("pk", "brand", "name", "reference")
        .order_by("name", "pk")[:10]
    )


def _lock_users(request, *other_ids):
    # Take account locks in a stable order even if two staff members review each other.
    ids = {request.user.pk, *other_ids}
    users = {
        user.pk: user
        for user in get_user_model()
        .objects.select_for_update()
        .filter(pk__in=ids, is_active=True)
        .order_by("pk")
    }
    if users.keys() != ids or not has_valid_registered_session(request):
        raise PermissionDenied
    return users[request.user.pk]


def _locked_item(query, pk, revision):
    item = query.select_for_update(of=("self",)).filter(pk=pk).first()
    if item is None:
        raise Http404
    if item.revision != revision:
        raise Conflict(
            _("This version is out of date. Reload the page and check the latest changes.")
        )
    return item


@transaction.atomic
def save_private(request, data, pk=None):
    owner = _lock_users(request)
    if pk is None:
        item = PrivatePaint(owner=owner)
    else:
        item = _locked_item(own_paints(owner), pk, data["revision"])
        if item.status not in EDITABLE:
            raise Conflict(_("This paint is no longer editable."))
        item.revision += 1
        item.status = Status.PRIVATE
    for field in PRIVATE:
        setattr(item, field, data[field])
    item.full_clean()
    item.save()
    return item


def _snapshot(product):
    values = {key: str(getattr(product, key) or "") for key in (*PRODUCT, "category")}
    if isinstance(product, Paint):
        values["catalogue_id"] = str(product.pk)
    return values


def _record(item, actor, kind, product, message=""):
    ContributionEvent.objects.create(
        private_paint=item,
        actor=actor,
        revision=item.revision,
        kind=kind,
        message=message,
        snapshot=_snapshot(product),
    )


@transaction.atomic
def submit(request, pk, data):
    owner = _lock_users(request)
    item = _locked_item(own_paints(owner), pk, data["revision"])
    if data.get("confirm") != "on":
        raise PermissionDenied
    if item.status != Status.PRIVATE:
        raise Conflict(_("Edit the private paint before submitting it again."))
    item.status = Status.PENDING
    item.revision += 1
    item.full_clean()
    item.save(update_fields=["revision", "status", "updated_at"])
    _record(item, owner, Kind.SUBMITTED, item)


@transaction.atomic
def acknowledge(request, pk, revision):
    owner = _lock_users(request)
    item = _locked_item(own_paints(owner), pk, revision)
    if item.last_notice_id:
        mark_notification_as_read(user=owner, notification_id=item.last_notice_id)


def _active_record(model, name, **scope):
    record = model.objects.select_for_update().filter(name__iexact=name, **scope).first()
    if record is None:
        return model.objects.create(name=name, **scope)
    if record.is_archived:
        raise Conflict(_("This brand or range is archived. Check the submission."))
    return record


def _publish(data):
    category = Category.objects.select_for_update().filter(pk=data["category_id"].pk).first()
    if category is None:
        raise Conflict(_("This category is no longer available."))
    brand = _active_record(Brand, data["brand"])
    series = (
        _active_record(PaintRange, data["paint_range"], brand=brand)
        if data["paint_range"]
        else None
    )
    # A missing manufacturer reference is not proof of a new paint. Even drafts
    # and archives reserve their identifiers, without leaking any row to the owner.
    same = Q(brand=brand, name__iexact=data["name"], paint_range=series)
    if data["reference"]:
        same &= Q(reference="") | Q(reference__iexact=data["reference"])
        same |= Q(brand=brand, reference__iexact=data["reference"])
    if data["barcode"]:
        same |= Q(barcode=data["barcode"])
    if Paint.objects.filter(same).exists():
        raise Conflict(_("A possible duplicate exists. Review the match before publishing."))
    return Paint.objects.create(
        brand=brand,
        paint_range=series,
        category=category,
        status=Paint.Status.PUBLISHED,
        **{k: data[k] for k in PRODUCT if k not in ("brand", "paint_range")},
    )


@transaction.atomic
def decide(request, pk, action, data):
    if not can_review(request):
        raise PermissionDenied
    owner_id = pending_for(request.user).filter(pk=pk).values_list("owner_id", flat=True).first()
    if owner_id is None:
        raise Http404
    actor = _lock_users(request, owner_id)
    if not can_review(request, actor):
        raise PermissionDenied
    item = _locked_item(pending_for(actor).filter(owner_id=owner_id), pk, data["revision"])
    message = ""
    if action == "feedback":
        kind = data["kind"]
        message = data["message"].strip()
        if kind not in (Kind.CHANGES, Kind.REJECTED) or not message:
            raise PermissionDenied
        item.status = kind
    elif action in ("approve", "link") and data.get("verified") is True:
        if action == "link":
            kind = Kind.LINKED
            target = (
                shared_matches(item)
                .select_for_update(of=("self",))
                .filter(pk=data["target"].pk)
                .first()
            )
            if target is None:
                raise Conflict(_("This match is no longer available."))
        else:
            kind = Kind.APPROVED
            try:
                target = _publish(data)
            except (IntegrityError, ValidationError) as exc:
                raise Conflict(
                    _("Could not publish. Check the details and possible duplicates.")
                ) from exc
        item.shared_paint = target
        item.status = Status.LINKED
    else:
        raise PermissionDenied
    item.last_notice = Notification.objects.create(
        user_id=item.owner_id,
        category=Notification.Category.ACCOUNT,
        notification_type=f"catalog_{kind}",
        severity=Notification.Severity.INFO,
    )
    item.revision += 1
    item.save(update_fields=["revision", "status", "shared_paint", "last_notice", "updated_at"])
    _record(item, actor, kind, item.shared_paint or item, message)
