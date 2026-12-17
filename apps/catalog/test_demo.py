import json

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse

from apps.accounts.test_account_lifecycle import make_painter

from .management.commands.seed_catalog_demo import SAMPLES, load_samples
from .models import Brand, Category, ColourFamily, Paint, PaintRange


pytestmark = pytest.mark.django_db


@pytest.fixture
def samples():
    return json.loads(SAMPLES.read_text(encoding="utf-8"))


def test_seed_command_is_disabled_outside_development():
    with pytest.raises(CommandError, match="development"):
        call_command("seed_catalog_demo")
    assert not Brand.objects.exists()


def test_samples_do_not_overwrite_or_republish_existing_records(samples):
    assert load_samples(samples) == 17
    assert (Brand.objects.count(), PaintRange.objects.count(), ColourFamily.objects.count()) == (2, 3, 16)
    item = Paint.objects.get(reference="1796")
    item.name = "Studio green"
    item.status = Paint.Status.DRAFT
    item.save()
    item.families.clear()
    assert load_samples(samples) == 0
    item.refresh_from_db()
    assert Paint.objects.count() == 17 and Paint.objects.published().count() == 16
    assert item.name == "Studio green" and item.status == Paint.Status.DRAFT
    assert not item.families.exists()


def test_archived_brand_rolls_back_whole_batch(samples):
    old = Brand.objects.create(name=samples[-1]["brand"], is_archived=True)
    with pytest.raises(CommandError):
        load_samples(samples)
    assert list(Brand.objects.all()) == [old]
    assert not Category.objects.exists() and not Paint.objects.exists()


def test_sample_search_and_back_link(client, samples):
    load_samples(samples)
    client.force_login(make_painter("MiniPainter"))
    index = reverse("catalog:index")
    page = client.get(index, {"q": "kraken 1796"}, HTTP_ACCEPT_LANGUAGE="fr")
    [paint] = list(page.context["page_obj"])
    assert paint.brand.name == "Green Stuff World"
    assert paint.name == "Kraken Green" and paint.volume_ml == 17
    assert "Catalogue de peintures" in page.content.decode()
    assert "Acryliques classiques" in page.content.decode()
    assert "Familles de couleurs" in page.content.decode()
    url = reverse("catalog:detail", args=[paint.pk])
    detail = client.get(url, {"q": "kraken 1796"}, HTTP_ACCEPT_LANGUAGE="fr")
    html = detail.content.decode()
    assert paint.source_url in html and "Retour aux résultats" in html
    assert "q=kraken+1796" in html and paint.hex_colour in html
    assert "17 ml" in html
