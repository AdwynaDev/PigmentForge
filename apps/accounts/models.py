from django.contrib.auth.models import AbstractUser
from django.core.validators import MinLengthValidator, RegexValidator
from django.db import models
from django.db.models.functions import Lower
from django.utils.translation import gettext_lazy as _

from .managers import UserManager


class User(AbstractUser):
    objects = UserManager()

    username = models.CharField(
        _("username"),
        max_length=30,
        unique=True,
        validators=[
            MinLengthValidator(3),
            RegexValidator(
                regex=r"\A[a-zA-Z0-9_-]+\Z",
                message=_(
                    "Username may only contain letters, numbers, "
                    "underscores and hyphens."
                ),
            ),
        ],
    )

    email = models.EmailField(
        _("email address"),
        max_length=254,
        unique=True,
        blank=False,
        null=False,
    )

    is_active = models.BooleanField(
        _("active"),
        default=False,
    )

    email_verified_at = models.DateTimeField(
        _("email verification date"),
        null=True,
        blank=True,
        default=None,
    )

    username_changed_at = models.DateTimeField(
        _("username modification date"),
        null=True,
        blank=True,
        default=None,
    )

    age_confirmed_at = models.DateTimeField(
        _("age confirmation date"),
        null=True,
        blank=True,
        default=None,
    )

    password_reset_version = models.PositiveBigIntegerField(
        default=0,
        editable=False,
    )

    REQUIRED_FIELDS = ["email"]

    class Meta:
        verbose_name = _("user")
        verbose_name_plural = _("users")

        permissions = [
            ("view_account_metrics", "Can view aggregate account and verification counts"),
            ("view_lifecycle_metrics", "Can view aggregate account hold counts"),
        ]

        constraints = (
            models.UniqueConstraint(
                Lower("username"),
                name="accounts_user_username_ci_unique",
            ),
            models.UniqueConstraint(
                Lower("email"),
                name="accounts_user_email_ci_unique",
            ),
            models.CheckConstraint(
                condition=~models.Q(email=""),
                name="accounts_user_email_not_empty",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    username__regex=r"^[a-zA-Z0-9_-]{3,30}$"
                ),
                name="accounts_user_username_format",
            ),
            models.CheckConstraint(
                condition=models.Q(email=Lower("email")),
                name="accounts_user_email_lowercase",
            ),
        )


class LegalDocument(models.Model):

    class DocumentType(models.TextChoices):
        TERMS = "terms", _("Terms of Service")
        PRIVACY = "privacy", _("Privacy Policy")

    class Language(models.TextChoices):
        FRENCH = "fr", _("French")
        ENGLISH = "en", _("English")

    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        PUBLISHED = "published", _("Published")
        ARCHIVED = "archived", _("Archived")

    document_type = models.CharField(
        _("document type"),
        max_length=20,
        choices=DocumentType.choices,
    )

    version = models.CharField(
        _("version"),
        max_length=30,
        validators=[
            RegexValidator(
                regex=r"\A(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\Z",
                message=_(
                    "Version must follow the MAJOR.MINOR.PATCH format."
                ),
            ),
        ],
    )

    language = models.CharField(
        _("language"),
        max_length=2,
        choices=Language.choices,
    )

    title = models.CharField(
        _("title"),
        max_length=255,
    )

    content = models.TextField(
        _("content"),
    )

    status = models.CharField(
        _("status"),
        max_length=10,
        choices=Status.choices,
        default=Status.DRAFT,
    )

    requires_reacceptance = models.BooleanField(
        _("requires reacceptance"),
        default=False,
    )

    created_at = models.DateTimeField(
        _("creation date"),
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        _("modification date"),
        auto_now=True,
    )

    published_at = models.DateTimeField(
        _("publication date"),
        null=True,
        blank=True,
        default=None,
    )

    class Meta:
        verbose_name = _("legal document")
        verbose_name_plural = _("legal documents")

        permissions = [
            (
                "publish_legaldocument",
                "Can publish legal documents",
            ),
        ]

        ordering = [
            "document_type",
            "language",
            "-created_at",
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "document_type",
                    "version",
                    "language",
                ],
                name="accounts_legal_document_version_unique",
            ),
            models.UniqueConstraint(
                fields=[
                    "document_type",
                    "language",
                ],
                condition=models.Q(status="published"),
                name="accounts_legal_document_published_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    document_type__in=["terms", "privacy"]
                ),
                name="accounts_legal_document_type_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    language__in=["fr", "en"]
                ),
                name="accounts_legal_document_language_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=[
                        "draft",
                        "published",
                        "archived",
                    ]
                ),
                name="accounts_legal_document_status_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        status="draft",
                        published_at__isnull=True,
                    )
                    | models.Q(
                        status__in=["published", "archived"],
                        published_at__isnull=False,
                    )
                ),
                name="accounts_legal_document_publication_valid",
            ),
            models.CheckConstraint(
                condition=~models.Q(title=""),
                name="accounts_legal_document_title_not_empty",
            ),
            models.CheckConstraint(
                condition=~models.Q(content=""),
                name="accounts_legal_document_content_not_empty",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    version__regex=(
                        r"^(0|[1-9][0-9]*)"
                        r"\.(0|[1-9][0-9]*)"
                        r"\.(0|[1-9][0-9]*)$"
                    )
                ),
                name="accounts_legal_document_version_valid",
            ),
        ]

    def __str__(self):
        return (
            f"{self.get_document_type_display()} "
            f"v{self.version} "
            f"({self.language.upper()})"
        )


class LegalAcceptance(models.Model):
    user = models.ForeignKey(
        User,
        verbose_name=_("user"),
        on_delete=models.PROTECT,
        related_name="legal_acceptances",
    )

    document = models.ForeignKey(
        LegalDocument,
        verbose_name=_("legal document"),
        on_delete=models.PROTECT,
        related_name="acceptances",
    )

    accepted_at = models.DateTimeField(
        _("acceptance date"),
        auto_now_add=True,
    )

    class Meta:
        verbose_name = _("legal acceptance")
        verbose_name_plural = _("legal acceptances")

        ordering = ["-accepted_at"]

        constraints = [
            models.UniqueConstraint(
                fields=["user", "document"],
                name="accounts_legal_acceptance_unique",
            ),
        ]

    def __str__(self):
        return (
            f"User #{self.user_id} - "
            f"Document #{self.document_id}"
        )


from .activation_models import EmailVerificationToken

from .login_security_models import LoginAttemptState

from .login_ip_models import LoginIPState

from .session_models import UserSession
from .profile_models import ProfileAvatar, UserProfile
from .preference_models import AccountPreferences
from .lifecycle_models import AccountHold
from .inactivity_models import InactivityState
from .marketing_models import MarketingChoice


from .password_reset_models import PasswordResetRequestState


from .email_change_models import EmailChangeRequest


from .two_factor_models import (
    TwoFactorSettings,
    TwoFactorChallenge,
    TwoFactorRecoveryCode,
)


from .two_factor_proof_models import TwoFactorActionProof


from .security_event_models import SecurityEvent


from .notification_models import Notification
