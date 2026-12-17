"""EX-099: exercise multi-page views against the production Django template tag."""

from urllib.parse import parse_qs, urljoin, urlsplit

import pytest
from django.contrib.auth.models import Permission
from django.urls import reverse

from apps.accounts.test_account_accessibility import Page
from apps.accounts.test_account_administration import sign_in
from apps.accounts.test_account_lifecycle import make_painter

from .models import CatalogChange, PrivatePaint

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("route", ["private_list", "moderation_queue", "manage_history"])
def test_scoped_pagination_preserves_only_page_size(client, route):
    account = make_painter("ScrollPainter")
    if route == "private_list":
        client.force_login(account)
    else:
        account.is_staff = True
        account.save(update_fields=["is_staff"])
        code = "manage_catalog" if route == "manage_history" else "moderate_contributions"
        account.user_permissions.add(
            Permission.objects.get(content_type__app_label="catalog", codename=code)
        )
        sign_in(client, account)
    if route == "manage_history":
        CatalogChange.objects.bulk_create(
            [
                CatalogChange(
                    actor=account,
                    kind="brand",
                    action="create",
                    object_id=i + 1,
                    after={"name": f"Manufacturer {i}"},
                )
                for i in range(26)
            ]
        )
    else:
        reviewing = route == "moderation_queue"
        painter = make_painter("AnotherOwner") if reviewing else account
        PrivatePaint.objects.bulk_create(
            [
                PrivatePaint(
                    owner=painter,
                    name=f"Colour {i}",
                    brand="Canopy",
                    category="Ink",
                    source="Bottle",
                    status="pending" if reviewing else "private",
                )
                for i in range(26)
            ]
        )
    path = reverse("catalog:" + route)
    first = client.get(path, {"size": "25", "owner": "forged", "q": "unrelated"})
    first_page = list(first.context["page_obj"])
    assert len(first_page) == 25
    links = [
        urlsplit(urljoin(path, attrs["href"]))
        for tag, attrs in Page(first.content.decode()).elements
        if tag == "a" and attrs.get("href")
    ]
    next_link = next(link for link in links if parse_qs(link.query).get("page") == ["2"])
    assert parse_qs(next_link.query) == {"page": ["2"], "size": ["25"]}
    second = client.get(next_link.geturl())
    [last] = list(second.context["page_obj"])
    assert last not in first_page
    assert second.context["page_obj"].has_previous()
