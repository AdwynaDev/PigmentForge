from datetime import timedelta

import pytest
from django.contrib.auth.models import AnonymousUser, Group
from django.urls import reverse
from django.utils.translation import override

from .account_roles import account_role_labels
from .preference_models import AccountPreferences
from .session_policy import get_session_policy, is_privileged_user
from .test_account_administration import sign_in
from .test_account_lifecycle import PASSWORD, make_painter


pytestmark = pytest.mark.django_db


def add_group(user, name):
    user.groups.add(Group.objects.get_or_create(name=name)[0])


def test_anonymous_and_inactive_accounts_have_no_privileged_label():
    user = make_painter("RetiredPainter")
    add_group(user, "Administrators")
    user.is_active = False
    with override("en"):
        assert account_role_labels(AnonymousUser()) == ("Guest",)
        assert account_role_labels(user) == ()


def test_internal_groups_are_private_and_keep_standard_session_limits(client):
    user = make_painter("PainterMember")
    add_group(user, "Unlisted internal group")
    assert not is_privileged_user(user)
    assert get_session_policy(user, remember_me=True).remember_me
    client.force_login(user)
    response = client.get(reverse("accounts:account_overview"), HTTP_ACCEPT_LANGUAGE="en")
    assert response.status_code == 200
    assert "Unlisted internal group" not in response.content.decode()
    assert "<dd>Member</dd>" in response.content.decode()


def test_roles_accumulate_in_stable_order_without_implicitly_granting_rights():
    user = make_painter("CatalogueTeam")
    for group in ("CatalogManagers", "Administrators", "Moderators"):
        add_group(user, group)
    with override("en"):
        assert account_role_labels(user) == ("Administrator", "Moderator", "Catalogue manager")
    user.refresh_from_db()
    assert not user.is_staff and not user.is_superuser
    assert not user.has_perm("accounts.view_account_metrics")
    assert not user.has_perm("accounts.view_lifecycle_metrics")


def test_staff_flag_alone_does_not_claim_an_administrator_role():
    user = make_painter("AssistantPainter")
    user.is_staff = True
    with override("en"):
        assert account_role_labels(user) == ("Staff member",)
        add_group(user, "Administrators")
        assert account_role_labels(user) == ("Administrator",)


@pytest.mark.parametrize("group", ["CatalogManagers", "Moderators", "Administrators"])
def test_privileged_group_session_limits_and_mandatory_enrollment(client, group):
    user = make_painter("TrustedPainter")
    add_group(user, group)
    policy = get_session_policy(user, remember_me=True)
    assert policy.idle_timeout == timedelta(minutes=30)
    assert policy.absolute_timeout == timedelta(hours=12)
    assert policy.remember_me is False
    response = client.post(reverse("accounts:login"), {
        "username": user.username, "password": PASSWORD, "remember_me": "on",
    })
    assert response.status_code == 302
    assert client.session["_auth_user_id"] == str(user.pk)
    assert client.get(reverse("accounts:dashboard")).url == reverse("accounts:two_factor_settings")


def test_catalogue_manager_has_no_admin_access_after_two_factor_login(client):
    user = make_painter("ColourCurator")
    add_group(user, "CatalogManagers")
    AccountPreferences.objects.create(user=user, language="fr")
    sign_in(client, user)
    overview = client.get(reverse("accounts:account_overview"))
    assert overview.status_code == 200
    assert "Gestionnaire du catalogue" in overview.content.decode()
    assert not overview.context["allow_account_hold"]
    assert client.get(reverse("accounts:administration")).status_code == 403
    assert not client.get(reverse("accounts:dashboard")).context["show_administration"]


@pytest.mark.parametrize("lang, title, role, section", [
    ("fr", "Administration du site", "Super-administrateur", "Comptes et sécurité des connexions"),
    ("en", "Site administration", "Super administrator", "Accounts and sign-in security"),
])
def test_admin_panel_uses_account_language(client, lang, title, role, section):
    user = make_painter("ForgeOwner")
    user.is_staff = user.is_superuser = True
    user.save(update_fields=["is_staff", "is_superuser"])
    AccountPreferences.objects.create(user=user, language=lang)
    sign_in(client, user)
    assert role in client.get(reverse("accounts:account_overview")).content.decode()
    assert title in client.get(reverse("accounts:dashboard")).content.decode()
    panel = client.get(reverse("accounts:administration"))
    assert panel.status_code == 200
    assert f"<h1>{title}</h1>" in panel.content.decode()
    assert section in panel.content.decode()
