from asgiref.sync import sync_to_async
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db import connection, transaction

from .login_ip_security import (
    get_request_ip,
    register_ip_attempt,
)
from .login_security import (
    hash_identifier,
    is_login_locked,
    register_failed_attempt,
    reset_login_attempts,
)
from .login_security_email import send_login_security_email
from .preference_services import recipient_language
from .security_events import (
    EventType,
    Outcome,
    record_security_event,
)


User = get_user_model()


def record_login_rejection(
    *,
    request,
    reason,
    outcome=Outcome.FAILURE,
    user=None,
):
    record_security_event(
        user=user,
        request=request,
        event_type=EventType.LOGIN,
        outcome=outcome,
        metadata={
            "reason": reason,
            "method": "password",
        },
    )


class CaseInsensitiveModelBackend(ModelBackend):

    def user_can_authenticate(self, user):
        if not super().user_can_authenticate(user):
            return False

        if user.email_verified_at is not None:
            return True

        return (
            settings.ALLOW_UNVERIFIED_DEV_SUPERUSER
            and settings.DEBUG
            and user.is_superuser
            and user.is_staff
        )

    def authenticate(
        self,
        request,
        username=None,
        password=None,
        **kwargs,
    ):
        if request is not None:
            source_ip = get_request_ip(request)

            if source_ip is None:
                record_login_rejection(
                    request=request,
                    reason="security_policy",
                    outcome=Outcome.BLOCKED,
                )

                return None

            if not register_ip_attempt(source_ip):
                record_login_rejection(
                    request=request,
                    reason="ip_locked",
                    outcome=Outcome.BLOCKED,
                )

                return None

        if username is None:
            username = kwargs.get(User.USERNAME_FIELD)

        if not isinstance(username, str):
            return None

        if not isinstance(password, str):
            return None

        username = username.strip()

        if not 3 <= len(username) <= 30:
            return None

        if not 1 <= len(password) <= 128:
            return None

        identifier_hash = hash_identifier(username)

        lock_key = int.from_bytes(
            bytes.fromhex(identifier_hash[:16]),
            byteorder="big",
            signed=True,
        )

        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(%s)",
                    [lock_key],
                )

            if is_login_locked(username):
                user = User._default_manager.filter(
                    username__iexact=username
                ).first()

                record_login_rejection(
                    request=request,
                    user=user,
                    reason="account_locked",
                    outcome=Outcome.BLOCKED,
                )

                return None

            try:
                user = User._default_manager.get(
                    username__iexact=username
                )

            except User.DoesNotExist:
                User().set_password(password)
                register_failed_attempt(username)

                record_login_rejection(
                    request=request,
                    reason="invalid_credentials",
                )

                return None

            password_valid = user.check_password(password)

            if (
                password_valid
                and self.user_can_authenticate(user)
            ):
                reset_login_attempts(username)

                return user

            notification_required = register_failed_attempt(
                username
            )

            reason = "invalid_credentials"

            if password_valid:
                if not user.is_active:
                    reason = "account_inactive"

                elif user.email_verified_at is None:
                    reason = "email_unverified"

            record_login_rejection(
                request=request,
                user=user,
                reason=reason,
            )

            if (
                notification_required
                and user.email_verified_at is not None
                and user.email
            ):
                recipient = user.email

                transaction.on_commit(
                    lambda: send_login_security_email(
                        email=recipient,
                        language=recipient_language(user, "en"),
                    ),
                    robust=True,
                )

            return None

    async def aauthenticate(
        self,
        request,
        username=None,
        password=None,
        **kwargs,
    ):
        return await sync_to_async(
            self.authenticate,
            thread_sensitive=True,
        )(
            request,
            username=username,
            password=password,
            **kwargs,
        )
