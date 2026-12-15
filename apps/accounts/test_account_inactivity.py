from datetime import UTC, datetime, timedelta
from io import StringIO
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.db import transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .inactivity_models import InactivityState
from .lifecycle_models import AccountHold
from .notification_models import Notification
from .preference_models import AccountPreferences
from .session_models import UserSession
from .two_factor_models import TwoFactorSettings


pytestmark = pytest.mark.django_db

PASSWORD = "the forge awakens beneath distant stars"
START = datetime(2019, 3, 1, 12, 0, tzinfo=UTC)
FIRST = START.replace(year=2020)
SECOND = START.replace(year=2021)
FINAL = START.replace(year=2022)


def painter(name, **changes):
    values = {
        "is_active": True, "date_joined": START,
        "email_verified_at": START, "age_confirmed_at": START,
    }
    return get_user_model().objects.create_user(
        username=name, email=f"{name.lower()}@example.com", password=PASSWORD,
        **{**values, **changes},
    )


@pytest.fixture
def owner():
    return painter("InactivityPainter")


@pytest.fixture
def evaluate(django_capture_on_commit_callbacks, mailoutbox):
    def run(at, *, preview=False):
        output = StringIO()
        options = {} if preview else {"send": True}
        before = len(mailoutbox)
        with patch("django.utils.timezone.now", return_value=at):
            with django_capture_on_commit_callbacks(execute=True):
                call_command("account_inactivity", stdout=output, **options)
                assert len(mailoutbox) == before
        return output.getvalue()

    return run


def notices(user):
    return Notification.objects.filter(
        user=user, category="account", notification_type__startswith="inactivity_",
    )


def test_default_command_previews_without_sending_or_writing(owner, evaluate, mailoutbox):
    evaluate(FINAL, preview=True)
    assert not mailoutbox
    assert not notices(owner).exists()
    assert not InactivityState.objects.exists()
    assert not AccountPreferences.objects.exists()
    owner.refresh_from_db()
    assert owner.is_active


def test_twelve_month_reminder_is_opt_in_but_twenty_four_is_mandatory(owner, evaluate, mailoutbox):
    assert not AccountPreferences().inactivity_reminder
    evaluate(FIRST)
    assert not mailoutbox
    assert not notices(owner).exists()
    evaluate(SECOND)
    assert [message.to for message in mailoutbox] == [[owner.email]]
    assert notices(owner).get().notification_type == "inactivity_24"
    state = InactivityState.objects.get(user=owner)
    assert state.months == 24
    assert state.review_after is None


def test_anniversary_is_twelve_calendar_months_not_365_days(owner, evaluate, mailoutbox):
    AccountPreferences.objects.create(user=owner, inactivity_reminder=True)
    evaluate(FIRST - timedelta(seconds=1))
    assert not mailoutbox
    evaluate(FIRST)
    assert [message.to for message in mailoutbox] == [[owner.email]]
    assert notices(owner).get().notification_type == "inactivity_12"
    assert InactivityState.objects.get(user=owner).months == 12


def test_each_threshold_is_delivered_once_even_with_repeated_runs(owner, evaluate, mailoutbox):
    AccountPreferences.objects.create(user=owner, inactivity_reminder=True)
    for at in (FIRST, SECOND, FINAL):
        evaluate(at)
        evaluate(at + timedelta(hours=1))
    assert len(mailoutbox) == 3
    assert sorted(notices(owner).values_list("notification_type", flat=True)) == [
        "inactivity_12", "inactivity_24", "inactivity_36",
    ]


def test_late_first_run_sends_only_latest_notice_with_full_review_window(owner, evaluate, mailoutbox):
    AccountPreferences.objects.create(user=owner, inactivity_reminder=True)
    now = FINAL + timedelta(days=100)
    evaluate(now)
    assert len(mailoutbox) == 1
    assert notices(owner).get().notification_type == "inactivity_36"
    state = InactivityState.objects.get(user=owner)
    assert state.months == 36 and state.sent_at == now
    assert state.review_after == now + timedelta(days=30)


