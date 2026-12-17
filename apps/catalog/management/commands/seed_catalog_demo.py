"""Small opt-in dataset for local use. No HTTP, stock or account data."""

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.catalog.models import Brand, Category, ColourFamily, Paint, PaintRange


SAMPLES = Path(__file__).resolve().parents[2] / "demo_paints.json"

FAMILIES = {
    "Red": "Rouge", "Orange": "Orange", "Yellow": "Jaune", "Green": "Vert",
    "Blue": "Bleu", "Purple": "Violet", "Pink": "Rose", "Brown": "Marron",
    "Beige": "Beige", "White": "Blanc", "Grey": "Gris", "Black": "Noir",
    "Metallic": "Métallique", "Fluorescent": "Fluorescent",
    "Multicolour": "Multicolore", "Transparent": "Transparent",
}


def named(model, name, **scope):
    record, _ = model.objects.get_or_create(
        name__iexact=name, defaults={"name": name}, **scope,
    )
    if record.is_archived:
        raise CommandError(f"Archived entry, nothing imported: {name}")
    return record


def label(model, name, name_fr, **scope):
    return model.objects.get_or_create(
        name__iexact=name, defaults={"name": name, "name_fr": name_fr}, **scope,
    )[0]


@transaction.atomic
def load_samples(rows):
    root = label(Category, "Paints", "Peintures", parent=None)
    acrylic = label(Category, "Acrylics", "Acryliques", parent=root)
    categories = {
        "acrylic": label(Category, "Standard acrylics", "Acryliques classiques", parent=acrylic),
        "metallic": label(Category, "Metallic acrylics", "Acryliques métalliques", parent=acrylic),
    }
    families = {name: label(ColourFamily, name, fr) for name, fr in FAMILIES.items()}
    created = 0
    for row in rows:
        brand = named(Brand, row["brand"])
        paint, added = Paint.objects.get_or_create(
            brand=brand, reference__iexact=row["reference"],
            defaults={
                "name": row["name"], "reference": row["reference"],
                "paint_range": lambda: named(PaintRange, row["range"], brand=brand),
                "category": categories[row["kind"]], "volume_ml": row["volume_ml"],
                "source": brand.name, "source_url": row["url"],
                "hex_colour": row["preview"], "status": Paint.Status.PUBLISHED,
            },
        )
        if added:
            paint.families.set([families[name] for name in row["families"]])
            created += 1
    return created


class Command(BaseCommand):
    help = "Load sample paint references in development only. Existing products are left untouched."

    def handle(self, *args, **options):
        if not (
            settings.SETTINGS_MODULE == "config.settings.dev"
            and settings.DEBUG
            and settings.DATABASES["default"]["NAME"] == "pigmentforge_dev"
        ):
            raise CommandError("Only available with the local development settings.")
        rows = json.loads(SAMPLES.read_text(encoding="utf-8"))
        count = load_samples(rows)
        self.stdout.write(self.style.SUCCESS(
            f"Catalogue demo: {count} added, {len(rows) - count} existing. No stock created."
        ))
