from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, urljoin, urlsplit

import pytest
from django.urls import reverse

from apps.accounts.preference_models import AccountPreferences
from apps.accounts.test_account_accessibility import Page
from apps.accounts.test_account_lifecycle import make_painter

from .models import Brand, Category, ColourFamily, Paint, PaintRange


pytestmark = pytest.mark.django_db


@pytest.fixture
def member(client):
    user = make_painter("CataloguePainter")
    client.force_login(user)
    return user


@pytest.fixture
def index():
    return reverse("catalog:index")


def detail(paint):
    return reverse("catalog:detail", args=[paint.pk])


def links(response):
    for tag, attrs in Page(response.content.decode()).elements:
        if tag == "a" and attrs.get("href"):
            yield urlsplit(urljoin(response.wsgi_request.path, attrs["href"]))


def results(response):
    assert response.status_code == 200
    return list(response.context["page_obj"])


@pytest.fixture
def paint():
    brand = Brand.objects.create(name="Horizon Paints")
    series = PaintRange.objects.create(brand=brand, name="Nightfall")
    category = Category.objects.create(name="Fine glazes", name_fr="Glacis fins")
    family = ColourFamily.objects.create(name="Pine green", name_fr="Vert sapin")
    item = Paint.objects.create(
        name="Jade Reef", reference="HR-012", brand=brand, paint_range=series,
        category=category, source="https://example.com/colour", status=Paint.Status.PUBLISHED,
    )
    item.families.add(family)
    return item


def another(paint, name, **values):
    fields = {
        "name": name, "brand": paint.brand, "category": paint.category,
        "source": paint.source, "status": Paint.Status.PUBLISHED,
    }
    return Paint.objects.create(**{**fields, **values})


# EX-002, EX-019 — the shared catalogue is for signed-in members only.
def test_guest_has_no_navigation_or_direct_access(client, index, paint):
    assert index not in [link.path for link in links(client.get(reverse("core:home")))]
    for url in (index, detail(paint)):
        for method in (client.get, client.head):
            response = method(url)
            assert response.status_code == 302 and response.url == reverse("accounts:login")


def test_member_can_follow_dashboard_and_catalogue_links(client, member, index, paint):
    dashboard = client.get(reverse("accounts:dashboard"))
    assert [link.path for link in links(dashboard)].count(index) >= 2
    listing = client.get(index)
    assert detail(paint) in [link.path for link in links(listing)]
    product = client.get(detail(paint))
    assert index in [link.path for link in links(product)]
    for text in (paint.name, paint.reference, paint.brand.name, paint.paint_range.name):
        assert text in product.content.decode()


def test_catalogue_is_read_only_and_uncached(client, member, index, paint):
    for url in (index, detail(paint)):
        for method in (client.get, client.head):
            response = method(url)
            assert response.status_code == 200
            assert "no-store" in response["Cache-Control"]
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            assert client.generic(method, url).status_code == 405


def test_staff_cannot_skip_two_factor_enrolment(client, member, index, paint):
    member.is_staff = True
    member.save(update_fields=["is_staff"])
    for url in (index, detail(paint)):
        assert client.get(url).url == reverse("accounts:two_factor_settings")


@pytest.mark.parametrize("status", [Paint.Status.DRAFT, Paint.Status.ARCHIVED])
def test_unpublished_paint_stays_hidden(client, member, index, paint, status):
    hidden = another(paint, "Secret shade", reference="ZZ-801", status=status)
    response = client.get(index, {"status": status})
    assert results(response) == [paint]
    assert hidden.name not in response.content.decode()
    assert results(client.get(index, {"q": hidden.reference})) == []
    assert client.get(detail(hidden)).status_code == 404


@pytest.mark.parametrize("relation", ["brand", "paint_range"])
def test_archived_brand_or_range_hides_paint(client, member, index, paint, relation):
    archived = getattr(paint, relation)
    archived.is_archived = True
    archived.save()
    assert results(client.get(index, {"q": paint.name})) == []
    assert client.get(detail(paint)).status_code == 404
    assert Paint.objects.filter(pk=paint.pk).exists()


