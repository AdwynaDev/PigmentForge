from django.db import models
from django.utils.translation import gettext_lazy as _


class LoginAttemptState(models.Model):
    identifier_hash = models.CharField(
        _("identifier hash"),
        max_length=64,
        unique=True,
        editable=False,
    )

    failed_attempts = models.PositiveIntegerField(
        _("failed attempts"),
        default=0,
    )

    last_failed_at = models.DateTimeField(
        _("last failed attempt"),
        null=True,
        blank=True,
        default=None,
    )

    locked_until = models.DateTimeField(
        _("locked until"),
        null=True,
        blank=True,
        default=None,
    )

    updated_at = models.DateTimeField(
        _("last update"),
        auto_now=True,
    )

    class Meta:
        verbose_name = _("login attempt state")
        verbose_name_plural = _("login attempt states")

        indexes = [
            models.Index(
                fields=["updated_at"],
                name="accounts_las_updated_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    identifier_hash__regex=r"^[0-9a-f]{64}$"
                ),
                name="accounts_las_hash_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(locked_until__isnull=True)
                    | models.Q(
                        last_failed_at__isnull=False,
                        locked_until__gt=models.F(
                            "last_failed_at"
                        ),
                    )
                ),
                name="accounts_las_lock_valid",
            ),
        ]

    def __str__(self):
        return f"Login attempt state #{self.pk}"
