from datetime import timedelta
from io import StringIO
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_in
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.urls import reverse
from django.utils import timezone

from .device_detection import detect_new_device
from .notification_models import Notification
from .notifications import (
    create_security_notification,
    get_unread_notification_count,
    mark_all_notifications_as_read,
    mark_notification_as_read,
    mark_notification_as_unread,
)
from .reauthentication_security import verify_current_password
from .security_events import (
    EventType,
    Outcome,
    record_security_event,
    record_two_factor_request_rejection,
)
from .security_event_models import SecurityEvent
from .two_factor_models import TwoFactorSettings


pytestmark = pytest.mark.django_db
PASSWORD = "the forge awakens beneath distant stars"


@pytest.fixture
def owner():
    return make_user("OverdriveOwner")


@pytest.fixture
def other():
    return make_user("OverdriveOther")


def make_user(name):
    return get_user_model().objects.create_user(
        username=name,
        email=f"{name.lower()}@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


def event_for(user, **kwargs):
    defaults = {
        "event_type": EventType.PASSWORD_CHANGED,
        "outcome": Outcome.SUCCESS,
    }
    defaults.update(kwargs)
    return record_security_event(user=user, **defaults)


def login(client, user, agent="Forge Browser A", ip="192.0.2.10"):
    return client.post(
        reverse("accounts:login"),
        {"username": user.username, "password": PASSWORD},
        HTTP_USER_AGENT=agent,
        REMOTE_ADDR=ip,
    )


def logout(client):
    return client.post(reverse("accounts:logout"))


# I-D: journal integrity, including direct ORM and database writes.
@pytest.mark.parametrize("changes", [
    {"event_type": EventType.LOGOUT},
    {"outcome": Outcome.FAILURE},
    {"masked_ip": "198.51.100.0/24"},
    {"user_agent": "Altered browser"},
    {"metadata": {"reason": "revoked"}},
])
def test_event_fields_cannot_be_rewritten(owner, changes):
    event = event_for(owner)
    with pytest.raises(IntegrityError), transaction.atomic():
        SecurityEvent.objects.filter(pk=event.pk).update(**changes)
    event.refresh_from_db()
    assert event.event_type == EventType.PASSWORD_CHANGED
    assert event.outcome == Outcome.SUCCESS


def test_event_timestamp_cannot_be_rewritten(owner):
    event = event_for(owner)
    with pytest.raises(IntegrityError), transaction.atomic():
        SecurityEvent.objects.filter(pk=event.pk).update(
            created_at=timezone.now() - timedelta(days=100),
        )


def test_event_owner_cannot_be_reassigned(owner, other):
    event = event_for(owner)
    with pytest.raises(IntegrityError), transaction.atomic():
        SecurityEvent.objects.filter(pk=event.pk).update(user=other)


def test_user_deletion_still_anonymizes_events(owner):
    event = event_for(owner)
    notification_id = event.notification.pk
    owner.delete()
    event.refresh_from_db()
    assert event.user_id is None
    assert not Notification.objects.filter(pk=notification_id).exists()


def test_db_rejects_cross_account_notification(owner, other):
    event = event_for(owner, event_type=EventType.LOGIN)
    with pytest.raises(IntegrityError), transaction.atomic():
        Notification.objects.create(
            user=other,
            category=Notification.Category.SECURITY,
            severity=Notification.Severity.WARNING,
            notification_type=event.event_type,
            security_event=event,
        )
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS accounts_nt_event_owner_fk IMMEDIATE")
    assert not Notification.objects.filter(security_event=event).exists()


def test_db_rejects_notification_for_anonymous_event(owner):
    event = event_for(None, event_type=EventType.LOGIN, outcome=Outcome.FAILURE)
    with pytest.raises(IntegrityError), transaction.atomic():
        Notification.objects.create(
            user=owner,
            category=Notification.Category.SECURITY,
            severity=Notification.Severity.WARNING,
            notification_type=event.event_type,
            security_event=event,
        )
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS accounts_nt_event_owner_fk IMMEDIATE")


# I-E: account-lock notification deduplication and user isolation.
def blocked_login(user):
    return event_for(
        user, event_type=EventType.LOGIN, outcome=Outcome.BLOCKED,
        metadata={"reason": "account_locked", "method": "password"},
    )


def test_lock_events_retained_but_alerts_deduplicated(owner, other):
    first = blocked_login(owner)
    second = blocked_login(owner)
    third = blocked_login(other)
    assert first.pk != second.pk
    assert SecurityEvent.objects.filter(user=owner, outcome=Outcome.BLOCKED).count() == 2
    assert Notification.objects.filter(user=owner).count() == 1
    assert Notification.objects.filter(user=other, security_event=third).count() == 1
    assert create_security_notification(event=first).pk == first.notification.pk


def test_lock_notification_can_recur_after_cooldown(owner):
    first = blocked_login(owner)
    Notification.objects.filter(pk=first.notification.pk).update(
        created_at=timezone.now() - timedelta(minutes=31),
    )
    second = blocked_login(owner)
    assert Notification.objects.filter(user=owner).count() == 2
    assert second.notification.user_id == owner.pk


def test_read_operations_are_scoped(owner, other):
    own = event_for(owner).notification
    foreign = event_for(other).notification
    assert get_unread_notification_count(user=owner) == 1
    assert not mark_notification_as_read(user=owner, notification_id=foreign.pk)
    assert mark_all_notifications_as_read(user=owner) == 1
    assert get_unread_notification_count(user=owner) == 0
    assert not mark_notification_as_unread(user=owner, notification_id=foreign.pk)
    foreign.refresh_from_db()
    own.refresh_from_db()
    assert own.is_read and not foreign.is_read
    assert mark_notification_as_unread(user=owner, notification_id=own.pk)


# I-F: one successful login event per registered session; new-device email.
def test_repeated_login_signal_is_not_a_second_login(client, owner):
    assert login(client, owner).status_code == 302
    response = client.get(reverse("accounts:dashboard"))
    user_logged_in.send(sender=type(owner), request=response.wsgi_request, user=owner)
    assert SecurityEvent.objects.filter(
        user=owner, event_type=EventType.LOGIN, outcome=Outcome.SUCCESS,
    ).count() == 1


def test_first_login_and_known_device_do_not_alert(client, owner):
    with patch("apps.accounts.device_detection.send_new_device_email") as send:
        assert login(client, owner).status_code == 302
        logout(client)
        assert login(client, owner, ip="192.0.2.99").status_code == 302
    assert not SecurityEvent.objects.filter(user=owner, event_type=EventType.NEW_DEVICE).exists()
    send.assert_not_called()


def test_new_device_alert_sent_once_after_commit(
    client, owner, django_capture_on_commit_callbacks,
):
    login(client, owner)
    logout(client)
    with patch("apps.accounts.device_detection.send_new_device_email") as send:
        with django_capture_on_commit_callbacks(execute=True):
            login(client, owner, agent="Forge Browser B")
            logout(client)
            login(client, owner, agent="Forge Browser B")
        send.assert_called_once()
        assert send.call_args.kwargs["masked_ip"] == "192.0.2.0/24"
        assert send.call_args.kwargs["email"] == owner.email
    events = SecurityEvent.objects.filter(user=owner, event_type=EventType.NEW_DEVICE)
    assert events.count() == 1
    assert events.get().notification.user_id == owner.pk


def test_direct_detection_does_not_repeat_alert(client, owner, rf):
    login(client, owner)
    request = rf.get("/", HTTP_USER_AGENT="Forge Browser C", REMOTE_ADDR="198.51.100.4")
    assert detect_new_device(user=owner, request=request) is not None
    assert detect_new_device(user=owner, request=request) is None


def test_unverified_2fa_force_login_is_not_a_successful_login(client, owner):
    TwoFactorSettings.objects.create(user=owner, enabled=True, enabled_at=timezone.now())
    client.force_login(owner)
    assert not SecurityEvent.objects.filter(
        user=owner, event_type=EventType.LOGIN, outcome=Outcome.SUCCESS,
    ).exists()


# I-G: quota refusals and password reconfirmation, without storing secrets.
@pytest.mark.parametrize("purpose,action", [
    ("login", None), ("enable", None), ("disable", None),
    ("reauth", "change_email"),
])
def test_two_factor_quota_refusal_is_audited(owner, rf, purpose, action):
    event = record_two_factor_request_rejection(
        user=owner, request=rf.post("/"), purpose=purpose, action=action,
        error=ValidationError("Internal details", code="challenge_limit"),
    )
    assert event.outcome == Outcome.BLOCKED
    assert event.event_type == EventType.TWO_FACTOR_VERIFICATION
    assert event.metadata == dict(
        {"reason": "rate_limited", "method": "email_otp", "purpose": purpose},
        **({"action": action} if action else {}),
    )


def test_unrelated_validation_error_is_not_a_quota_event(owner, rf):
    assert record_two_factor_request_rejection(
        user=owner, request=rf.post("/"), purpose="login",
        error=ValidationError("invalid", code="invalid_account"),
    ) is None


def test_login_resend_cooldown_is_audited(client, owner):
    TwoFactorSettings.objects.create(user=owner, enabled=True, enabled_at=timezone.now())
    assert login(client, owner).url == reverse("accounts:two_factor_login")
    response = client.post(reverse("accounts:two_factor_login_resend"))
    assert response.status_code == 200
    event = SecurityEvent.objects.get(
        user=owner, event_type=EventType.TWO_FACTOR_VERIFICATION,
        outcome=Outcome.BLOCKED,
    )
    assert event.metadata["reason"] == "rate_limited"
    assert event.metadata["purpose"] == "login"


def test_reauthentication_rejections_are_audited(owner):
    for _ in range(5):
        assert not verify_current_password(user=owner, password="wrong-password")
    assert not verify_current_password(user=owner, password=PASSWORD)
    events = SecurityEvent.objects.filter(user=owner, event_type=EventType.SENSITIVE_ACTION_VERIFICATION)
    assert events.filter(outcome=Outcome.FAILURE).count() == 5
    blocked = events.get(outcome=Outcome.BLOCKED)
    assert blocked.metadata == {"method": "password", "reason": "account_locked"}
    assert not events.filter(metadata__reason="wrong-password").exists()


# I-H: HTTP ownership, no cache and write methods.
@pytest.mark.parametrize("route", ["security_history", "notifications"])
def test_private_pages_require_authentication_and_disable_cache(client, owner, route):
    url = reverse(f"accounts:{route}")
    assert client.get(url).status_code == 302
    client.force_login(owner)
    response = client.get(url)
    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    assert response["X-Robots-Tag"] == "noindex, nofollow"


def test_history_and_notification_pages_are_isolated(client, owner, other):
    own = event_for(owner)
    foreign = event_for(other)
    client.force_login(owner)
    history = client.get(reverse("accounts:security_history"))
    assert own.pk in {e.pk for e in history.context["page_obj"]}
    assert foreign.pk not in {e.pk for e in history.context["page_obj"]}
    notifications = client.get(reverse("accounts:notifications"))
    assert own.notification.pk in {n.pk for n in notifications.context["page_obj"]}
    assert foreign.notification.pk not in {n.pk for n in notifications.context["page_obj"]}


@pytest.mark.parametrize("route", ["notification_read", "notification_unread"])
def test_foreign_notification_write_and_get_are_harmless(client, owner, other, route):
    foreign = event_for(other).notification
    client.force_login(owner)
    url = reverse(f"accounts:{route}", args=[foreign.pk])
    assert client.get(url).status_code == 405
    assert client.post(url).status_code == 302
    foreign.refresh_from_db()
    assert not foreign.is_read


def test_notification_write_requires_csrf(owner):
    from django.test import Client
    client = Client(enforce_csrf_checks=True)
    notification = event_for(owner).notification
    client.force_login(owner)
    assert client.post(reverse("accounts:notification_read", args=[notification.pk])).status_code == 403
    notification.refresh_from_db()
    assert not notification.is_read


# I-I: retention and transactional consistency.
def test_cleanup_dry_run_and_actual_delete(owner):
    old = SecurityEvent.objects.create(
        user=owner, event_type=EventType.PASSWORD_CHANGED, outcome=Outcome.SUCCESS,
        created_at=timezone.now() - timedelta(days=91),
    )
    old_notification = create_security_notification(event=old)
    recent = event_for(owner)
    call_command("cleanup_security_events", "--dry-run", stdout=StringIO())
    assert SecurityEvent.objects.filter(pk=old.pk).exists()
    assert Notification.objects.filter(pk=old_notification.pk).exists()
    call_command("cleanup_security_events", stdout=StringIO())
    assert not SecurityEvent.objects.filter(pk=old.pk).exists()
    assert not Notification.objects.filter(pk=old_notification.pk).exists()
    assert SecurityEvent.objects.filter(pk=recent.pk).exists()


def test_event_and_notification_rollback_together(owner):
    with pytest.raises(RuntimeError), transaction.atomic():
        event_for(owner)
        raise RuntimeError("Rollback")
    assert not SecurityEvent.objects.filter(user=owner).exists()
    assert not Notification.objects.filter(user=owner).exists()


# I-J: sensitive account workflows agree with the security journal.
def test_password_reset_events_and_notifications(owner, rf):
    from .password_reset import request_password_reset
    from .password_reset_confirmation import reset_account_password

    result = request_password_reset(
        request=rf.post("/", REMOTE_ADDR="192.0.2.18"),
        email=owner.email,
    )
    requested = SecurityEvent.objects.get(user=owner, event_type=EventType.PASSWORD_RESET_REQUESTED)
    assert requested.notification.severity == Notification.Severity.WARNING
    assert requested.masked_ip == "192.0.2.0/24"
    assert requested.metadata == {}
    new_password = "A distant galaxy remembers the old iron forge!"
    with patch("apps.accounts.password_security.fetch_password_range", return_value={"0" * 35: 0}):
        reset_account_password(uid=result["uid"], token=result["token"], new_password=new_password)
    completed = SecurityEvent.objects.get(user=owner, event_type=EventType.PASSWORD_RESET_COMPLETED)
    assert completed.notification.severity == Notification.Severity.CRITICAL
    owner.refresh_from_db()
    assert owner.check_password(new_password)
    with pytest.raises(ValidationError):
        reset_account_password(uid=result["uid"], token=result["token"], new_password=new_password)
    assert SecurityEvent.objects.filter(user=owner, event_type=EventType.PASSWORD_RESET_COMPLETED).count() == 1


def test_username_change_records_no_private_values(client, owner):
    client.force_login(owner)
    response = client.post(reverse("accounts:change_username"), {
        "new_username": "OverdriveRenamed",
        "current_password": PASSWORD,
    })
    assert response.status_code == 302
    owner.refresh_from_db()
    assert owner.username == "OverdriveRenamed"
    event = SecurityEvent.objects.get(user=owner, event_type=EventType.USERNAME_CHANGED)
    assert event.metadata == {}
    assert event.notification.severity == Notification.Severity.INFO


def test_email_change_request_does_not_log_new_address(client, owner):
    client.force_login(owner)
    response = client.post(reverse("accounts:change_email"), {
        "new_email": "overdrive-replaced@example.com",
        "current_password": PASSWORD,
    })
    assert response.status_code == 302
    event = SecurityEvent.objects.get(user=owner, event_type=EventType.EMAIL_CHANGE_REQUESTED)
    assert event.metadata == {}
    assert event.notification.user_id == owner.pk
    owner.refresh_from_db()
    assert owner.email != "overdrive-replaced@example.com"


def test_activation_success_logged_only_once(owner):
    from .activation import activate_user, issue_verification_token

    owner.is_active = False
    owner.email_verified_at = None
    owner.save(update_fields=["is_active", "email_verified_at"])
    token = issue_verification_token(user=owner)
    activate_user(raw_token=token)
    with pytest.raises(ValidationError):
        activate_user(raw_token=token)
    event = SecurityEvent.objects.get(user=owner, event_type=EventType.EMAIL_VERIFIED)
    assert event.metadata == {}
    assert not Notification.objects.filter(security_event=event).exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_blocked_logins_produce_one_alert():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from django.db import close_old_connections

    user = make_user("OverdriveParallel")
    barrier = Barrier(2)

    def worker():
        close_old_connections()
        try:
            account = get_user_model().objects.get(pk=user.pk)
            barrier.wait(timeout=10)
            return blocked_login(account).pk
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker) for _ in range(2)]
        event_ids = [future.result(timeout=30) for future in futures]

    assert len(set(event_ids)) == 2
    assert Notification.objects.filter(user=user).count() == 1
