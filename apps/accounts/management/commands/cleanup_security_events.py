from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.notification_models import Notification
from apps.accounts.security_event_models import SecurityEvent


RETENTION_DAYS = 90


class Command(BaseCommand):
    help = (
        "Delete security events older than 90 days "
        "and their associated notifications."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview deletions without modifying the database.",
        )

    def handle(self, *args, **options):
        cutoff = timezone.now() - timedelta(
            days=RETENTION_DAYS
        )

        dry_run = options["dry_run"]

        with transaction.atomic():
            events = SecurityEvent.objects.filter(
                created_at__lt=cutoff,
            )

            event_count = events.count()

            notification_count = Notification.objects.filter(
                security_event__in=events,
            ).count()

            self.stdout.write(
                f"Retention period: {RETENTION_DAYS} days"
            )

            self.stdout.write(
                f"Cutoff: {cutoff.isoformat()}"
            )

            self.stdout.write(
                f"Expired security events: {event_count}"
            )

            self.stdout.write(
                f"Associated notifications: {notification_count}"
            )

            if dry_run:
                self.stdout.write(
                    self.style.WARNING(
                        "DRY RUN - No data deleted."
                    )
                )

                return

            deleted_count, details = events.delete()

        self.stdout.write(
            self.style.SUCCESS(
                f"Cleanup completed: {deleted_count} records deleted."
            )
        )

        for model, count in sorted(details.items()):
            self.stdout.write(
                f"{model}: {count}"
            )
