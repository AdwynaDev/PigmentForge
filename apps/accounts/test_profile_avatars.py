from io import BytesIO

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .profile_models import ProfileAvatar, UserProfile


pytestmark = pytest.mark.django_db


def make_painter(name):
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
    return make_painter("JadePainter")


@pytest.fixture
def editor(client, owner):
    client.force_login(owner)
    return client


def upload():
    data = BytesIO()
    with Image.new("RGB", (380, 280), "teal") as image:
        image.save(data, format="PNG")
    return SimpleUploadedFile("portrait.png", data.getvalue(), content_type="image/png")


def change(editor, profile, action, **fields):
    previous = profile.revision
    url = reverse("accounts:avatar_settings")
    response = editor.post(url, {"action": action, "revision": previous, **fields})
    assert response.status_code == 302
    assert response.url == url
    profile.refresh_from_db()
    assert profile.revision == previous + 1


def share(editor, profile, action):
    response = editor.post(
        reverse("accounts:profile_sharing"),
        {"action": action, "revision": profile.revision},
    )
    assert response.status_code == 302
    profile.refresh_from_db()


def public_image(profile):
    return reverse("accounts:shared_avatar_image", kwargs={"public_id": profile.public_id})


def public_card(profile):
    return reverse("accounts:shared_profile", kwargs={"public_id": profile.public_id})


@pytest.fixture
def published(editor, owner):
    profile = UserProfile.objects.create(user=owner, bio="Jade and gold", show_bio=True)
    change(editor, profile, "preset", preset="copper-drop")
    share(editor, profile, "publish")
    change(editor, profile, "show")
    return profile


def assert_png_endpoint(browser, url, expected):
    response = browser.get(url)
    assert response.status_code == 200
    assert response["Content-Type"] == "image/png"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert "no-store" in response["Cache-Control"]
    assert response.content == bytes(expected)
    with Image.open(BytesIO(response.content)) as image:
        assert image.format == "PNG"
        assert image.size == (256, 256)
    head = browser.head(url)
    assert head.status_code == 200
    assert not head.content
    assert browser.post(url, {}).status_code == 405


def test_profile_links_to_settings_without_creating_data(editor):
    settings_url = reverse("accounts:avatar_settings")
    profile_page = editor.get(reverse("accounts:profile_edit"))
    assert settings_url.encode() in profile_page.content
    assert b"JP" in profile_page.content
    response = editor.get(settings_url)
    assert response.status_code == editor.head(settings_url).status_code == 200
    assert b"multipart/form-data" in response.content
    assert not UserProfile.objects.exists()
    assert not ProfileAvatar.objects.exists()


def test_anonymous_visitor_cannot_manage_or_read_private_images(client):
    settings_url = reverse("accounts:avatar_settings")
    assert client.get(settings_url).status_code == 302
    assert client.get(reverse("accounts:avatar_image")).status_code == 302
    preset = reverse("accounts:avatar_preset", kwargs={"key": "copper-drop"})
    assert client.get(preset).status_code == 302
    response = client.post(settings_url, {"action": "upload", "image": upload(), "revision": 0})
    assert response.status_code == 302
    assert not UserProfile.objects.exists()


def test_cross_site_writes_cannot_replace_or_remove_an_avatar(owner, published):
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(owner)
    url = reverse("accounts:avatar_settings")
    avatar = ProfileAvatar.objects.get(profile=published)
    for data in ({"action": "upload", "image": upload()}, {"action": "remove"}):
        assert browser.post(url, {"revision": published.revision, **data}).status_code == 403
    assert bytes(ProfileAvatar.objects.get(profile=published).png) == bytes(avatar.png)


def test_first_upload_is_private_and_creates_one_profile(editor, owner):
    url = reverse("accounts:avatar_settings")
    response = editor.post(url, {"revision": 0, "action": "upload", "image": upload()})
    assert response.status_code == 302
    assert response.url == url
    profile = UserProfile.objects.get(user=owner)
    assert profile.revision == 1
    assert profile.public_id is None
    avatar = ProfileAvatar.objects.get(profile=profile)
    assert not avatar.is_visible
    assert_png_endpoint(editor, reverse("accounts:avatar_image"), avatar.png)


def test_preset_preview_is_read_only_and_matches_selection(editor, owner):
    url = reverse("accounts:avatar_preset", kwargs={"key": "copper-drop"})
    preview = editor.get(url)
    assert preview.status_code == editor.head(url).status_code == 200
    assert editor.post(url, {}).status_code == 405
    assert not UserProfile.objects.exists()
    settings_url = reverse("accounts:avatar_settings")
    response = editor.post(
        settings_url, {"revision": 0, "action": "preset", "preset": "copper-drop"},
    )
    assert response.status_code == 302
    avatar = ProfileAvatar.objects.get(profile__user=owner)
    assert not avatar.is_visible
    assert preview.content == bytes(avatar.png)


