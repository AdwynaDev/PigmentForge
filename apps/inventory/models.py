"""Private, owner-scoped inventories. Catalogue identity and stock stay separate."""

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _


class Inventory(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=120)
    description = models.TextField(max_length=1000, blank=True)
    threshold = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=False)
    is_archived = models.BooleanField(default=False)
    revision = models.PositiveBigIntegerField(default=1, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = (
            models.UniqueConstraint(
                fields=["owner"], condition=Q(is_active=True), name="inv_one_active"
            ),
            models.CheckConstraint(
                condition=~Q(is_active=True, is_archived=True), name="inv_active_not_archived"
            ),
            models.CheckConstraint(
                condition=Q(name__regex=r"\S", revision__gte=1), name="inv_required"
            ),
        )
        indexes = (models.Index(fields=["owner", "is_archived", "name"], name="inv_owner_name"),)

    def __str__(self):
        return self.name


class StockLine(models.Model):
    """One current count per source reference. Retain the source even after a merge."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    inventory = models.ForeignKey(Inventory, on_delete=models.PROTECT, related_name="lines")
    paint = models.ForeignKey(
        "catalog.Paint", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    private_paint = models.ForeignKey(
        "catalog.PrivatePaint", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    mode = models.CharField(max_length=16, default="quantity", editable=False)
    quantity = models.PositiveIntegerField(default=1)
    threshold = models.PositiveIntegerField(null=True, blank=True)
    location = models.CharField(max_length=160, blank=True)
    notes = models.TextField(max_length=3000, blank=True)
    is_removed = models.BooleanField(default=False)
    revision = models.PositiveBigIntegerField(default=1, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = (
            models.CheckConstraint(
                condition=Q(paint__isnull=False, private_paint__isnull=True)
                | Q(paint__isnull=True, private_paint__isnull=False),
                name="inv_exactly_one_source",
            ),
            models.CheckConstraint(
                condition=Q(revision__gte=1, mode="quantity"), name="inv_line_valid"
            ),
            models.UniqueConstraint(
                fields=["inventory", "paint"],
                condition=Q(is_removed=False),
                name="inv_current_paint",
            ),
            models.UniqueConstraint(
                fields=["inventory", "private_paint"],
                condition=Q(is_removed=False),
                name="inv_current_private",
            ),
        )
        indexes = (
            models.Index(
                fields=["inventory", "is_removed", "-updated_at", "id"], name="inv_line_updated"
            ),
        )

    def clean(self):
        super().clean()
        if (
            self.private_paint_id
            and self.inventory_id
            and self.private_paint.owner_id != self.inventory.owner_id
        ):
            raise ValidationError(_("Choose one of your private paints."))

    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)

    @property
    def product(self):
        return self.private_paint if self.private_paint_id else self.paint

    @property
    def effective_threshold(self):
        return self.inventory.threshold if self.threshold is None else self.threshold

    @property
    def is_low(self):
        return self.quantity <= self.effective_threshold


class StockEvent(models.Model):
    """Quantity history, independent of changes to catalogue names. No copies of free-form notes."""

    class Action(models.TextChoices):
        CREATE = "create", _("Inventory created")
        EDIT = "edit", _("Inventory updated")
        ACTIVATE = "activate", _("Inventory selected")
        ARCHIVE = "archive", _("Inventory archived")
        RESTORE = "restore", _("Inventory restored")
        ADD = "add", _("Paint added")
        UPDATE = "update", _("Stock updated")
        REMOVE = "remove", _("Paint removed")

    inventory = models.ForeignKey(Inventory, on_delete=models.PROTECT, related_name="events")
    line = models.ForeignKey(
        StockLine, null=True, blank=True, on_delete=models.PROTECT, related_name="events"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    action = models.CharField(max_length=12, choices=Action.choices)
    name = models.CharField(max_length=150)
    before_quantity = models.PositiveIntegerField(null=True)
    after_quantity = models.PositiveIntegerField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        ordering = ("-pk",)
        indexes = (models.Index(fields=["inventory", "-id"], name="inv_history"),)
        constraints = (
            models.CheckConstraint(
                condition=Q(
                    action__in=["create", "edit", "activate", "archive", "restore"],
                    line__isnull=True,
                    before_quantity__isnull=True,
                    after_quantity__isnull=True,
                )
                | Q(
                    action="add",
                    line__isnull=False,
                    before_quantity__isnull=True,
                    after_quantity__isnull=False,
                )
                | Q(
                    action="update",
                    line__isnull=False,
                    before_quantity__isnull=False,
                    after_quantity__isnull=False,
                )
                | Q(
                    action="remove",
                    line__isnull=False,
                    before_quantity__isnull=False,
                    after_quantity__isnull=True,
                ),
                name="inv_event_quantities",
            ),
        )
