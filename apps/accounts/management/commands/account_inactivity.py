from collections import Counter

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.inactivity_services import candidates, evaluate_account


class Command(BaseCommand):
    help = "Preview inactivity reminders, or request delivery with --send. Never closes accounts."

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--dry-run", action="store_true", help="Read-only preview (default).")
        mode.add_argument("--send", action="store_true", help="Send due notices to eligible users.")

    def handle(self, *args, **options):
        send = options["send"]
        counts = Counter(
            evaluate_account(user_id, send=send) for user_id in candidates(timezone.now())
        )
        self.stdout.write("Delivery requested" if send else "DRY RUN - No writes or emails.")
        self.stdout.write(
            f"12m={counts[12]}  24m={counts[24]}  36m={counts[36]}  "
            f"Awaiting review={counts['review']}"
        )
