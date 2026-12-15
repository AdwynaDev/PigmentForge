from django.db import transaction
from django.utils import timezone

from .email_change_models import EmailChangeRequest


@transaction.atomic
def revoke_pending_email_changes(*, user):
    return EmailChangeRequest.objects.filter(
        user_id=user.pk,
        used_at__isnull=True,
        revoked_at__isnull=True,
    ).update(
        revoked_at=timezone.now(),
    )
