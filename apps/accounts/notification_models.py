from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class Notification(models.Model):

    class Category(models.TextChoices):
        SECURITY = "security", _("Security")
        ACCOUNT = "account", _("Account")
        STOCK = "stock", _("Stock")
        COLLABORATION = "collaboration", _("Collaboration")
        SYSTEM = "system", _("System")

    class Severity(models.TextChoices):
        INFO = "info", _("Information")
        WARNING = "warning", _("Warning")
        CRITICAL = "critical", _("Critical")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
        editable=False,
    )

    category = models.CharField(
        _("category"),
        max_length=20,
        choices=Category.choices,
        editable=False,
    )

    severity = models.CharField(
        _("severity"),
        max_length=10,
        choices=Severity.choices,
        default=Severity.INFO,
        editable=False,
    )

    notification_type = models.CharField(
        _("notification type"),
        max_length=64,
        editable=False,
    )

    security_event = models.OneToOneField(
        "accounts.SecurityEvent",
        on_delete=models.CASCADE,
        related_name="notification",
        null=True,
        blank=True,
        editable=False,
    )

    created_at = models.DateTimeField(
        _("creation date"),
        default=timezone.now,
        editable=False,
    )

    read_at = models.DateTimeField(
        _("read date"),
        null=True,
        blank=True,
        default=None,
    )

    class Meta:
        verbose_name = _("notification")
        verbose_name_plural = _("notifications")

        ordering = ["-created_at", "-pk"]

        default_permissions = ("view",)

        indexes = [
            models.Index(
                fields=["user", "-created_at"],
                name="accounts_nt_user_date_idx",
            ),
            models.Index(
                fields=["user", "read_at"],
                name="accounts_nt_user_read_idx",
            ),
            models.Index(
                fields=["created_at"],
                name="accounts_nt_date_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    category__in=[
                        "security",
                        "account",
                        "stock",
                        "collaboration",
                        "system",
                    ]
                ),
                name="accounts_nt_category_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    severity__in=[
                        "info",
                        "warning",
                        "critical",
                    ]
                ),
                name="accounts_nt_severity_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    notification_type__regex=(
                        r"^[a-z][a-z0-9_]{0,63}$"
                    )
                ),
                name="accounts_nt_type_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(read_at__isnull=True)
                    | models.Q(
                        read_at__gte=models.F("created_at")
                    )
                ),
                name="accounts_nt_read_date_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        category="security",
                        security_event__isnull=False,
                    )
                    | (
                        ~models.Q(category="security")
                        & models.Q(
                            security_event__isnull=True
                        )
                    )
                ),
                name="accounts_nt_event_valid",
            ),
        ]

    @property
    def is_read(self):
        return self.read_at is not None

    def __str__(self):
        return f"Notification #{self.pk}"
