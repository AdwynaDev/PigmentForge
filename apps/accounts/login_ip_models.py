from django.db import models
from django.utils.translation import gettext_lazy as _


class LoginIPState(models.Model):
    ip_hash = models.CharField(
        _("IP address hash"),
        max_length=64,
        unique=True,
        editable=False,
    )

    attempt_count = models.PositiveIntegerField(
        _("attempt count"),
        default=0,
    )

    window_started_at = models.DateTimeField(
        _("window start"),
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
        verbose_name = _("login IP state")
        verbose_name_plural = _("login IP states")

        indexes = [
            models.Index(
                fields=["updated_at"],
                name="accounts_lip_updated_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    ip_hash__regex=r"^[0-9a-f]{64}$"
                ),
                name="accounts_lip_hash_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(locked_until__isnull=True)
                    | models.Q(
                        locked_until__gt=models.F(
                            "window_started_at"
                        )
                    )
                ),
                name="accounts_lip_lock_valid",
            ),
        ]

    def __str__(self):
        return f"Login IP state #{self.pk}"
