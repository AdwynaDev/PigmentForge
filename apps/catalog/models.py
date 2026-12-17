"""Shared paint records and separate, owner-scoped references."""

import uuid
from typing import ClassVar

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator, URLValidator
from django.db import models, transaction
from django.db.models import F, Q
from django.db.models.fields.json import KT
from django.db.models.functions import Lower, Trim
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _

from .validators import validate_barcode


class NamedRecord(models.Model):
    name = models.CharField(max_length=150)

    class Meta:
        abstract = True
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(name__regex=r"\S"), name="catalog_%(class)s_has_name"
            ),
        ]

    def clean(self):
        super().clean()
        self.name = " ".join((self.name or "").split())
        if not self.name:
            raise ValidationError({"name": _("Enter a name.")})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Brand(NamedRecord):
    is_archived = models.BooleanField(default=False)

    class Meta:
        constraints = NamedRecord.Meta.constraints + [
            models.UniqueConstraint(Lower(Trim("name")), name="catalog_brand_name_ci"),
        ]


class PaintRange(NamedRecord):
    brand = models.ForeignKey(Brand, on_delete=models.PROTECT, related_name="ranges")
    is_archived = models.BooleanField(default=False)

    class Meta:
        constraints = NamedRecord.Meta.constraints + [
            models.UniqueConstraint("brand", Lower(Trim("name")), name="catalog_range_brand_ci"),
        ]

    def clean(self):
        super().clean()
        if self.pk and self.paints.exclude(brand_id=self.brand_id).exists():
            raise ValidationError({"brand": _("This range is already in use by another brand.")})

    @transaction.atomic
    def save(self, *args, **kwargs):
        if self.pk:
            PaintRange.objects.select_for_update().get(pk=self.pk)
        return super().save(*args, **kwargs)


class LocalisedRecord(NamedRecord):
    name_fr = models.CharField(max_length=150, blank=True)

    class Meta(NamedRecord.Meta):
        abstract = True

    @property
    def label(self):
        if self.name_fr and (get_language() or "").startswith("fr"):
            return self.name_fr
        return self.name


class Category(LocalisedRecord):
    parent = models.ForeignKey(
        "self", on_delete=models.PROTECT, related_name="children", blank=True, null=True,
    )

    class Meta:
        constraints = NamedRecord.Meta.constraints + [
            models.UniqueConstraint(
                "parent", Lower(Trim("name")), nulls_distinct=False,
                name="catalog_category_sibling_ci",
            ),
            models.CheckConstraint(condition=~Q(parent=F("pk")), name="catalog_category_not_self"),
        ]

    def clean(self):
        super().clean()
        if self.parent_id is None:
            return
        seen = {self.pk}
        current = self.parent_id
        while current is not None:
            if current in seen:
                raise ValidationError({"parent": _("A category cannot be its own ancestor.")})
            seen.add(current)
            current = Category.objects.filter(pk=current).values_list("parent_id", flat=True).first()

    @transaction.atomic
    def save(self, *args, **kwargs):
        if self.pk and self.parent_id is not None:
            # Serialize moves of existing nodes, including simultaneous opposing moves.
            list(Category.objects.order_by("pk").select_for_update().values_list("pk", flat=True))
        return super().save(*args, **kwargs)


class ColourFamily(LocalisedRecord):
    class Meta:
        ordering: ClassVar = ["name", "pk"]
        constraints = NamedRecord.Meta.constraints + [
            models.UniqueConstraint(Lower(Trim("name")), name="catalog_family_name_ci"),
        ]


class PaintQuerySet(models.QuerySet):
    def published(self):
        return self.filter(
            Q(paint_range__isnull=True) | Q(paint_range__is_archived=False, paint_range__brand=F("brand")),
            status=Paint.Status.PUBLISHED, brand__is_archived=False, retirement__isnull=True,
        )

    def matching_or_merged(self, condition):
        """Find the current entry by its own fields or those of a retired duplicate."""
        labels = {"lookup_brand": F("brand__name"), "lookup_range": F("paint_range__name")}
        retired = Paint.objects.alias(**labels).filter(condition).values("pk")
        # Match either the current labels or the original ones after a brand/range
        # rename. Only explicit merges supply aliases. The outer query stays lockable.
        targets = (
            PaintMerge.objects.alias(
                name=KT("other_before__name"),
                barcode=KT("other_before__barcode"),
                reference=KT("other_before__reference"),
                lookup_brand=KT("other_before__brand"),
                lookup_range=KT("other_before__range"),
            )
            .filter(condition | Q(other_id__in=retired), other__status=Paint.Status.ARCHIVED)
            .order_by()
            .values("target_id")
        )
        return self.alias(**labels).filter(condition | Q(pk__in=targets))

    def with_details(self):
        return self.select_related("brand", "paint_range", "category").prefetch_related("families")


