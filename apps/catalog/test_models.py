from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from .models import Brand, Category, ColourFamily, Paint, PaintRange


pytestmark = pytest.mark.django_db


@pytest.fixture
def brand():
    return Brand.objects.create(name="Moon Foundry")


@pytest.fixture
def category():
    return Category.objects.create(name="Paints", name_fr="Peintures")


@pytest.fixture
def paint(brand, category):
    return Paint(
        name="Lunar Copper",
        brand=brand,
        category=category,
        source="Sample laboratory",
    )


# EX-017, EX-055. Bulk inserts exercise the database without model validation.
@pytest.mark.parametrize("model", [Brand, ColourFamily, Category])
def test_unique_names_at_root(model):
    model.objects.create(name="Twilight")
    with pytest.raises(IntegrityError), transaction.atomic():
        model.objects.bulk_create([model(name="TWILIGHT")])


def test_range_name_is_unique_within_its_brand(brand):
    other = Brand.objects.create(name="Stellar Forge")
    PaintRange.objects.create(brand=brand, name="Essentials")
    PaintRange.objects.create(brand=other, name="Essentials")
    with pytest.raises(IntegrityError), transaction.atomic():
        PaintRange.objects.bulk_create([PaintRange(brand=brand, name="essentials")])


def test_category_name_is_unique_among_siblings(category):
    other = Category.objects.create(name="Inks")
    Category.objects.create(parent=category, name="Metallic")
    Category.objects.create(parent=other, name="Metallic")
    with pytest.raises(IntegrityError), transaction.atomic():
        Category.objects.bulk_create([Category(parent=category, name="METALLIC")])


@pytest.mark.parametrize("direct", [True, False], ids=["self", "grandchild"])
def test_category_cannot_be_moved_into_its_subtree(category, direct):
    child = Category.objects.create(name="Acrylic", parent=category)
    leaf = Category.objects.create(name="Glazes", parent=child)
    category.parent = category if direct else leaf
    with pytest.raises(ValidationError):
        category.save()
    category.refresh_from_db()
    assert category.parent_id is None


def test_parent_category_cannot_be_deleted_while_in_use(category):
    Category.objects.create(name="Acrylic", parent=category)
    with pytest.raises(ProtectedError):
        category.delete()


# EX-019. A draft can be saved before optional product data are available.
def test_minimal_paint_keeps_its_identity_through_publication_and_archive(paint):
    paint.save()
    assert isinstance(paint.pk, UUID)
    assert paint.status == Paint.Status.DRAFT
    assert paint.price_eur is None
    assert paint.paint_range is None
    assert not paint.families.exists()
    key, created = paint.pk, paint.created_at
    family = ColourFamily.objects.create(name="Metallic", name_fr="Métallique")
    paint.families.add(family)
    for status in (Paint.Status.PUBLISHED, Paint.Status.ARCHIVED):
        paint.status = status
        paint.save()
        stored = Paint.objects.get(pk=key)
        assert stored.status == status
        assert stored.created_at == created
        assert timezone.is_aware(stored.created_at)
        assert stored.updated_at >= created
        assert stored.families.get() == family


@pytest.mark.parametrize(
    "field, value",
    [
        ("name", "  "),
        ("brand", None),
        ("category", None),
        ("source", "  "),
        ("status", "undocumented"),
        ("volume_ml", Decimal("0")),
        ("volume_ml", Decimal("-1")),
        ("hex_colour", "red"),
        ("hex_colour", "#00ffGG"),
        ("source_url", "http://example.com/paint"),
    ],
)
def test_product_validation_rejects_bad_data(paint, field, value):
    setattr(paint, field, value)
    with pytest.raises(ValidationError):
        paint.full_clean()


def test_paint_rejects_another_brands_range(paint):
    other = Brand.objects.create(name="Stellar Forge")
    paint.paint_range = PaintRange.objects.create(brand=other, name="Essentials")
    with pytest.raises(ValidationError):
        paint.save()


def test_range_reassignment_cannot_break_an_existing_paint(paint):
    line = PaintRange.objects.create(brand=paint.brand, name="Essentials")
    paint.paint_range = line
    paint.save()
    line.brand = Brand.objects.create(name="Stellar Forge")
    with pytest.raises(ValidationError):
        line.save()
    line.refresh_from_db()
    assert line.brand_id == paint.brand_id


def test_reference_uniqueness_is_scoped_to_the_brand(paint):
    paint.reference = "LC-005"
    paint.save()
    other = Brand.objects.create(name="Stellar Forge")
    values = dict(name="Aurora", category=paint.category, source=paint.source)
    Paint.objects.create(brand=other, reference="LC-005", **values)
    with pytest.raises(IntegrityError), transaction.atomic():
        Paint.objects.bulk_create([Paint(brand=paint.brand, reference="lc-005", **values)])


def test_multiple_paints_can_lack_a_reference_and_barcode(paint):
    paint.save()
    second = Paint.objects.create(
        name="Lunar Silver", brand=paint.brand, category=paint.category, source=paint.source,
    )
    assert second.pk != paint.pk


@pytest.mark.parametrize("code", ["01010107", "012345678905", "1278900000010"])
def test_valid_barcode_keeps_its_digits(paint, code):
    paint.barcode = code
    paint.save()
    paint.refresh_from_db()
    assert paint.barcode == code


@pytest.mark.parametrize(
    "code", ["01010108", "012345678906", "1278900000011", "123", "A1010107"],
)
def test_bad_checksum_length_or_character_prevents_saving(paint, code):
    paint.barcode = code
    with pytest.raises(ValidationError):
        paint.save()


def test_barcode_is_unique_even_across_brands(paint):
    paint.barcode = "1278900000010"
    paint.save()
    duplicate = Paint(
        name="Aurora", brand=Brand.objects.create(name="Stellar Forge"),
        category=paint.category, source=paint.source, barcode=paint.barcode,
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        Paint.objects.bulk_create([duplicate])


def test_zero_price_with_provenance_is_distinct_from_unknown(paint):
    paint.price_eur = Decimal("0.00")
    paint.price_source = "https://example.com/price-list"
    paint.price_date = date(2026, 12, 1)
    paint.hex_colour = "#AD754C"
    paint.volume_ml = Decimal("17.5")
    paint.save()
    paint.refresh_from_db()
    assert paint.price_eur == Decimal("0.00")
    assert paint.volume_ml == Decimal("17.5")
    assert paint.hex_colour == "#AD754C"


@pytest.mark.parametrize(
    "field, value",
    [
        ("price_source", ""),
        ("price_date", None),
        ("price_eur", None),
        ("price_eur", Decimal("-0.01")),
    ],
)
def test_price_requires_nonnegative_amount_source_and_date(paint, field, value):
    paint.price_eur = Decimal("4.25")
    paint.price_source = "https://example.com/price-list"
    paint.price_date = date(2026, 12, 1)
    setattr(paint, field, value)
    with pytest.raises(ValidationError):
        paint.full_clean()


# EX-019, EX-055. Archiving retains historical catalogue relationships.
def test_paint_protects_its_relations_after_archiving(paint):
    paint.paint_range = PaintRange.objects.create(brand=paint.brand, name="Essentials")
    paint.status = Paint.Status.ARCHIVED
    paint.save()
    for related in (paint.paint_range, paint.brand):
        related.is_archived = True
        related.save()
    for related in (paint.paint_range, paint.brand, paint.category):
        with pytest.raises(ProtectedError):
            related.delete()
    paint.refresh_from_db()
    assert paint.paint_range.is_archived and paint.brand.is_archived
