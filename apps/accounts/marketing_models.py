from django.conf import settings
from django.db import models


class MarketingChoice(models.Model):
    """One explicit decision per revision, separate from service and security emails."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="marketing_choices",
    )
    revision = models.PositiveBigIntegerField(editable=False)
    opted_in = models.BooleanField()
    language = models.CharField(max_length=2, choices=[("fr", "Français"), ("en", "English")])
    notice_version = models.PositiveSmallIntegerField(default=1, editable=False)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        ordering = ["-revision"]
        constraints = [
            models.UniqueConstraint(fields=["user", "revision"], name="accounts_marketing_revision"),
            models.CheckConstraint(
                condition=models.Q(revision__gt=0, notice_version__gt=0, language__in=["en", "fr"]),
                name="accounts_marketing_valid",
            ),
        ]