def test_product_names_are_rendered_as_text_on_both_pages(client, member, index, paint):
    paint.name = "Linen & <Ochre>"
    paint.save()
    for url in (index, detail(paint)):
        html = client.get(url).content.decode()
        assert "Linen &amp; &lt;Ochre&gt;" in html
        assert "<Ochre>" not in html


def test_account_language_controls_category_and_family_labels(client, member, index, paint):
    prefs = AccountPreferences.objects.create(user=member, language="fr")
    for url in (index, detail(paint)):
        response = client.get(url, HTTP_ACCEPT_LANGUAGE="en")
        assert response["Content-Language"] == "fr"
        assert "Glacis fins" in response.content.decode()
        assert "Vert sapin" in response.content.decode()
    prefs.language = "en"
    prefs.save(update_fields=["language"])
    response = client.get(detail(paint), HTTP_ACCEPT_LANGUAGE="fr")
    assert response["Content-Language"] == "en"
    assert "Fine glazes" in response.content.decode()
    assert "Pine green" in response.content.decode()


# EX-034 — each word may match a different field of the same product.
@pytest.mark.parametrize("query", ["aDe", "hoRIZ", "gHtFa", "r-01", "  REEF   night  012 "])
def test_partial_case_insensitive_search(client, member, index, paint, query):
    another(paint, "Ruby", brand=Brand.objects.create(name="Daylight"))
    assert results(client.get(index, {"q": query})) == [paint]


def test_search_terms_cannot_be_split_across_products(client, member, index, paint):
    another(paint, "Ruby")
    assert results(client.get(index, {"q": "jade ruby"})) == []


# EX-035, EX-037 — OR within one dimension, AND between dimensions.
def test_cumulative_filters_do_not_duplicate_results(client, member, index, paint):
    green = paint.families.get()
    blue = ColourFamily.objects.create(name="Deep blue")
    paint.families.add(blue)
    other = another(paint, "Reef foam", paint_range=paint.paint_range)
    other.families.add(blue)
    sand = another(paint, "Reef sand", paint_range=paint.paint_range)
    another(paint, "Reef sky").families.add(blue)
    another(paint, "Open sea", paint_range=paint.paint_range).families.add(green)
    filters = {
        "q": "reef", "brand": paint.brand_id, "range": paint.paint_range_id,
        "family": [green.pk, blue.pk], "sort": "name",
    }
    assert results(client.get(index, filters)) == [paint, other]
    assert results(client.get(index, {**filters, "family": green.pk})) == [paint]
    assert results(client.get(index, {"family": "unknown"})) == [sand]
    assert len(results(client.get(index))) == 5


def test_category_includes_all_descendants_and_unknown_id_never_resets_filter(
    client, member, index, paint,
):
    child = Category.objects.create(parent=paint.category, name="Inks")
    leaf = Category.objects.create(parent=child, name="Silk inks")
    ink = another(paint, "Lime", category=leaf)
    separate = Category.objects.create(name="Primers")
    base = another(paint, "Oxide", category=separate)
    assert results(client.get(index, {"category": paint.category_id})) == [paint, ink]
    assert results(client.get(index, {"category": [child.pk, separate.pk]})) == [ink, base]
    removed = Category.objects.create(name="Deleted category")
    key = removed.pk
    removed.delete()
    assert results(client.get(index, {"category": key})) == []


@pytest.mark.parametrize("sort", ["name", "brand", "reference"])
def test_sort_direction_applies_to_requested_field(client, member, index, paint, sort):
    ruby = another(paint, "Ruby", brand=Brand.objects.create(name="Daylight"), reference="ZZ-003")
    ash = another(paint, "Ash", brand=Brand.objects.create(name="Luna"), reference="SL-008")
    expected = {
        "name": [ash, paint, ruby],
        "brand": [ruby, paint, ash],
        "reference": [paint, ash, ruby],
    }[sort]
    assert results(client.get(index, {"sort": sort})) == expected
    assert results(client.get(index, {"sort": "-" + sort})) == expected[::-1]


def test_price_sort_distinguishes_zero_from_unknown(client, member, index, paint):
    source = {"price_date": date(2026, 12, 1), "price_source": "https://example.com/prices"}
    free = another(paint, "Gift", price_eur=Decimal("0.00"), **source)
    paid = another(paint, "Sample", price_eur=Decimal("2.80"), **source)
    assert results(client.get(index, {"sort": "price"})) == [free, paid, paint]
    assert results(client.get(index, {"sort": "-price"})) == [paid, free, paint]


