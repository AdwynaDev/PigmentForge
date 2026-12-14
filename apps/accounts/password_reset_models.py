from django.db import models
from django.utils import timezone


class PasswordResetRequestState(models.Model):

    class Scope(models.TextChoices):
        EMAIL = "email", "Email address"
        IP = "ip", "IP address"

    scope = models.CharField(
        max_length=10,
        choices=Scope.choices,
    )

    identifier_hash = models.CharField(
        max_length=64,
    )

    request_count = models.PositiveIntegerField(
        default=0,
    )

    window_started_at = models.DateTimeField(
        default=timezone.now,
    )

    last_request_at = models.DateTimeField(
        null=True,
        blank=True,
        default=None,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["scope", "identifier_hash"],
                name="accounts_password_reset_scope_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    scope__in=["email", "ip"],
                ),
                name="accounts_password_reset_scope_valid",
            ),
        ]

        indexes = [
            models.Index(
                fields=["updated_at"],
                name="accounts_reset_updated_idx",
            ),
        ]
