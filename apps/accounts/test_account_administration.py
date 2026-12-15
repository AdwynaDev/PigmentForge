from datetime import timedelta

import pytest
from django.contrib.auth.models import Group, Permission
from django.urls import reverse
from django.utils import timezone
from pytest_django.asserts import assertInHTML

from .lifecycle_models import AccountHold
from .session_models import UserSession
from .test_account_accessibility import Page
from .test_account_lifecycle import PASSWORD, make_painter
from .test_lifecycle_step_up import start_sign_in
from .two_factor_models import TwoFactorSettings


pytestmark = pytest.mark.django_db

ACCOUNTS = "view_account_metrics"
LIFECYCLE = "view_lifecycle_metrics"


def permission(codename):
    return Permission.objects.get(
        content_type__app_label="accounts", content_type__model="user", codename=codename,
    )


@pytest.fixture
def panel():
    return reverse("accounts:administration")


@pytest.fixture
def staff():
    user = make_painter("StudioManager")
    user.is_staff = True
    user.save(update_fields=["is_staff"])
    return user


def sign_in(client, user):
    TwoFactorSettings.objects.create(user=user, enabled=True, enabled_at=timezone.now())
    start_sign_in(client, user, "641235")
    response = client.post(reverse("accounts:two_factor_login"), {"code": "641235"})
    assert response.url == reverse("accounts:dashboard")
    assert client.session["_auth_user_id"] == str(user.pk)


def links(client, route):
    response = client.get(reverse("accounts:" + route))
    assert response.status_code == 200
    return [
        attrs.get("href") for tag, attrs in Page(response.content.decode()).elements if tag == "a"
    ]


def test_anonymous_panel_access_redirects_to_login(client, panel):
    for method in (client.get, client.head):
        response = method(panel)
        assert response.status_code == 302 and response.url == reverse("accounts:login")


def test_metrics_permissions_do_not_turn_a_member_into_staff(client, panel):
    user = make_painter("DelegatedPainter")
    user.user_permissions.add(permission(ACCOUNTS), permission(LIFECYCLE))
    sign_in(client, user)
    assert panel not in links(client, "dashboard")
    assert client.get(panel).status_code == 403
    assert client.head(panel).status_code == 403


def test_staff_without_specific_permissions_have_no_panel(client, staff, panel):
    sign_in(client, staff)
    assert panel not in links(client, "dashboard")
    assert client.get(panel).status_code == 403


def test_staff_permissions_do_not_bypass_two_factor_enrollment(client, staff, panel):
    staff.user_permissions.add(permission(ACCOUNTS))
    response = client.post(
        reverse("accounts:login"), {"username": staff.username, "password": PASSWORD},
    )
    assert response.status_code == 302
    assert client.get(panel).url == reverse("accounts:two_factor_settings")


def test_pending_staff_login_has_no_panel_until_otp_is_verified(client, staff, panel):
    staff.user_permissions.add(permission(ACCOUNTS))
    TwoFactorSettings.objects.create(user=staff, enabled=True, enabled_at=timezone.now())
    start_sign_in(client, staff, "641235")
    assert client.get(panel).url == reverse("accounts:login")
    assert client.post(reverse("accounts:two_factor_login"), {"code": "641235"}).url == reverse(
        "accounts:dashboard"
    )
    assert client.get(panel).status_code == 200


@pytest.mark.parametrize("codename", [ACCOUNTS, LIFECYCLE])
@pytest.mark.parametrize("via_group", [False, True])
def test_one_grant_opens_only_the_authorized_section(client, staff, panel, codename, via_group):
    if via_group:
        group = Group.objects.create(name="Studio readers")
        group.permissions.add(permission(codename))
        staff.groups.add(group)
    else:
        staff.user_permissions.add(permission(codename))
    sign_in(client, staff)
    assert panel in links(client, "dashboard")
    assert panel not in links(client, "account_overview")
    response = client.get(panel)
    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    assert response["X-Robots-Tag"] == "noindex, nofollow"
    headings = {attrs.get("id") for tag, attrs in Page(response.content.decode()).elements if tag == "h2"}
    assert ("accounts-heading" in headings) == (codename == ACCOUNTS)
    assert ("lifecycle-heading" in headings) == (codename == LIFECYCLE)
    assert response.context["account_metrics"] == (
        {"total": 1, "verified_active": 1, "unverified_inactive": 0, "with_two_factor": 1}
        if codename == ACCOUNTS else None
    )
    assert response.context["lifecycle_metrics"] == (
        {"deactivated": 0, "cancellable": 0, "awaiting_review": 0}
        if codename == LIFECYCLE else None
    )
    head = client.head(panel)
    assert head.status_code == 200 and not head.content


