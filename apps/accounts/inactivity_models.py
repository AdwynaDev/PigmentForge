from django.conf import settings
from django.db import models
from django.db.models import F, Q


class InactivityState(models.Model):
    """The latest notice for one inactivity period, independent of voluntary holds."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        related_name="inactivity_state",
        on_delete=models.CASCADE,
        primary_key=True,
    )
    confirmed_at = models.DateTimeField(null=True)
    activity_at = models.DateTimeField(null=True)
    months = models.PositiveSmallIntegerField(default=0)
    sent_at = models.DateTimeField(null=True)
    review_after = models.DateTimeField(null=True, db_index=True)
    claim_id = models.UUIDField(null=True)
    claimed_at = models.DateTimeField(null=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(months=0, activity_at__isnull=True, sent_at__isnull=True)
                    | Q(
                        months__in=[12, 24, 36], activity_at__isnull=False,
                        sent_at__isnull=False, sent_at__gte=F("activity_at"),
                    )
                ),
                name="accounts_inactivity_stage",
            ),
            models.CheckConstraint(
                condition=(
                    Q(months=36, review_after__isnull=False, review_after__gt=F("sent_at"))
                    | (~Q(months=36) & Q(review_after__isnull=True))
                ),
                name="accounts_inactivity_review",
            ),
            models.CheckConstraint(
                condition=(
                    Q(claim_id__isnull=True, claimed_at__isnull=True)
                    | Q(claim_id__isnull=False, claimed_at__isnull=False)
                ),
                name="accounts_inactivity_claim",
            ),
        ]
