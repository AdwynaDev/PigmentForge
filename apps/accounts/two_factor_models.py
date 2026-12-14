import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class TwoFactorSettings(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="two_factor_settings",
    )

    enabled = models.BooleanField(
        default=False,
    )

    enabled_at = models.DateTimeField(
        null=True,
        blank=True,
        default=None,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        enabled=False,
                        enabled_at__isnull=True,
                    )
                    | models.Q(
                        enabled=True,
                        enabled_at__isnull=False,
                    )
                ),
                name="accounts_2fa_enabled_valid",
            ),
        ]


class TwoFactorChallenge(models.Model):

    class Purpose(models.TextChoices):
        LOGIN = "login", "Login"
        ENABLE = "enable", "Enable"
        DISABLE = "disable", "Disable"
        REAUTH = "reauth", "Reauthentication"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="two_factor_challenges",
    )

    purpose = models.CharField(
        max_length=10,
        choices=Purpose.choices,
    )

    code_hash = models.CharField(
        max_length=64,
        editable=False,
    )

    session_binding_hash = models.CharField(
        max_length=64,
        editable=False,
    )

    credential_binding_hash = models.CharField(
        max_length=64,
        editable=False,
    )

    failed_attempts = models.PositiveSmallIntegerField(
        default=0,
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
                fields=["user", "purpose"],
                condition=models.Q(
                    used_at__isnull=True,
                    revoked_at__isnull=True,
                ),
                name="accounts_2fa_pending_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    purpose__in=[
                        "login",
                        "enable",
                        "disable",
                        "reauth",
                    ]
                ),
                name="accounts_2fa_purpose_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    failed_attempts__lte=5,
                ),
                name="accounts_2fa_attempts_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    expires_at__gt=models.F("created_at"),
                ),
                name="accounts_2fa_expiry_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(used_at__isnull=True)
                    | models.Q(revoked_at__isnull=True)
                ),
                name="accounts_2fa_state_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(used_at__isnull=True)
                    | models.Q(
                        used_at__gte=models.F("created_at"),
                        used_at__lt=models.F("expires_at"),
                        failed_attempts__lt=5,
                    )
                ),
                name="accounts_2fa_usage_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(revoked_at__isnull=True)
                    | models.Q(
                        revoked_at__gte=models.F("created_at"),
                    )
                ),
                name="accounts_2fa_revoke_valid",
            ),
        ]

        indexes = [
            models.Index(
                fields=["user", "created_at"],
                name="accounts_2fa_user_idx",
            ),
            models.Index(
                fields=["expires_at"],
                name="accounts_2fa_expiry_idx",
            ),
        ]


class TwoFactorRecoveryCode(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="two_factor_recovery_codes",
    )

    code_hash = models.CharField(
        max_length=64,
        unique=True,
        editable=False,
    )

    created_at = models.DateTimeField(
        default=timezone.now,
    )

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
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(used_at__isnull=True)
                    | models.Q(revoked_at__isnull=True)
                ),
                name="accounts_recovery_state_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(used_at__isnull=True)
                    | models.Q(
                        used_at__gte=models.F("created_at"),
                    )
                ),
                name="accounts_recovery_usage_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(revoked_at__isnull=True)
                    | models.Q(
                        revoked_at__gte=models.F("created_at"),
                    )
                ),
                name="accounts_recovery_revoke_valid",
            ),
        ]

        indexes = [
            models.Index(
                fields=["user", "used_at", "revoked_at"],
                name="accounts_recovery_user_idx",
            ),
        ]
