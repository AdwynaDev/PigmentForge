import secrets
from datetime import timedelta
from functools import partial
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.translation import gettext_lazy as _
from django.views.decorators.debug import sensitive_variables

from .activation_models import EmailVerificationToken
from .inactivity_services import clear_inactivity_cycle
from .lifecycle_email import send_lifecycle_email
from .lifecycle_models import AccountHold
from .login_ip_security import get_request_ip
from .password_reset_models import PasswordResetRequestState
from .password_reset_security import register_reset_request
from .preference_services import recipient_language
from .profile_models import UserProfile
from .reauthentication import has_valid_registered_session
from .reauthentication_security import verify_current_password
from .security_events import EventType, Outcome, SecurityEvent, record_security_event
from .session_policy import is_privileged_user
from .session_security import revoke_all_sessions
from .two_factor_challenges import get_credential_binding
from .two_factor_guard import require_two_factor_confirmation
from .two_factor_management import invalidate_sensitive_authorizations
from .two_factor_models import TwoFactorChallenge


User = get_user_model()
Scope = PasswordResetRequestState.Scope
CANCELLATION_WINDOW = timedelta(days=30)
CODE_LIFETIME = timedelta(minutes=15)
RESEND_COOLDOWN = timedelta(minutes=1)
MAX_FAILURES = 5
ACTIONS = {
    "deactivate_account": (AccountHold.Kind.DEACTIVATED, EventType.ACCOUNT_DEACTIVATED),
    "delete_account": (AccountHold.Kind.DELETION_REQUESTED, EventType.ACCOUNT_DELETION_REQUESTED),
}


def _audit(request, user, event):
    record_security_event(user=user, request=request, event_type=event, outcome=Outcome.SUCCESS)


@sensitive_variables("code")
def _notify(request, user, event, *, code=None, deadline=None):
    language = recipient_language(user, getattr(request, "LANGUAGE_CODE", "en"))
    transaction.on_commit(
        partial(
            send_lifecycle_email, email=user.email, language=language,
            event=event, code=code, deadline=deadline,
        ),
        robust=True,
    )


@sensitive_variables("code")
def _digest(hold, code):
    return salted_hmac(
        "pigmentforge:account-restore",
        f"{hold.user_id}:{hold.kind}:{hold.nonce}:{code}",
        algorithm="sha256",
    ).hexdigest()


@sensitive_variables("code")
def _issue(request, hold, now, event):
    code = f"{secrets.randbelow(100_000_000):08d}"
    if hold.code_hash and constant_time_compare(hold.code_hash, _digest(hold, code)):
        # A resend must invalidate the previous value even in case of a collision.
        code = f"{(int(code) + 1) % 100_000_000:08d}"
    hold.nonce = uuid4()
    hold.code_hash = _digest(hold, code)
    hold.code_sent_at = now
    hold.code_expires_at = now + CODE_LIFETIME
    if hold.delete_after:
        hold.code_expires_at = min(hold.code_expires_at, hold.delete_after)
    hold.failed_attempts = 0
    hold.save(force_insert=hold._state.adding)
    _notify(request, hold.user, event, code=code, deadline=hold.delete_after)


def _set_active(user, active):
    user.is_active = active
    user.password_reset_version += 1
    user.save(update_fields=["is_active", "password_reset_version"])


def _deny():
    raise ValidationError(
        _("Unable to confirm your identity. Please try again."), code="invalid_account_action",
    )


