from django.contrib.auth.models import UserManager as DjangoUserManager
from django.utils.translation import gettext_lazy as _


class UserManager(DjangoUserManager):
    @classmethod
    def normalize_email(cls, email):
        return super().normalize_email(email).strip().lower()

    def _create_user_object(self, username, email, password, **extra_fields):
        if not username:
            raise ValueError(_("A username is required."))

        if not email or not email.strip():
            raise ValueError(_("An email address is required."))

        user = super()._create_user_object(
            username,
            email,
            password,
            **extra_fields,
        )

        user.full_clean()

        return user

    def create_user(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("is_active", False)

        return super().create_user(
            username,
            email,
            password,
            **extra_fields,
        )

    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("is_active", True)

        if extra_fields.get("is_active") is not True:
            raise ValueError(_("Superuser must have is_active=True."))

        return super().create_superuser(
            username,
            email,
            password,
            **extra_fields,
        )