class Paint(NamedRecord):
    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        PUBLISHED = "published", _("Published")
        ARCHIVED = "archived", _("Archived")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    brand = models.ForeignKey(Brand, on_delete=models.PROTECT, related_name="paints")
    paint_range = models.ForeignKey(
        PaintRange, on_delete=models.PROTECT, related_name="paints", null=True, blank=True,
    )
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="paints")
    reference = models.CharField(max_length=80, blank=True)
    barcode = models.CharField(max_length=13, blank=True, validators=[validate_barcode])
    volume_ml = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    families = models.ManyToManyField(ColourFamily, blank=True, related_name="paints")
    hex_colour = models.CharField(
        max_length=7, blank=True,
        validators=[RegexValidator(r"\A#[0-9A-Fa-f]{6}\Z", _("Use the format #RRGGBB."))],
    )
    description = models.TextField(max_length=3000, blank=True)
    source = models.CharField(max_length=255)
    source_url = models.URLField(max_length=500, blank=True, validators=[URLValidator(schemes=["https"])])
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    price_eur = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    price_source = models.CharField(max_length=255, blank=True)
    price_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = PaintQuerySet.as_manager()

    class Meta:
        indexes: ClassVar = [
            models.Index("status", Lower("name"), "id", name="catalog_status_name_id"),
        ]
        constraints = NamedRecord.Meta.constraints + [
            models.UniqueConstraint(
                "brand", Lower(Trim("reference")), condition=~Q(reference=""),
                name="catalog_brand_reference_ci",
            ),
            models.UniqueConstraint(
                fields=["barcode"], condition=~Q(barcode=""), name="catalog_barcode_unique",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["draft", "published", "archived"]), name="catalog_paint_status",
            ),
            models.CheckConstraint(condition=Q(source__regex=r"\S"), name="catalog_paint_source"),
            models.CheckConstraint(
                condition=Q(volume_ml__isnull=True) | Q(volume_ml__gt=0), name="catalog_volume_positive",
            ),
            models.CheckConstraint(
                condition=Q(hex_colour="") | Q(hex_colour__regex=r"^#[0-9A-Fa-f]{6}$"),
                name="catalog_hex_format",
            ),
            models.CheckConstraint(
                condition=(
                    Q(price_eur__isnull=True, price_date__isnull=True, price_source="")
                    | Q(price_eur__isnull=False, price_eur__gte=0, price_date__isnull=False,
                        price_source__regex=r"\S")
                ),
                name="catalog_price_with_origin",
            ),
        ]

    def clean(self):
        super().clean()
        for field in ("reference", "source", "price_source"):
            value = getattr(self, field)
            if isinstance(value, str):
                setattr(self, field, value.strip())
        if not self.source:
            raise ValidationError({"source": _("Enter the source of this product.")})
        if self.paint_range_id and not PaintRange.objects.filter(
            pk=self.paint_range_id, brand_id=self.brand_id,
        ).exists():
            raise ValidationError({"paint_range": _("Choose a range from the selected brand.")})

    @transaction.atomic
    def save(self, *args, **kwargs):
        if self.paint_range_id:
            PaintRange.objects.select_for_update().filter(pk=self.paint_range_id).first()
        return super().save(*args, **kwargs)


class PrivatePaint(models.Model):
    """Stable personal record. Only a separate, reviewed Paint can become public."""

    class Status(models.TextChoices):
        PRIVATE = "private", _("Private")
        PENDING = "pending", _("Awaiting review")
        CHANGES = "changes", _("More information requested")
        REJECTED = "rejected", _("Declined")
        LINKED = "linked", _("Linked to the catalogue")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="private_paints"
    )
    name = models.CharField(max_length=150)
    brand = models.CharField(max_length=150)
    category = models.CharField(max_length=150)
    paint_range = models.CharField(max_length=150, blank=True)
    reference = models.CharField(max_length=80, blank=True)
    barcode = models.CharField(max_length=13, blank=True, validators=[validate_barcode])
    volume_ml = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    hex_colour = models.CharField(
        max_length=7,
        blank=True,
        validators=[RegexValidator(r"\A#[0-9A-Fa-f]{6}\Z", _("Use the format #RRGGBB."))],
    )
    source = models.CharField(max_length=255)
    notes = models.TextField(max_length=3000, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PRIVATE)
    revision = models.PositiveBigIntegerField(default=1, editable=False)
    shared_paint = models.ForeignKey(
        Paint, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    last_notice = models.OneToOneField(
        "accounts.Notification", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def unread(self):
        return bool(
            self.last_notice_id
            and self.last_notice.user_id == self.owner_id
            and self.last_notice.read_at is None
        )

    class Meta:
        permissions = (("moderate_contributions", "Can moderate catalogue contributions"),)
        indexes = (
            models.Index(fields=["owner", "-updated_at", "id"], name="catalog_private_owner"),
            models.Index("status", "updated_at", "id", name="catalog_private_queue"),
        )
        constraints = (
            models.CheckConstraint(
                condition=Q(
                    name__regex=r"\S",
                    brand__regex=r"\S",
                    category__regex=r"\S",
                    source__regex=r"\S",
                    revision__gte=1,
                ),
                name="catalog_private_required",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="linked", shared_paint__isnull=False)
                    | Q(
                        status__in=["private", "pending", "changes", "rejected"],
                        shared_paint__isnull=True,
                    )
                ),
                name="catalog_private_link",
            ),
            models.CheckConstraint(
                condition=Q(volume_ml__isnull=True) | Q(volume_ml__gt=0),
                name="catalog_private_volume",
            ),
            models.CheckConstraint(
                condition=Q(hex_colour="") | Q(hex_colour__regex=r"^#[0-9A-Fa-f]{6}$"),
                name="catalog_private_hex",
            ),
        )