# EX-036, EX-091, EX-099 — verify the actual next link, not just the first page.
@pytest.mark.parametrize("view", ["grid", "list"])
def test_page_link_preserves_repeated_filters_and_stable_order(client, member, index, paint, view):
    second = Brand.objects.create(name="Granite")
    items = [another(paint, f"Shade {i:02}", reference=f"S-{i:02}") for i in range(26)]
    items.append(another(paint, "Shade 26", brand=second))
    query = {
        "q": "shade", "sort": "-brand", "view": view, "size": "25",
        "brand": [str(paint.brand_id), str(second.pk)],
    }
    first = client.get(index, query)
    first_items = results(first)
    assert len(first_items) == 25
    assert first_items == results(client.get(index, query))
    assert all(item.brand_id == paint.brand_id for item in first_items)
    paths = {link.path for link in links(first)}
    assert all(detail(item) in paths for item in first_items)
    page_two = next(
        link for link in links(first)
        if link.path == index and parse_qs(link.query).get("page") == ["2"]
    )
    params = parse_qs(page_two.query)
    assert sorted(params["brand"]) == sorted(query["brand"])
    for key in ("q", "sort", "view"):
        assert params[key] == [query[key]]
    last_items = results(client.get(page_two.geturl()))
    assert len(last_items) == 2 and last_items[-1].brand_id == second.pk
    assert set(first_items + last_items) == set(items)


def test_saved_page_size_can_be_overridden_without_changing_preferences(client, member, index):
    assert client.get(index).context["page_obj"].paginator.per_page == 25
    prefs = AccountPreferences.objects.create(user=member, page_size=50)
    assert client.get(index).context["page_obj"].paginator.per_page == 50
    for size in (25, 50, 100):
        response = client.get(index, {"size": size})
        assert response.context["page_obj"].paginator.per_page == size
    prefs.refresh_from_db()
    assert prefs.page_size == 50


def test_oversized_page_size_never_removes_the_server_limit(client, member, index):
    response = client.get(index, {"size": "1000000"})
    assert response.status_code in (200, 400)
    if response.status_code == 200:
        assert response.context["page_obj"].paginator.per_page in (25, 50, 100)


def test_filter_choices_include_no_unpublished_metadata(client, member, index, paint):
    brand = Brand.objects.create(name="Hidden brand")
    category = Category.objects.create(name="Hidden category")
    line = PaintRange.objects.create(brand=brand, name="Hidden range")
    draft = another(paint, "Hidden paint", brand=brand, paint_range=line,
                    category=category, status=Paint.Status.DRAFT)
    draft.families.add(ColourFamily.objects.create(name="Hidden family"))
    response = client.get(index)
    assert results(response) == [paint]
    assert "Hidden" not in response.content.decode()


def test_detail_return_preserves_search_but_drops_unrelated_parameters(client, member, index, paint):
    response = client.get(detail(paint), {"q": "Jade", "sort": "brand", "unrelated": "extra"})
    back = next(link for link in links(response) if link.fragment == f"paint-{paint.pk}")
    assert back.path == index
    params = parse_qs(back.query)
    assert params["q"] == ["Jade"] and params["sort"] == ["brand"]
    assert "unrelated" not in params


@pytest.mark.parametrize("q", ["green " * 13, "x" * 121])
def test_long_queries_show_an_error_without_listing_all_paints(client, member, index, paint, q):
    response = client.get(index, {"q": q})
    assert not results(response)
    assert 'role="alert"' in response.content.decode()


def test_query_count_does_not_grow_per_paint(client, member, index, paint):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    client.get(index)
    with CaptureQueriesContext(connection) as first:
        assert len(results(client.get(index))) == 1
    family = paint.families.get()
    for i in range(10):
        another(paint, f"Green {i}", paint_range=paint.paint_range).families.add(family)
    with CaptureQueriesContext(connection) as many:
        assert len(results(client.get(index))) == 11
    # Ignore the session middleware, whose activity timestamps can trigger a write.
    def catalogue_queries(captured):
        return [query for query in captured if '"catalog_' in query["sql"]]

    assert len(catalogue_queries(many)) == len(catalogue_queries(first))
