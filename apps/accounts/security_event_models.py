from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class SecurityEvent(models.Model):

    class EventType(models.TextChoices):
        LOGIN = "login", _("Login")
        LOGOUT = "logout", _("Logout")

        ACCOUNT_REGISTERED = (
            "account_registered",
            _("Account registration"),
        )

        EMAIL_VERIFIED = (
            "email_verified",
            _("Email verification"),
        )

        ACTIVATION_RESENT = (
            "activation_resent",
            _("Activation link resend"),
        )

        SESSION_REVOKED = (
            "session_revoked",
            _("Session revocation"),
        )

        SESSIONS_REVOKED = (
            "sessions_revoked",
            _("Multiple session revocation"),
        )

        SESSION_EXPIRED = (
            "session_expired",
            _("Session expiration"),
        )

        NEW_DEVICE = (
            "new_device",
            _("New device"),
        )

        PASSWORD_CHANGED = (
            "password_changed",
            _("Password change"),
        )

        PASSWORD_RESET_REQUESTED = (
            "password_reset_requested",
            _("Password reset request"),
        )

        PASSWORD_RESET_COMPLETED = (
            "password_reset_completed",
            _("Password reset completion"),
        )

        USERNAME_CHANGED = (
            "username_changed",
            _("Username change"),
        )

        EMAIL_CHANGE_REQUESTED = (
            "email_change_requested",
            _("Email change request"),
        )

        EMAIL_CHANGED = (
            "email_changed",
            _("Email change"),
        )

        TWO_FACTOR_ENABLED = (
            "two_factor_enabled",
            _("Two-factor authentication enabled"),
        )

        TWO_FACTOR_DISABLED = (
            "two_factor_disabled",
            _("Two-factor authentication disabled"),
        )

        TWO_FACTOR_VERIFICATION = (
            "two_factor_verification",
            _("Two-factor verification"),
        )

        RECOVERY_CODE_USED = (
            "recovery_code_used",
            _("Recovery code usage"),
        )

        RECOVERY_CODES_REGENERATED = (
            "recovery_codes_regenerated",
            _("Recovery codes regeneration"),
        )

        SENSITIVE_ACTION_VERIFICATION = (
            "sensitive_action_verification",
            _("Sensitive action verification"),
        )

        ROLE_CHANGED = (
            "role_changed",
            _("Role change"),
        )

        ACCOUNT_DEACTIVATED = (
            "account_deactivated",
            _("Account deactivation"),
        )

        ACCOUNT_REACTIVATED = (
            "account_reactivated",
            _("Account reactivation"),
        )

        ACCOUNT_DELETION_REQUESTED = (
            "account_deletion_requested",
            _("Account deletion request"),
        )

        ACCOUNT_DELETION_CANCELLED = (
            "account_deletion_cancelled",
            _("Account deletion cancellation"),
        )

        DATA_EXPORT_REQUESTED = (
            "data_export_requested",
            _("Data export request"),
        )

        ACCOUNT_SUSPENDED = (
            "account_suspended",
            _("Account suspension"),
        )

        ACCOUNT_UNSUSPENDED = (
            "account_unsuspended",
            _("Account suspension lifted"),
        )

    class Outcome(models.TextChoices):
        SUCCESS = "success", _("Success")
        FAILURE = "failure", _("Failure")
        BLOCKED = "blocked", _("Blocked")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="security_events",
        null=True,
        blank=True,
        editable=False,
    )

    event_type = models.CharField(
        _("event type"),
        max_length=40,
        choices=EventType.choices,
        editable=False,
    )

    outcome = models.CharField(
        _("outcome"),
        max_length=10,
        choices=Outcome.choices,
        editable=False,
    )

    created_at = models.DateTimeField(
        _("event date"),
        default=timezone.now,
        editable=False,
    )

    masked_ip = models.CharField(
        _("masked IP address"),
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
        editable=False,
    )

    metadata = models.JSONField(
        _("event metadata"),
        default=dict,
        blank=True,
        editable=False,
    )

    class Meta:
        verbose_name = _("security event")
        verbose_name_plural = _("security events")

        ordering = ["-created_at", "-pk"]

        default_permissions = ("view",)

        indexes = [
            models.Index(
                fields=["user", "-created_at"],
                name="accounts_se_user_date_idx",
            ),
            models.Index(
                fields=["event_type", "-created_at"],
                name="accounts_se_type_date_idx",
            ),
            models.Index(
                fields=["created_at"],
                name="accounts_se_date_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    event_type__in=[
                        "login",
                        "logout",
                        "account_registered",
                        "email_verified",
                        "activation_resent",
                        "session_revoked",
                        "sessions_revoked",
                        "session_expired",
                        "new_device",
                        "password_changed",
                        "password_reset_requested",
                        "password_reset_completed",
                        "username_changed",
                        "email_change_requested",
                        "email_changed",
                        "two_factor_enabled",
                        "two_factor_disabled",
                        "two_factor_verification",
                        "recovery_code_used",
                        "recovery_codes_regenerated",
                        "sensitive_action_verification",
                        "role_changed",
                        "account_deactivated",
                        "account_reactivated",
                        "account_deletion_requested",
                        "account_deletion_cancelled",
                        "data_export_requested",
                        "account_suspended",
                        "account_unsuspended",
                    ]
                ),
                name="accounts_se_type_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    outcome__in=[
                        "success",
                        "failure",
                        "blocked",
                    ]
                ),
                name="accounts_se_outcome_valid",
            ),
        ]

    def __str__(self):
        return f"Security event #{self.pk}"
