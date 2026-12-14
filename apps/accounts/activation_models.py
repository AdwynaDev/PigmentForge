from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class EmailVerificationToken(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("user"),
        on_delete=models.CASCADE,
        related_name="email_verification_tokens",
    )

    email = models.EmailField(
        _("email address"),
        max_length=254,
    )

    token_hash = models.CharField(
        _("token hash"),
        max_length=64,
        unique=True,
        editable=False,
        validators=[
            RegexValidator(
                regex=r"\A[0-9a-f]{64}\Z",
                message=_("Invalid token hash format."),
            ),
        ],
    )

    created_at = models.DateTimeField(
        _("creation date"),
        default=timezone.now,
        editable=False,
    )

    expires_at = models.DateTimeField(
        _("expiration date"),
    )

    used_at = models.DateTimeField(
        _("usage date"),
        null=True,
        blank=True,
        default=None,
    )

    revoked_at = models.DateTimeField(
        _("revocation date"),
        null=True,
        blank=True,
        default=None,
    )

    class Meta:
        verbose_name = _("email verification token")
        verbose_name_plural = _("email verification tokens")

        ordering = ["-created_at"]

        indexes = [
            models.Index(
                fields=["user", "created_at"],
                name="accounts_evt_user_created_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    token_hash__regex=r"^[0-9a-f]{64}$"
                ),
                name="accounts_evt_hash_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    expires_at__gt=models.F("created_at")
                ),
                name="accounts_evt_expiration_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(used_at__isnull=True)
                    | models.Q(revoked_at__isnull=True)
                ),
                name="accounts_evt_terminal_state_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(used_at__isnull=True)
                    | (
                        models.Q(
                            used_at__gte=models.F("created_at")
                        )
                        & models.Q(
                            used_at__lt=models.F("expires_at")
                        )
                    )
                ),
                name="accounts_evt_usage_date_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(revoked_at__isnull=True)
                    | models.Q(
                        revoked_at__gte=models.F("created_at")
                    )
                ),
                name="accounts_evt_revocation_date_valid",
            ),
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(
                    used_at__isnull=True,
                    revoked_at__isnull=True,
                ),
                name="accounts_evt_one_pending_token",
            ),
        ]

    @property
    def is_expired(self):
        return timezone.now() >= self.expires_at

    @property
    def is_usable(self):
        return (
            self.used_at is None
            and self.revoked_at is None
            and not self.is_expired
        )

    def __str__(self):
        return f"Email verification token #{self.pk}"
