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
                    "Username may only contain letters, "
                    "numbers, underscores and hyphens."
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

    REQUIRED_FIELDS = ["email"]

    class Meta:
        verbose_name = _("user")
        verbose_name_plural = _("users")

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