@pytest.mark.parametrize("source", ["date_joined", "last_login", "email_verified_at", "session", "confirmed_at"])
def test_most_recent_activity_wins(owner, evaluate, mailoutbox, source):
    recent = FINAL - timedelta(days=2)
    if source == "session":
        UserSession.objects.create(
            user=owner, session_key_hash="a" * 64, created_at=recent - timedelta(hours=1),
            last_activity_at=recent, absolute_expires_at=recent + timedelta(days=7),
        )
    elif source == "confirmed_at":
        InactivityState.objects.create(user=owner, confirmed_at=recent)
    else:
        get_user_model().objects.filter(pk=owner.pk).update(**{source: recent})
    evaluate(FINAL)
    assert not mailoutbox
    assert not notices(owner).exists()


def test_ineligible_accounts_are_skipped_while_ordinary_member_receives_notice(owner, evaluate, mailoutbox):
    painter("InactivePainter", is_active=False)
    painter("UnverifiedPainter", email_verified_at=None)
    painter("StaffPainter", is_staff=True)
    painter("SuperPainter", is_superuser=True)
    for group in ("Moderators", "Administrators"):
        member = painter(group + "Painter")
        member.groups.add(Group.objects.get_or_create(name=group)[0])
    evaluate(FINAL)
    assert [message.to for message in mailoutbox] == [[owner.email]]
    assert not InactivityState.objects.exclude(user=owner).exists()
    assert not Notification.objects.filter(category="account").exclude(user=owner).exists()


def test_review_deadline_never_triggers_automatic_closure(owner, evaluate, mailoutbox):
    evaluate(FINAL)
    evaluate(FINAL + timedelta(days=31))
    owner.refresh_from_db()
    assert owner.is_active
    assert not AccountHold.objects.filter(user=owner).exists()
    assert len(mailoutbox) == 1 and notices(owner).count() == 1


def test_command_rollback_cancels_both_channels(owner, django_capture_on_commit_callbacks, mailoutbox):
    with patch("django.utils.timezone.now", return_value=FINAL):
        with django_capture_on_commit_callbacks(execute=True):
            with transaction.atomic():
                call_command("account_inactivity", send=True, stdout=StringIO())
                transaction.set_rollback(True)
    assert not mailoutbox
    assert not notices(owner).exists()
    assert not InactivityState.objects.filter(user=owner).exists()


@pytest.mark.parametrize("two_factor", [False, True])
def test_only_completed_sign_in_clears_a_pending_review(
    client, owner, evaluate, two_factor, django_capture_on_commit_callbacks,
):
    evaluate(FINAL)
    if two_factor:
        TwoFactorSettings.objects.create(user=owner, enabled=True, enabled_at=timezone.now())
    with django_capture_on_commit_callbacks(execute=True):
        with patch("apps.accounts.two_factor_challenges.generate_two_factor_code", return_value="521490"):
            response = client.post(reverse("accounts:login"), {"username": owner.username, "password": PASSWORD})
    if two_factor:
        assert response.url == reverse("accounts:two_factor_login")
        assert "_auth_user_id" not in client.session
        pending = InactivityState.objects.get(user=owner)
        assert pending.months == 36 and pending.review_after is not None
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(response.url, {"code": "521490"})
    assert response.url == reverse("accounts:dashboard")
    state = InactivityState.objects.filter(user=owner).first()
    assert state is None or (state.months == 0 and state.review_after is None)


def test_confirming_retention_requires_post_authentication_and_csrf(client, owner):
    url = reverse("accounts:keep_account")
    assert client.post(url).url == reverse("accounts:login")
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(owner)
    confirmations = InactivityState.objects.filter(user=owner).values_list("confirmed_at", flat=True)
    before = confirmations.first()
    assert browser.get(url).status_code == 405
    assert browser.post(url).status_code == 403
    assert confirmations.first() == before


def test_retention_confirmation_is_personal_and_resets_the_clock(
    client, owner, django_capture_on_commit_callbacks,
):
    other = painter("SecondPainter")
    client.force_login(owner)
    before = timezone.now()
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(reverse("accounts:keep_account"), {"user_id": other.pk})
    assert response.status_code == 302 and response.url == reverse("accounts:account_overview")
    state = InactivityState.objects.get(user=owner)
    assert before <= state.confirmed_at <= timezone.now()
    assert state.months == 0 and state.review_after is None
    assert not InactivityState.objects.filter(user=other).exists()