def test_account_identifiers_cannot_select_someone_elses_avatar(editor, owner):
    other = make_painter("RubyPainter")
    other_profile = UserProfile.objects.create(user=other)
    other_browser = Client()
    other_browser.force_login(other)
    change(other_browser, other_profile, "preset", preset="copper-drop")
    other_image = bytes(ProfileAvatar.objects.get(profile=other_profile).png)
    profile = UserProfile.objects.create(user=owner)
    ids = {"profile_id": other_profile.pk, "user_id": other.pk}
    change(editor, profile, "upload", image=upload(), **ids)
    own_image = bytes(ProfileAvatar.objects.get(profile=profile).png)
    assert own_image != other_image
    assert editor.get(reverse("accounts:avatar_image"), ids).content == own_image
    assert bytes(ProfileAvatar.objects.get(profile=other_profile).png) == other_image


def test_public_card_and_direct_image_follow_visibility(editor, published):
    visitor = Client()
    url = public_image(published)
    card = public_card(published)
    avatar = ProfileAvatar.objects.get(profile=published)
    assert url.encode() in visitor.get(card).content
    assert_png_endpoint(visitor, url, avatar.png)
    change(editor, published, "hide")
    assert url.encode() not in visitor.get(card).content
    assert visitor.get(url).status_code == 404
    assert visitor.head(url).status_code == 404
    assert editor.get(reverse("accounts:avatar_image")).content == bytes(avatar.png)
    change(editor, published, "show")
    assert visitor.get(url).content == bytes(avatar.png)


@pytest.mark.parametrize("action", ["upload", "preset"])
def test_replacement_requires_fresh_consent_without_unpublishing_bio(editor, published, action):
    url = public_image(published)
    previous = bytes(ProfileAvatar.objects.get(profile=published).png)
    fields = {"image": upload()} if action == "upload" else {"preset": "emerald-gem"}
    change(editor, published, action, **fields)
    avatar = ProfileAvatar.objects.get(profile=published)
    assert bytes(avatar.png) != previous
    assert not avatar.is_visible
    assert public_image(published) == url
    visitor = Client()
    assert visitor.get(url).status_code == 404
    page = visitor.get(public_card(published))
    assert b"Jade and gold" in page.content
    assert url.encode() not in page.content


@pytest.mark.parametrize("action", ["upload", "preset"])
def test_invalid_replacement_preserves_visible_image_and_revision(editor, published, action):
    url = reverse("accounts:avatar_settings")
    broken = SimpleUploadedFile("broken.png", b"no pixels", content_type="image/png")
    fields = {"image": broken} if action == "upload" else {"preset": "missing-preset"}
    revision = published.revision
    previous = bytes(ProfileAvatar.objects.get(profile=published).png)
    result = editor.post(url, {"revision": revision, "action": action, **fields})
    assert result.status_code == 400
    published.refresh_from_db()
    assert published.revision == revision
    assert Client().get(public_image(published)).content == previous


def test_stale_avatar_form_cannot_share_a_replacement(editor, published):
    stale = published.revision
    change(editor, published, "upload", image=upload())
    response = editor.post(
        reverse("accounts:avatar_settings"), {"revision": stale, "action": "show"},
    )
    assert response.status_code == 409
    assert not ProfileAvatar.objects.get(profile=published).is_visible
    assert Client().get(public_image(published)).status_code == 404


def test_removing_an_avatar_restores_initials_and_revokes_image_access(editor, published):
    url = public_image(published)
    change(editor, published, "remove")
    assert not ProfileAvatar.objects.filter(profile=published).exists()
    assert b"JP" in editor.get(reverse("accounts:profile_edit")).content
    assert editor.get(reverse("accounts:avatar_image")).status_code == 404
    assert Client().get(url).status_code == 404
    assert Client().get(public_card(published)).status_code == 200


def test_revoking_profile_link_also_revokes_direct_image_url(editor, published):
    url = public_image(published)
    visitor = Client()
    assert visitor.get(url).status_code == 200
    share(editor, published, "unpublish")
    assert visitor.get(url).status_code == 404
    share(editor, published, "publish")
    assert public_image(published) != url
    assert visitor.get(url).status_code == 404


@pytest.mark.parametrize("changes", [{"is_active": False}, {"email_verified_at": None}])
def test_shared_image_requires_an_active_verified_owner(owner, published, changes):
    url = public_image(published)
    visitor = Client()
    assert visitor.get(url).status_code == 200
    get_user_model().objects.filter(pk=owner.pk).update(**changes)
    assert visitor.get(url).status_code == 404
    assert visitor.head(url).status_code == 404