@pytest.mark.parametrize("count", [0, 2])
def test_panel_displays_unverified_inactive_count(client, staff, panel, count):
    staff.user_permissions.add(permission(ACCOUNTS))
    sign_in(client, staff)
    for index in range(count):
        pending = make_painter(f"PendingPainter{index}")
        pending.is_active = False
        pending.email_verified_at = None
        pending.save(update_fields=["is_active", "email_verified_at"])

    response = client.get(panel, HTTP_ACCEPT_LANGUAGE="en")
    assert response.status_code == 200
    assertInHTML(
        "<dt>Inactive accounts without a verified email address</dt>"
        f"<dd>{count}</dd>",
        response.content.decode(),
        count=1,
    )


def test_direct_and_group_grants_accumulate_and_revocation_applies_immediately(client, staff, panel):
    group = Group.objects.create(name="Lifecycle readers")
    group.permissions.add(permission(LIFECYCLE))
    staff.groups.add(group)
    staff.user_permissions.add(permission(ACCOUNTS))
    sign_in(client, staff)
    both = client.get(panel)
    assert both.context["account_metrics"]["total"] == 1
    assert both.context["lifecycle_metrics"]["deactivated"] == 0

    staff.user_permissions.remove(permission(ACCOUNTS))
    limited = client.get(panel)
    assert limited.context["account_metrics"] is None
    assert limited.context["lifecycle_metrics"]["deactivated"] == 0
    assert panel in links(client, "dashboard")

    group.permissions.remove(permission(LIFECYCLE))
    assert client.get(panel).status_code == 403
    assert panel not in links(client, "dashboard")


def create_hold(name, *, days_ago, deletion):
    user = make_painter(name)
    user.is_active = False
    user.save(update_fields=["is_active"])
    created = timezone.now() - timedelta(days=days_ago)
    return AccountHold.objects.create(
        user=user,
        kind="deletion_requested" if deletion else "deactivated",
        created_at=created,
        delete_after=created + timedelta(days=30) if deletion else None,
        binding_hash="a" * 64, code_hash="b" * 64,
        code_sent_at=created, code_expires_at=created + timedelta(minutes=15),
    )


def test_superuser_gets_aggregates_without_member_data_or_internal_secrets(client, staff, panel):
    staff.is_superuser = True
    staff.save(update_fields=["is_superuser"])
    sign_in(client, staff)
    assert panel in links(client, "dashboard")
    assert panel not in links(client, "account_overview")

    member = make_painter("PrivateStudioMember")
    TwoFactorSettings.objects.create(user=member, enabled=False)
    pending = make_painter("AwaitingVerification")
    pending.is_active = False
    pending.email_verified_at = None
    pending.save(update_fields=["is_active", "email_verified_at"])
    holds = [
        create_hold("QuietPainter", days_ago=50, deletion=False),
        create_hold("RecentRequest", days_ago=2, deletion=True),
        create_hold("OlderRequest", days_ago=31, deletion=True),
    ]
    TwoFactorSettings.objects.create(user=holds[0].user, enabled=True, enabled_at=timezone.now())
    response = client.get(panel)
    assert response.status_code == 200
    assert response.context["account_metrics"] == {
        "total": 6, "verified_active": 2, "unverified_inactive": 1, "with_two_factor": 1,
    }
    assert response.context["lifecycle_metrics"] == {
        "deactivated": 1, "cancellable": 1, "awaiting_review": 1,
    }

    html = response.content.decode()
    for user in [member, pending, *(hold.user for hold in holds)]:
        assert user.username not in html and user.email not in html
        assert user.password not in html
    for hold in holds:
        assert hold.code_hash not in html and hold.binding_hash not in html
        assert str(hold.nonce) not in html
    assert UserSession.objects.get(user=staff).session_key_hash not in html
    assert client.session.session_key not in html


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_authorized_panel_is_read_only(client, staff, panel, method):
    staff.user_permissions.add(permission(ACCOUNTS), permission(LIFECYCLE))
    sign_in(client, staff)
    response = client.generic(method, panel)
    assert response.status_code == 405
    assert set(response["Allow"].replace(" ", "").split(",")) == {"GET", "HEAD"}


@pytest.mark.parametrize("change", ["revoked", "inactive", "unverified", "new_otp_configuration"])
def test_existing_access_ends_when_security_prerequisites_change(client, staff, panel, change):
    staff.user_permissions.add(permission(ACCOUNTS))
    sign_in(client, staff)
    assert client.get(panel).status_code == 200
    if change == "revoked":
        UserSession.objects.filter(user=staff).update(revoked_at=timezone.now())
    elif change == "inactive":
        staff.is_active = False
        staff.save(update_fields=["is_active"])
    elif change == "unverified":
        staff.email_verified_at = None
        staff.save(update_fields=["email_verified_at"])
    else:
        TwoFactorSettings.objects.filter(user=staff).update(enabled_at=timezone.now())
    response = client.get(panel)
    assert response.status_code == 302
    assert response.url == reverse("accounts:login")
