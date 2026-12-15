from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class UserSession(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="security_sessions",
    )

    # Reuse the masked network already kept in the security journal.
    # Older sessions have no reliable event association.
    login_event = models.OneToOneField(
        "accounts.SecurityEvent",
        on_delete=models.SET_NULL,
        related_name="+",
        null=True,
        blank=True,
        editable=False,
    )

    session_key_hash = models.CharField(
        _("session key hash"),
        max_length=64,
        unique=True,
        editable=False,
    )

    created_at = models.DateTimeField(
        _("creation date"),
        default=timezone.now,
        editable=False,
    )

    last_activity_at = models.DateTimeField(
        _("last activity"),
        default=timezone.now,
    )

    absolute_expires_at = models.DateTimeField(
        _("absolute expiration"),
    )

    remember_me = models.BooleanField(
        _("remember me"),
        default=False,
    )

    ip_hash = models.CharField(
        _("IP address hash"),
        max_length=64,
        blank=True,
        default="",
        editable=False,
    )

    user_agent = models.CharField(
        _("user agent"),
        max_length=512,
        blank=True,
        default="",
    )

    revoked_at = models.DateTimeField(
        _("revocation date"),
        null=True,
        blank=True,
        default=None,
    )

    class Meta:
        verbose_name = _("user session")
        verbose_name_plural = _("user sessions")

        ordering = ["-last_activity_at"]

        indexes = [
            models.Index(
                fields=["user", "revoked_at"],
                name="accounts_us_user_rev_idx",
            ),
            models.Index(
                fields=["absolute_expires_at"],
                name="accounts_us_expiry_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    session_key_hash__regex=r"^[0-9a-f]{64}$"
                ),
                name="accounts_us_hash_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(ip_hash="")
                    | models.Q(
                        ip_hash__regex=r"^[0-9a-f]{64}$"
                    )
                ),
                name="accounts_us_ip_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    absolute_expires_at__gt=models.F(
                        "created_at"
                    )
                ),
                name="accounts_us_expiry_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    last_activity_at__gte=models.F(
                        "created_at"
                    )
                ),
                name="accounts_us_activity_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(revoked_at__isnull=True)
                    | models.Q(
                        revoked_at__gte=models.F(
                            "created_at"
                        )
                    )
                ),
                name="accounts_us_revocation_valid",
            ),
        ]

    def __str__(self):
        return f"User session #{self.pk}"
