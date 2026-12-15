import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class AccountHold(models.Model):
    """Only explicit self-service requests belong here. Inactivity alone is not consent."""

    class Kind(models.TextChoices):
        DEACTIVATED = "deactivated"
        DELETION_REQUESTED = "deletion_requested"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="account_hold",
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    delete_after = models.DateTimeField(null=True, db_index=True)
    binding_hash = models.CharField(max_length=64, editable=False)
    nonce = models.UUIDField(default=uuid.uuid4, editable=False)
    code_hash = models.CharField(max_length=64, editable=False)
    code_sent_at = models.DateTimeField()
    code_expires_at = models.DateTimeField()
    failed_attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(kind="deactivated", delete_after__isnull=True)
                    | models.Q(
                        kind="deletion_requested",
                        delete_after__isnull=False,
                        delete_after__gt=models.F("created_at"),
                    )
                ),
                name="accounts_hold_kind_dates",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        code_sent_at__gte=models.F("created_at"),
                        code_expires_at__gt=models.F("code_sent_at"),
                        failed_attempts__lte=5,
                    )
                    & (
                        models.Q(delete_after__isnull=True)
                        | models.Q(code_expires_at__lte=models.F("delete_after"))
                    )
                ),
                name="accounts_hold_code_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    code_hash__regex=r"^[0-9a-f]{64}$",
                    binding_hash__regex=r"^[0-9a-f]{64}$",
                ),
                name="accounts_hold_digests_valid",
            ),
        ]
