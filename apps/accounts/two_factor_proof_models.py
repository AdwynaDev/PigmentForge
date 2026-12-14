from django.db import models
from django.utils import timezone

from .two_factor_models import TwoFactorChallenge


class TwoFactorActionProof(models.Model):
    challenge = models.OneToOneField(
        TwoFactorChallenge,
        on_delete=models.CASCADE,
        related_name="action_proof",
    )

    action = models.CharField(
        max_length=40,
    )

    created_at = models.DateTimeField(
        default=timezone.now,
    )

    expires_at = models.DateTimeField()

    consumed_at = models.DateTimeField(
        null=True,
        blank=True,
        default=None,
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    action__in=[
                        "change_password",
                        "change_email",
                        "change_username",
                        "export_data",
                        "deactivate_account",
                        "delete_account",
                        "regenerate_recovery_codes",
                    ]
                ),
                name="accounts_2fa_proof_action_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    expires_at__gt=models.F("created_at")
                ),
                name="accounts_2fa_proof_expiry_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(consumed_at__isnull=True)
                    | models.Q(
                        consumed_at__gte=models.F("created_at"),
                        consumed_at__lt=models.F("expires_at"),
                    )
                ),
                name="accounts_2fa_proof_usage_valid",
            ),
        ]

        indexes = [
            models.Index(
                fields=["expires_at"],
                name="accounts_2fa_proof_exp_idx",
            ),
        ]
