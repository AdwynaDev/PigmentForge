import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connections, transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .lifecycle_models import AccountHold
from .notification_models import Notification
from .password_reset_tokens import password_reset_token_generator
from .preference_models import AccountPreferences
from .profile_models import UserProfile
from .security_events import record_security_event
from .security_event_models import SecurityEvent
from .session_models import UserSession
from .two_factor_models import TwoFactorSettings


pytestmark = pytest.mark.django_db

PASSWORD = "the forge awakens beneath distant stars"
CONFIRMED = {"current_password": PASSWORD, "confirm": "on"}
ACTIONS = ("deactivate_account", "delete_account")
Event = SecurityEvent.EventType


def make_painter(name):
    return get_user_model().objects.create_user(
        username=name, email=f"{name.lower()}@example.com", password=PASSWORD,
        is_active=True, email_verified_at=timezone.now(), age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def owner():
    return make_painter("LifecyclePainter")


@pytest.fixture
def editor(client, owner):
    client.force_login(owner)
    return client


def recovery_code(messages, owner):
    codes = [
        code for message in messages if message.to == [owner.email]
        for code in re.findall(r"(?<![0-9])[0-9]{8}(?![0-9])", message.body)
    ]
    assert len(codes) == 1
    return codes[0]


@pytest.fixture
def start_hold(editor, owner, django_capture_on_commit_callbacks, mailoutbox):
    def begin(action="deactivate_account", **extra):
        previous = len(mailoutbox)
        with django_capture_on_commit_callbacks(execute=True):
            response = editor.post(reverse("accounts:" + action), {**CONFIRMED, **extra})
            assert len(mailoutbox) == previous
        assert response.status_code == 302
        assert "_auth_user_id" not in editor.session
        owner.refresh_from_db()
        assert not owner.is_active
        hold = AccountHold.objects.get(user=owner)
        code = recovery_code(mailoutbox[previous:], owner)
        assert hold.code_hash and hold.code_hash != code
        assert hold.created_at < hold.code_expires_at <= hold.created_at + timedelta(minutes=15)
        return hold, code

    return begin


def restore(browser, owner, code, password=PASSWORD):
    return browser.post(
        reverse("accounts:restore_confirm"),
        {"email": owner.email, "code": code, "password": password},
    )


def test_account_actions_require_login_but_recovery_is_public(client):
    for action in ACTIONS:
        url = reverse("accounts:" + action)
        assert client.get(url).url == reverse("accounts:login")
        assert client.post(url, CONFIRMED).url == reverse("accounts:login")
    assert client.get(reverse("accounts:restore_confirm")).status_code == 200
    assert not AccountHold.objects.exists()


def test_all_account_and_recovery_writes_require_csrf(owner):
    browser = Client(enforce_csrf_checks=True)
    assert browser.post(reverse("accounts:restore_request"), {"email": owner.email}).status_code == 403
    assert restore(browser, owner, "12345678").status_code == 403
    browser.force_login(owner)
    for action in ACTIONS:
        assert browser.post(reverse("accounts:" + action), CONFIRMED).status_code == 403
    assert not AccountHold.objects.exists()


@pytest.mark.parametrize("action", ACTIONS)
def test_account_action_requires_correct_password_and_confirmation(editor, owner, action):
    url = reverse("accounts:" + action)
    response = editor.get(url)
    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    for fields in ({"current_password": PASSWORD}, {**CONFIRMED, "current_password": "wrong"}):
        response = editor.post(url, fields)
        assert response.status_code == 200
        assert response.context["form"].errors
    owner.refresh_from_db()
    assert owner.is_active
    assert "_auth_user_id" in editor.session
    assert not AccountHold.objects.exists()


@pytest.mark.parametrize("role", ["is_staff", "is_superuser", "Moderators", "Administrators"])
def test_privileged_users_cannot_place_their_own_account_on_hold(client, owner, role):
    if role.startswith("is_"):
        setattr(owner, role, True)
        owner.save(update_fields=[role])
    else:
        owner.groups.add(Group.objects.get_or_create(name=role)[0])
    TwoFactorSettings.objects.create(user=owner, enabled=True, enabled_at=timezone.now())
    with patch("apps.accounts.two_factor_challenges.generate_two_factor_code", return_value="641235"):
        response = client.post(reverse("accounts:login"), {"username": owner.username, "password": PASSWORD})
    assert response.url == reverse("accounts:two_factor_login")
    assert client.post(response.url, {"code": "641235"}).url == reverse("accounts:dashboard")
    for action in ACTIONS:
        url = reverse("accounts:" + action)
        assert client.get(url).status_code == 403
        assert client.post(url, CONFIRMED).status_code == 403
    assert not AccountHold.objects.exists()


@pytest.mark.parametrize(("action", "kind", "start_event", "end_event"), [
    ("deactivate_account", "deactivated", Event.ACCOUNT_DEACTIVATED, Event.ACCOUNT_REACTIVATED),
    ("delete_account", "deletion_requested", Event.ACCOUNT_DELETION_REQUESTED, Event.ACCOUNT_DELETION_CANCELLED),
])
def test_hold_and_recovery_require_fresh_login_and_never_republish_profile(
    owner, start_hold, action, kind, start_event, end_event,
):
    profile = UserProfile.objects.create(user=owner, public_id=uuid4(), bio="Blue paint", show_bio=True)
    url = reverse("accounts:shared_profile", kwargs={"public_id": profile.public_id})
    visitor = Client()
    assert visitor.get(url).status_code == 200
    hold, code = start_hold(action)
    assert hold.kind == kind
    if kind == "deactivated":
        assert hold.delete_after is None
    else:
        assert hold.delete_after == hold.created_at + timedelta(days=30)
    assert visitor.get(url).status_code == 404
    events = SecurityEvent.objects.filter(user=owner, outcome=SecurityEvent.Outcome.SUCCESS)
    assert events.filter(event_type=start_event).exists()
    response = restore(visitor, owner, code)
    assert response.status_code == 302
    assert response.url == reverse("accounts:login")
    assert "_auth_user_id" not in visitor.session
    owner.refresh_from_db()
    profile.refresh_from_db()
    assert owner.is_active
    assert profile.public_id is None and profile.bio == "Blue paint"
    assert visitor.get(url).status_code == 404
    assert not AccountHold.objects.filter(user=owner).exists()
    assert events.filter(event_type=end_event).exists()
    assert restore(visitor, owner, code).status_code == 200


def test_revoked_sessions_do_not_reopen_when_account_returns(owner, editor, start_hold):
    second_browser = Client()
    second_browser.force_login(owner)
    sessions = UserSession.objects.filter(user=owner, revoked_at__isnull=True)
    assert sessions.count() == 2
    _, code = start_hold()
    assert not sessions.exists()
    assert restore(Client(), owner, code).status_code == 302
    for browser in (editor, second_browser):
        assert browser.get(reverse("accounts:dashboard")).url == reverse("accounts:login")


def test_posted_account_identifiers_cannot_target_another_user(start_hold):
    other = make_painter("UntouchedPainter")
    start_hold(user_id=other.pk, email=other.email)
    other.refresh_from_db()
    assert other.is_active
    assert not AccountHold.objects.filter(user=other).exists()


def test_an_inactive_user_without_a_voluntary_hold_cannot_recover(
    client, owner, django_capture_on_commit_callbacks, mailoutbox,
):
    owner.is_active = False
    owner.save(update_fields=["is_active"])
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(reverse("accounts:restore_request"), {"email": owner.email})
    assert response.url == reverse("accounts:restore_confirm")
    assert not mailoutbox
    assert restore(client, owner, "12345678").status_code == 200
    owner.refresh_from_db()
    assert not owner.is_active
    assert not AccountHold.objects.exists()


def test_code_alone_is_insufficient(owner, start_hold):
    hold, code = start_hold()
    response = restore(Client(), owner, code, password="wrong")
    assert response.status_code == 200
    assert response.context["form"].errors
    owner.refresh_from_db()
    assert not owner.is_active
    assert AccountHold.objects.filter(pk=hold.pk).exists()


def test_code_expires_at_its_deadline(owner, start_hold):
    hold, code = start_hold()
    with patch("django.utils.timezone.now", return_value=hold.code_expires_at):
        response = restore(Client(), owner, code)
    assert response.status_code == 200
    owner.refresh_from_db()
    assert not owner.is_active


def test_five_wrong_codes_exhaust_the_challenge(owner, start_hold):
    hold, code = start_hold()
    browser = Client()
    incorrect = "00000000" if code != "00000000" else "11111111"
    for _ in range(5):
        assert restore(browser, owner, incorrect).status_code == 200
    hold.refresh_from_db()
    assert hold.failed_attempts == 5
    assert restore(browser, owner, code).status_code == 200
    owner.refresh_from_db()
    assert not owner.is_active


def test_resend_is_generic_throttled_and_replaces_the_old_code(
    owner, start_hold, django_capture_on_commit_callbacks, mailoutbox,
):
    hold, initial = start_hold()
    browser = Client()
    url = reverse("accounts:restore_request")

    def send(email):
        with django_capture_on_commit_callbacks(execute=True):
            response = browser.post(url, {"email": email})
        assert response.status_code == 302
        assert response.url == reverse("accounts:restore_confirm")

    mailoutbox.clear()
    send("unknown@example.com")
    with patch("django.utils.timezone.now", return_value=hold.created_at + timedelta(seconds=59)):
        send(owner.email)
    assert not mailoutbox
    with patch("django.utils.timezone.now", return_value=hold.created_at + timedelta(seconds=61)):
        send(owner.email)
        replacement = recovery_code(mailoutbox, owner)
        assert restore(browser, owner, initial).status_code == 200
        assert restore(browser, owner, replacement).status_code == 302


def test_deletion_deadline_caps_last_code_and_prevents_recovery(
    owner, start_hold, django_capture_on_commit_callbacks, mailoutbox,
):
    hold, _ = start_hold("delete_account")
    browser = Client()
    url = reverse("accounts:restore_request")
    mailoutbox.clear()
    with patch("django.utils.timezone.now", return_value=hold.delete_after - timedelta(minutes=1)):
        with django_capture_on_commit_callbacks(execute=True):
            browser.post(url, {"email": owner.email})
        last_code = recovery_code(mailoutbox, owner)
    hold.refresh_from_db()
    assert hold.code_expires_at <= hold.delete_after
    mailoutbox.clear()
    with patch("django.utils.timezone.now", return_value=hold.delete_after):
        assert restore(browser, owner, last_code).status_code == 200
        with django_capture_on_commit_callbacks(execute=True):
            browser.post(url, {"email": owner.email})
    assert not mailoutbox
    owner.refresh_from_db()
    assert not owner.is_active


def test_rolled_back_deletion_keeps_account_and_share_without_sending_email(
    editor, owner, django_capture_on_commit_callbacks, mailoutbox,
):
    link = uuid4()
    profile = UserProfile.objects.create(user=owner, public_id=link)
    with django_capture_on_commit_callbacks(execute=True):
        with transaction.atomic():
            response = editor.post(reverse("accounts:delete_account"), CONFIRMED)
            assert response.status_code == 302
            assert AccountHold.objects.filter(user=owner).exists()
            transaction.set_rollback(True)
    owner.refresh_from_db()
    profile.refresh_from_db()
    assert owner.is_active
    assert profile.public_id == link
    assert not AccountHold.objects.exists()
    assert not mailoutbox


def test_recovery_does_not_restore_old_password_reset_tokens(owner, start_hold):
    owner.refresh_from_db()
    token = password_reset_token_generator.make_token(owner)
    assert password_reset_token_generator.check_token(owner, token)
    _, code = start_hold()
    browser = Client()
    assert not browser.login(username=owner.username, password=PASSWORD)
    assert restore(browser, owner, code).status_code == 302
    owner.refresh_from_db()
    assert not password_reset_token_generator.check_token(owner, token)


@pytest.mark.parametrize("reason", ["suspension", "promotion", "password_change", "email_change"])
def test_account_changes_during_hold_require_review(owner, start_hold, reason):
    _, code = start_hold()
    if reason == "suspension":
        record_security_event(
            user=owner, event_type=Event.ACCOUNT_SUSPENDED, outcome=SecurityEvent.Outcome.SUCCESS,
        )
    elif reason == "promotion":
        owner.is_staff = True
        owner.save(update_fields=["is_staff"])
    elif reason == "password_change":
        owner.set_password("a freshly replaced credential for tests")
        owner.save(update_fields=["password"])
    else:
        owner.email = "replacement@example.com"
        owner.save(update_fields=["email"])
    password = "a freshly replaced credential for tests" if reason == "password_change" else PASSWORD
    assert restore(Client(), owner, code, password).status_code == 200
    owner.refresh_from_db()
    assert not owner.is_active
    assert AccountHold.objects.filter(user=owner).exists()


def test_preserves_french_preferences_and_uses_them_for_both_emails(
    owner, start_hold, django_capture_on_commit_callbacks, mailoutbox,
):
    AccountPreferences.objects.create(user=owner, language="fr", currency="CHF")
    _, code = start_hold("delete_account")
    assert "suppression" in mailoutbox[-1].subject
    assert "UTC" in mailoutbox[-1].body
    assert reverse("accounts:restore_confirm") in mailoutbox[-1].body
    with django_capture_on_commit_callbacks(execute=True):
        response = restore(Client(), owner, code)
        assert response.status_code == 302
    assert "annulée" in mailoutbox[-1].subject
    assert code not in mailoutbox[-1].body
    assert AccountPreferences.objects.get(user=owner).currency == "CHF"
    for event_type in (Event.ACCOUNT_DELETION_REQUESTED, Event.ACCOUNT_DELETION_CANCELLED):
        item = Notification.objects.get(user=owner, security_event__event_type=event_type)
        assert item.security_event.metadata == {}


def test_deactivation_can_be_reversed_after_thirty_days(
    owner, start_hold, django_capture_on_commit_callbacks, mailoutbox,
):
    hold, _ = start_hold()
    browser = Client()
    mailoutbox.clear()
    with patch("django.utils.timezone.now", return_value=hold.created_at + timedelta(days=31)):
        with django_capture_on_commit_callbacks(execute=True):
            browser.post(reverse("accounts:restore_request"), {"email": owner.email.upper()})
        assert restore(browser, owner, recovery_code(mailoutbox, owner)).status_code == 302


@pytest.mark.django_db(transaction=True)
def test_concurrent_reactivation_can_only_succeed_once(editor, owner, mailoutbox):
    from .lifecycle_services import restore_account
    from django.test import RequestFactory

    assert editor.post(reverse("accounts:deactivate_account"), CONFIRMED).status_code == 302
    code = recovery_code(mailoutbox, owner)
    barrier = Barrier(2, timeout=15)

    def try_restore(ip):
        request = RequestFactory().post(reverse("accounts:restore_confirm"), REMOTE_ADDR=ip)
        try:
            barrier.wait()
            return restore_account(request=request, email=owner.email, code=code, password=PASSWORD)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(try_restore, ("192.0.2.31", "192.0.2.32")))
    assert sorted(results) == [False, True]
    assert SecurityEvent.objects.filter(user=owner, event_type=Event.ACCOUNT_REACTIVATED).count() == 1
    assert not AccountHold.objects.filter(user=owner).exists()