def test_each_recipient_gets_their_own_language(owner, evaluate, mailoutbox):
    other = painter("EnglishPainter")
    AccountPreferences.objects.create(user=owner, language="fr")
    AccountPreferences.objects.create(user=other, language="en")
    evaluate(SECOND)
    messages = {message.to[0]: message for message in mailoutbox}
    assert len(mailoutbox) == 2
    assert "24 mois" in messages[owner.email].body
    assert "24 months" in messages[other.email].body
    for message in messages.values():
        assert reverse("accounts:account_overview") in message.body


def test_failed_final_email_can_be_retried_without_starting_review(owner, evaluate, mailoutbox):
    with patch("apps.accounts.inactivity_services.send_inactivity_email", return_value=False):
        evaluate(FINAL)
    state = InactivityState.objects.get(user=owner)
    assert state.review_after is None and state.claim_id is None and state.months == 0
    assert not notices(owner).exists()
    retry = FINAL + timedelta(days=2)
    evaluate(retry)
    state.refresh_from_db()
    assert state.review_after == retry + timedelta(days=30)
    assert len(mailoutbox) == 1


def test_a_return_before_commit_cancels_the_reserved_notice(
    owner, django_capture_on_commit_callbacks, mailoutbox,
):
    with patch("django.utils.timezone.now", return_value=FINAL):
        with django_capture_on_commit_callbacks(execute=True):
            call_command("account_inactivity", send=True, stdout=StringIO())
            assert InactivityState.objects.get(user=owner).claim_id
            get_user_model().objects.filter(pk=owner.pk).update(last_login=FINAL)
    assert not mailoutbox
    assert not notices(owner).exists()
    state = InactivityState.objects.get(user=owner)
    assert state.review_after is None and state.claim_id is None


def test_unfinished_delivery_is_retried_after_the_reservation_expires(owner, evaluate, mailoutbox):
    from uuid import uuid4

    from .inactivity_services import CLAIM_LIFETIME

    InactivityState.objects.create(user=owner, claimed_at=FINAL, claim_id=uuid4())
    evaluate(FINAL + timedelta(seconds=1))
    assert not mailoutbox
    evaluate(FINAL + CLAIM_LIFETIME)
    assert len(mailoutbox) == 1
    assert InactivityState.objects.get(user=owner).claim_id is None


def test_leap_day_reminder_uses_the_last_day_of_february(owner, evaluate, mailoutbox):
    joined = datetime(2020, 2, 29, 15, 30, tzinfo=UTC)
    get_user_model().objects.filter(pk=owner.pk).update(date_joined=joined, email_verified_at=joined)
    AccountPreferences.objects.create(user=owner, inactivity_reminder=True)
    target = datetime(2021, 2, 28, 15, 30, tzinfo=UTC)
    evaluate(target - timedelta(seconds=1))
    assert not mailoutbox
    evaluate(target)
    assert len(mailoutbox) == 1


def test_inactivity_preference_can_be_saved_and_reset(client, owner):
    client.force_login(owner)
    path = reverse("accounts:preference_section", kwargs={"section": "notifications"})
    data = {"notification_filter": "all", "digest": "off", "inactivity_reminder": "on", "revision": 0}
    assert client.post(path, data).status_code == 302
    assert client.get(path).context["form"]["inactivity_reminder"].value() is True
    assert client.post(
        reverse("accounts:preferences_reset"), {"confirm": "on", "revision": 1},
    ).status_code == 302
    assert not AccountPreferences.objects.get(user=owner).inactivity_reminder


@pytest.mark.django_db(transaction=True)
def test_inactivity_workers_share_a_single_reservation(owner, mailoutbox):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    from .inactivity_services import evaluate_account

    start = Barrier(2, timeout=15)

    def evaluate_one(pk):
        try:
            start.wait()
            return evaluate_account(pk, send=True)
        finally:
            connections.close_all()

    with patch("django.utils.timezone.now", return_value=FINAL):
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(evaluate_one, (owner.pk, owner.pk)))
    assert outcomes.count(36) == 1 and outcomes.count(None) == 1
    assert notices(owner).count() == 1
    assert len(mailoutbox) == 1