@sensitive_variables("password")
def place_hold(*, request, action, password):
    if action not in ACTIONS or not request.user.is_authenticated:
        _deny()
    # Persist failed attempts even when the subsequent operation is rejected.
    initial_binding = get_credential_binding(request.user)
    if not verify_current_password(user=request.user, password=password):
        _deny()

    with transaction.atomic():
        user = User.objects.select_for_update().filter(pk=request.user.pk).first()
        if (
            user is None or not user.is_active or user.email_verified_at is None
            or not constant_time_compare(initial_binding, get_credential_binding(user))
            or is_privileged_user(user)
            or AccountHold.objects.filter(user=user).exists()
        ):
            _deny()
        request.user = user
        if not has_valid_registered_session(request):
            _deny()
        require_two_factor_confirmation(request=request, action=action)
        kind, event = ACTIONS[action]
        now = timezone.now()
        invalidate_sensitive_authorizations(user=user)
        for model in (TwoFactorChallenge, EmailVerificationToken):
            model.objects.filter(
                user=user, used_at__isnull=True, revoked_at__isnull=True,
            ).update(revoked_at=now)
        UserProfile.objects.filter(user=user).update(public_id=None, revision=F("revision") + 1)
        revoked = revoke_all_sessions(user=user)
        clear_inactivity_cycle(user)
        _set_active(user, False)
        hold = AccountHold(
            user=user,
            kind=kind,
            created_at=now,
            delete_after=now + CANCELLATION_WINDOW if action == "delete_account" else None,
            binding_hash=get_credential_binding(user),
        )
        _issue(request, hold, now, kind)
        if revoked:
            _audit(request, user, EventType.SESSIONS_REVOKED)
        _audit(request, user, event)


def _allowed(request, email, purpose):
    # Reuse the hourly limiter but keep the counters separate from password resets.
    ip = get_request_ip(request)
    if not ip or not email or len(email) > 254:
        return False
    prefix = f"restore:{purpose}:"
    return register_reset_request(
        scope=Scope.IP, identifier=prefix + ip, limit=20 if purpose == "send" else 60,
    ) and register_reset_request(
        scope=Scope.EMAIL, identifier=prefix + email, limit=5 if purpose == "send" else 25,
    )


def _locked_hold(email):
    # All mutations lock the user first, then the voluntary hold.
    user = User.objects.select_for_update().filter(
        email=email, is_active=False, email_verified_at__isnull=False,
    ).first()
    if user is None or not user.has_usable_password() or is_privileged_user(user):
        return None
    hold = AccountHold.objects.select_for_update().filter(user=user).first()
    if hold is None or not constant_time_compare(hold.binding_hash, get_credential_binding(user)):
        return None
    if SecurityEvent.objects.filter(
        user=user, event_type=EventType.ACCOUNT_SUSPENDED,
        outcome=Outcome.SUCCESS, created_at__gte=hold.created_at,
    ).exists():
        return None
    hold.user = user
    return hold


def _open(hold, now):
    return hold.created_at <= now and (hold.delete_after is None or now < hold.delete_after)


def request_restore_code(*, request, email):
    if not _allowed(request, email, "send"):
        return
    with transaction.atomic():
        hold = _locked_hold(email)
        now = timezone.now()
        if hold and _open(hold, now) and now >= hold.code_sent_at + RESEND_COOLDOWN:
            _issue(request, hold, now, "restore_code")


@sensitive_variables("code", "password")
def restore_account(*, request, email, code, password):
    if not _allowed(request, email, "verify"):
        return False
    with transaction.atomic():
        hold = _locked_hold(email)
        now = timezone.now()
        if (
            hold is None or not _open(hold, now)
            or not hold.code_sent_at <= now < hold.code_expires_at
            or hold.failed_attempts >= MAX_FAILURES
        ):
            make_password(password)
            return False

        user = hold.user
        code_ok = constant_time_compare(hold.code_hash, _digest(hold, code))
        password_ok = check_password(password, user.password)
        if not (code_ok and password_ok):
            hold.failed_attempts += 1
            hold.save(update_fields=["failed_attempts"])
            record_security_event(
                user=user, request=request, event_type=EventType.SENSITIVE_ACTION_VERIFICATION,
                outcome=Outcome.FAILURE, metadata={"reason": "invalid_credentials"},
            )
            return False

        # A slow password hash must not extend either deadline.
        if timezone.now() >= hold.code_expires_at:
            return False
        cancelled = hold.kind == AccountHold.Kind.DELETION_REQUESTED
        revoke_all_sessions(user=user)
        _set_active(user, True)
        hold.delete()
        clear_inactivity_cycle(user, confirmed=True)
        if cancelled:
            _audit(request, user, EventType.ACCOUNT_DELETION_CANCELLED)
            _notify(request, user, "deletion_cancelled")
        else:
            _audit(request, user, EventType.ACCOUNT_REACTIVATED)
            _notify(request, user, "reactivated")
        return True
