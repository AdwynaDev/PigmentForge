from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.login_ip_models import LoginIPState
from apps.accounts.login_security_models import LoginAttemptState


IDENTIFIER_RETENTION = timedelta(hours=48)
IP_RETENTION = timedelta(hours=24)


class Command(BaseCommand):
    help = "Remove expired login security counters."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview cleanup without deleting data.",
        )

    def handle(self, *args, **options):
        now = timezone.now()

        expired_lock = (
            Q(locked_until__isnull=True)
            | Q(locked_until__lte=now)
        )

        with transaction.atomic():
            identifier_states = (
                LoginAttemptState.objects.filter(
                    expired_lock,
                    updated_at__lt=now - IDENTIFIER_RETENTION,
                )
            )

            ip_states = LoginIPState.objects.filter(
                expired_lock,
                updated_at__lt=now - IP_RETENTION,
            )

            if options["dry_run"]:
                self.stdout.write(
                    "DRY RUN - No data deleted."
                )

                self.stdout.write(
                    f"Identifier counters: {identifier_states.count()}"
                )

                self.stdout.write(
                    f"IP counters: {ip_states.count()}"
                )

                return

            identifier_count, _ = identifier_states.delete()
            ip_count, _ = ip_states.delete()

        self.stdout.write(
            self.style.SUCCESS(
                "Login security cleanup completed."
            )
        )

        self.stdout.write(
            f"Identifier counters deleted: {identifier_count}"
        )

        self.stdout.write(
            f"IP counters deleted: {ip_count}"
        )
