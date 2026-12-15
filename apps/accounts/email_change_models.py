from django.conf import settings
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class EmailChangeRequest(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="email_change_requests",
    )

    old_email = models.EmailField(
        max_length=254,
    )

    new_email = models.EmailField(
        max_length=254,
    )

    token_hash = models.CharField(
        max_length=64,
        unique=True,
        editable=False,
    )

    created_at = models.DateTimeField(
        default=timezone.now,
    )

    expires_at = models.DateTimeField()

    used_at = models.DateTimeField(
        null=True,
        blank=True,
        default=None,
    )

    revoked_at = models.DateTimeField(
        null=True,
        blank=True,
        default=None,
    )

    class Meta:
        ordering = ["-created_at"]

        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(
                    used_at__isnull=True,
                    revoked_at__isnull=True,
                ),
                name="accounts_email_change_pending_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    expires_at__gt=models.F("created_at")
                ),
                name="accounts_email_change_expiry_valid",
            ),
            models.CheckConstraint(
                condition=~models.Q(
                    old_email=models.F("new_email")
                ),
                name="accounts_email_change_distinct",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    old_email=Lower("old_email"),
                    new_email=Lower("new_email"),
                ),
                name="accounts_email_change_lowercase",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(used_at__isnull=True)
                    | models.Q(revoked_at__isnull=True)
                ),
                name="accounts_email_change_state_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(used_at__isnull=True)
                    | models.Q(
                        used_at__gte=models.F("created_at"),
                        used_at__lt=models.F("expires_at"),
                    )
                ),
                name="accounts_email_change_usage_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(revoked_at__isnull=True)
                    | models.Q(
                        revoked_at__gte=models.F("created_at")
                    )
                ),
                name="accounts_email_change_revoke_valid",
            ),
        ]

        indexes = [
            models.Index(
                fields=["user", "created_at"],
                name="accounts_email_change_user_idx",
            ),
            models.Index(
                fields=["expires_at"],
                name="accounts_email_change_exp_idx",
            ),
        ]
