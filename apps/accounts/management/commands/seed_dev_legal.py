from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import LegalDocument
from apps.accounts.services import publish_legal_documents


VERSION = "0.1.0"


DOCUMENTS = {
    ("terms", "fr"): (
        "Conditions générales - Développement",
        "DOCUMENT FICTIF.\n"
        "Réservé aux tests locaux de PigmentForge.\n"
        "Ce document ne constitue pas des CGU définitives.",
    ),
    ("terms", "en"): (
        "Terms of Service - Development",
        "PLACEHOLDER DOCUMENT.\n"
        "Reserved for local PigmentForge testing.\n"
        "This document is not a final Terms of Service.",
    ),
    ("privacy", "fr"): (
        "Confidentialité - Développement",
        "DOCUMENT FICTIF.\n"
        "Réservé aux tests locaux de PigmentForge.\n"
        "Ne saisissez aucune donnée personnelle réelle.",
    ),
    ("privacy", "en"): (
        "Privacy Policy - Development",
        "PLACEHOLDER DOCUMENT.\n"
        "Reserved for local PigmentForge testing.\n"
        "Do not enter real personal information.",
    ),
}


class Command(BaseCommand):
    help = "Create development-only legal documents."

    def add_arguments(self, parser):
        parser.add_argument(
            "--publisher",
            required=True,
        )

    def handle(self, *args, **options):
        database = settings.DATABASES["default"]

        if (
            not settings.DEBUG
            or settings.SETTINGS_MODULE != "config.settings.dev"
            or database["NAME"] != "pigmentforge_dev"
            or database["USER"] != "pigmentforge_dev"
            or database["HOST"] != "127.0.0.1"
        ):
            raise CommandError(
                "This command is restricted to local development."
            )

        User = get_user_model()

        try:
            publisher = User.objects.get(
                username=options["publisher"],
                is_active=True,
                is_superuser=True,
            )

        except User.DoesNotExist:
            raise CommandError(
                "An active development superuser is required."
            ) from None

        with transaction.atomic():
            if LegalDocument.objects.exists():
                raise CommandError(
                    "Legal documents already exist. "
                    "No changes have been made."
                )

            for (
                document_type,
                language,
            ), (
                title,
                content,
            ) in DOCUMENTS.items():

                document = LegalDocument(
                    document_type=document_type,
                    version=VERSION,
                    language=language,
                    title=title,
                    content=content,
                )

                document.full_clean()
                document.save()

            for document_type in ("terms", "privacy"):
                publish_legal_documents(
                    actor=publisher,
                    document_type=document_type,
                    version=VERSION,
                )

        self.stdout.write(
            self.style.SUCCESS(
                "4 development legal documents published."
            )
        )
