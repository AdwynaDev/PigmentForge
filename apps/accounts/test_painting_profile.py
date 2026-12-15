from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .profile_models import UserProfile


pytestmark = pytest.mark.django_db

BIO = "I paint copper armour."
COUNTRY = "France"
WEBSITE = "https://studio.example.com/gallery"


def make_user(name):
    return get_user_model().objects.create_user(
        username=name,
        email=f"{name.lower()}@example.com",
        password="the forge awakens beneath distant stars",
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def owner():
    return make_user("BronzePainter")


@pytest.fixture
def editor(client, owner):
    client.force_login(owner)
    return client


def details(**changes):
    return {
        "bio": BIO,
        "country": COUNTRY,
        "website": WEBSITE,
        "revision": 0,
        **changes,
    }


def save_profile(editor, owner, **changes):
    response = editor.post(reverse("accounts:profile_edit"), details(**changes))
    assert response.status_code == 302
    return UserProfile.objects.get(user=owner)


def change_sharing(editor, profile, action):
    response = editor.post(
        reverse("accounts:profile_sharing"),
        {"action": action, "revision": profile.revision},
    )
    assert response.status_code == 302
    profile.refresh_from_db()


def share_url(profile):
    assert profile.public_id is not None
    return reverse("accounts:shared_profile", kwargs={"public_id": profile.public_id})


def test_anonymous_visitor_cannot_edit_or_publish(client):
    edit = reverse("accounts:profile_edit")
    sharing = reverse("accounts:profile_sharing")
    assert client.get(edit).status_code == 302
    assert client.post(edit, details()).status_code == 302
    assert client.post(sharing, {"action": "publish", "revision": 0}).status_code == 302
    assert not UserProfile.objects.exists()


def test_viewing_editor_does_not_create_a_profile(editor, owner):
    response = editor.get(reverse("accounts:profile_edit"))
    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    assert not UserProfile.objects.filter(user=owner).exists()
    assert editor.get(reverse("accounts:profile_sharing")).status_code == 405


def test_both_writes_require_csrf(editor, owner):
    profile = save_profile(editor, owner)
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(owner)
    edit = browser.post(
        reverse("accounts:profile_edit"),
        details(bio="Should not be saved", revision=profile.revision),
    )
    publish = browser.post(
        reverse("accounts:profile_sharing"),
        {"action": "publish", "revision": profile.revision},
    )
    assert edit.status_code == publish.status_code == 403
    profile.refresh_from_db()
    assert profile.bio == BIO
    assert profile.public_id is None


def test_private_by_default_and_cannot_write_another_account(editor, owner):
    other = make_user("SilverPainter")
    profile = save_profile(
        editor, owner, bio="A" * 500, country="B" * 80,
        user_id=other.pk, public_id=str(uuid4()), is_staff="on", show_website="on",
    )
    assert profile.bio == "A" * 500
    assert profile.country == "B" * 80
    assert profile.website == WEBSITE
    assert profile.public_id is None
    assert not any((profile.show_initials, profile.show_bio, profile.show_country, profile.show_website))
    assert not UserProfile.objects.filter(user=other).exists()
    owner.refresh_from_db()
    assert not owner.is_staff


@pytest.mark.parametrize(("field", "value"), [
    ("bio", "b" * 501),
    ("country", "c" * 81),
    ("website", "http://studio.example.com"),
    ("website", "studio.example.com"),
    ("website", "https://name:password@studio.example.com/"),
    ("website", "javascript:alert(1)"),
])
def test_invalid_profile_edit_preserves_saved_data(editor, owner, field, value):
    profile = save_profile(editor, owner)
    data = details(revision=profile.revision, **{field: value})
    response = editor.post(reverse("accounts:profile_edit"), data)
    assert response.status_code == 200
    assert field in response.context["form"].errors
    profile.refresh_from_db()
    assert (profile.bio, profile.country, profile.website) == (BIO, COUNTRY, WEBSITE)


def test_stale_tab_cannot_overwrite_or_publish_newer_details(editor, owner):
    profile = save_profile(editor, owner)
    old_revision = profile.revision
    save_profile(editor, owner, revision=old_revision, bio="Latest edit")
    stale_edit = editor.post(reverse("accounts:profile_edit"), details(revision=old_revision))
    stale_publish = editor.post(
        reverse("accounts:profile_sharing"),
        {"action": "publish", "revision": old_revision},
    )
    assert stale_edit.status_code == stale_publish.status_code == 409
    profile.refresh_from_db()
    assert profile.bio == "Latest edit"
    assert profile.public_id is None


def test_unchecking_every_field_keeps_saved_details_private(editor, owner):
    profile = save_profile(
        editor, owner, visible=["initials", "bio", "country", "website"],
    )
    assert profile.show_initials
    assert profile.public_id is None
    profile = save_profile(editor, owner, revision=profile.revision)
    assert not profile.show_initials
    assert not profile.show_bio
    assert not profile.show_country
    assert not profile.show_website
    assert (profile.bio, profile.country, profile.website) == (BIO, COUNTRY, WEBSITE)
    assert profile.public_id is None


def test_only_selected_fields_reach_visitors_and_other_members(editor, owner):
    profile = save_profile(editor, owner, visible=["bio"])
    assert profile.public_id is None
    change_sharing(editor, profile, "publish")
    url = share_url(profile)
    visitor = Client()
    member = Client()
    member.force_login(make_user("CopperPainter"))
    for browser in (visitor, member):
        response = browser.get(url)
        assert response.status_code == 200
        assert owner.username.encode() in response.content
        assert BIO.encode() in response.content
        for hidden in (owner.email, COUNTRY, WEBSITE):
            assert hidden.encode() not in response.content
        assert "no-store" in response["Cache-Control"]
        assert "noindex" in response["X-Robots-Tag"]
        assert response["Referrer-Policy"] == "same-origin"
    assert visitor.head(url).status_code == 200
    assert visitor.post(url, {}).status_code == 405


def test_public_bio_is_plain_text_and_website_requires_opt_in(editor, owner):
    profile = save_profile(
        editor, owner, bio="<b>Hand painted</b>", visible=["bio", "website"],
    )
    change_sharing(editor, profile, "publish")
    response = Client().get(share_url(profile))
    assert response.status_code == 200
    assert b"<b>Hand painted</b>" not in response.content
    assert b"&lt;b&gt;Hand painted&lt;/b&gt;" in response.content
    assert WEBSITE.encode() in response.content


def test_unpublish_revokes_old_url_even_after_republication(editor, owner):
    profile = save_profile(editor, owner, visible=["country"])
    change_sharing(editor, profile, "publish")
    visitor = Client()
    original = share_url(profile)
    assert COUNTRY.encode() in visitor.get(original).content
    change_sharing(editor, profile, "unpublish")
    assert profile.public_id is None
    assert visitor.get(original).status_code == 404
    change_sharing(editor, profile, "publish")
    assert share_url(profile) != original
    assert visitor.get(original).status_code == 404
    assert visitor.get(share_url(profile)).status_code == 200


@pytest.mark.parametrize("changes", [{"is_active": False}, {"email_verified_at": None}])
def test_account_losing_eligibility_hides_shared_page(editor, owner, changes):
    profile = save_profile(editor, owner, visible=["bio"])
    change_sharing(editor, profile, "publish")
    url = share_url(profile)
    get_user_model().objects.filter(pk=owner.pk).update(**changes)
    response = Client().get(url)
    assert response.status_code == 404
    assert BIO.encode() not in response.content
    assert owner.email.encode() not in response.content


def test_account_links_to_private_editor_and_preview_matches_public_card(editor, owner):
    overview = editor.get(reverse("accounts:account_overview"))
    assert overview.status_code == 200
    assert reverse("accounts:profile_edit").encode() in overview.content
    profile = save_profile(editor, owner, visible=["initials", "country"])
    preview = editor.get(reverse("accounts:profile_edit"))
    assert preview.context["initials"] == "BP"
    assert preview.context["card"] == {
        "username": owner.username,
        "initials": "BP",
        "country": COUNTRY,
    }
    assert b'value="publish"' in preview.content
    change_sharing(editor, profile, "publish")
    public = Client().get(share_url(profile))
    assert public.context["card"] == preview.context["card"]
    assert b'value="unpublish"' in editor.get(reverse("accounts:profile_edit")).content


def test_cannot_publish_unsaved_or_invalid_profile(editor):
    sharing = reverse("accounts:profile_sharing")
    assert editor.post(sharing, {"revision": 0, "action": "publish"}).status_code == 409
    assert editor.post(sharing, {"action": "publish"}).status_code == 400
    assert editor.post(sharing, {"revision": 0, "action": "unknown"}).status_code == 400
    assert not UserProfile.objects.exists()


def test_visibility_update_hides_fields_without_changing_shared_link(editor, owner):
    profile = save_profile(editor, owner, visible=["bio", "website"])
    change_sharing(editor, profile, "publish")
    url = share_url(profile)
    visitor = Client()
    assert BIO.encode() in visitor.get(url).content
    profile = save_profile(editor, owner, revision=profile.revision, visible=["country"])
    assert share_url(profile) == url
    response = visitor.get(url)
    assert response.status_code == 200
    assert COUNTRY.encode() in response.content
    assert BIO.encode() not in response.content
    assert WEBSITE.encode() not in response.content