class ContributionEvent(models.Model):
    """One entry for each submission or decision. Private notes never enter the log."""

    class Kind(models.TextChoices):
        SUBMITTED = "submitted", _("Submitted for review")
        CHANGES = "changes", _("More information requested")
        REJECTED = "rejected", _("Declined")
        APPROVED = "approved", _("Approved and published")
        LINKED = "linked", _("Matched to an existing paint")

    private_paint = models.ForeignKey(PrivatePaint, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    revision = models.PositiveBigIntegerField()
    kind = models.CharField(max_length=12, choices=Kind.choices)
    message = models.TextField(max_length=1000, blank=True)
    snapshot = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-revision",)
        constraints = (
            models.UniqueConstraint(
                fields=["private_paint", "revision"],
                name="catalog_event_once",
            ),
            models.CheckConstraint(
                condition=Q(kind__in=["submitted", "approved", "linked"])
                | Q(kind__in=["changes", "rejected"], message__regex=r"\S"),
                name="catalog_event_decision",
            ),
        )


class CatalogChange(models.Model):
    """Successful changes to shared catalogue metadata, never to private references."""

    class Kind(models.TextChoices):
        BRAND = "brand", _("Brand")
        RANGE = "range", _("Range")
        CATEGORY = "category", _("Category")

    class Action(models.TextChoices):
        CREATE = "create", _("Created")
        UPDATE = "update", _("Updated")
        ARCHIVE = "archive", _("Archived")
        RESTORE = "restore", _("Restored")
        DELETE = "delete", _("Deleted")

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    kind = models.CharField(max_length=8, choices=Kind.choices)
    # Store a stable reference even after the category is deleted.
    object_id = models.PositiveBigIntegerField()
    action = models.CharField(max_length=8, choices=Action.choices)
    before = models.JSONField(default=dict, blank=True)
    after = models.JSONField(default=dict, blank=True)
    replacement_name = models.CharField(max_length=150, blank=True)
    paints_moved = models.PositiveIntegerField(default=0)
    children_moved = models.PositiveIntegerField(default=0)
    reassignment = models.JSONField(default=dict, blank=True)

    class Meta:
        default_permissions = ()
        permissions = (("manage_catalog", "Can manage shared brands, ranges and categories"),)
        ordering = ("-pk",)
        indexes = (
            models.Index(fields=["kind", "object_id", "-id"], name="catalog_change_target"),
        )
        constraints = (
            models.CheckConstraint(
                condition=(
                    Q(kind="category", action__in=["create", "update", "delete"])
                    | Q(kind__in=["brand", "range"], action__in=["create", "update", "archive", "restore"])
                ),
                name="catalog_change_action",
            ),
        )


class PaintMerge(models.Model):
    """Keep the original decision even if the surviving paint is later merged again."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    keep = models.ForeignKey(Paint, on_delete=models.PROTECT, related_name="+")
    other = models.OneToOneField(Paint, on_delete=models.PROTECT, related_name="retirement")
    # Only this pointer follows later merges. The two snapshots are historical.
    target = models.ForeignKey(Paint, on_delete=models.PROTECT, related_name="+")
    keep_before = models.JSONField()
    other_before = models.JSONField()
    exact = models.BooleanField()
    moved_links = models.PositiveIntegerField()
    added_families = models.PositiveIntegerField()

    class Meta:
        default_permissions = ()
        permissions = (("merge_paints", "Can merge duplicate catalogue paints"),)
        ordering = ("-pk",)
        constraints = (
            models.CheckConstraint(
                condition=~Q(keep=F("other")) & ~Q(target=F("other")),
                name="catalog_merge_distinct",
            ),
        )
