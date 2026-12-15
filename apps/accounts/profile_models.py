from django.conf import settings
from django.db import models


class UserProfile(models.Model):
    """Optional painter details, separate from the authentication identity."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="painting_profile",
    )
    bio = models.CharField(max_length=500, blank=True, default="")
    country = models.CharField(max_length=80, blank=True, default="")
    website = models.URLField(max_length=320, blank=True, default="")

    show_initials = models.BooleanField(default=False)
    show_bio = models.BooleanField(default=False)
    show_country = models.BooleanField(default=False)
    show_website = models.BooleanField(default=False)

    # A null link means the profile is private. Never reuse revoked links.
    public_id = models.UUIDField(unique=True, null=True, blank=True, editable=False)
    revision = models.PositiveBigIntegerField(default=0, editable=False)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"Profile #{self.pk}"


class ProfileAvatar(models.Model):
    """One processed PNG per profile. No filename or original file is stored."""

    profile = models.OneToOneField(
        UserProfile,
        primary_key=True,
        related_name="avatar",
        on_delete=models.CASCADE,
    )
    png = models.BinaryField()
    is_visible = models.BooleanField(default=False)

    class Meta:
        default_permissions = ()
