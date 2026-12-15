from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .security_events import (
    EventType,
    Outcome,
    record_security_event,
)

from .email_change_models import EmailChangeRequest
from .email_change_tokens import (
    generate_email_change_token,
    hash_email_change_token,
)
from .reauthentication import (
    clear_reauthentication,
    has_valid_registered_session,
)
from .reauthentication_security import verify_current_password


from .two_factor_guard import require_two_factor_confirmation


User = get_user_model()

EMAIL_CHANGE_TIMEOUT = timedelta(minutes=30)
EMAIL_CHANGE_COOLDOWN = timedelta(seconds=60)
EMAIL_CHANGE_WINDOW = timedelta(hours=1)
EMAIL_CHANGE_LIMIT = 5


def request_email_change(
    *,
    request,
    new_email,
    current_password,
):
    clear_reauthentication(request)

    if not has_valid_registered_session(request):
        raise ValidationError(
            _("Your session is no longer valid."),
            code="invalid_session",
        )

    if not isinstance(new_email, str):
        raise ValidationError(
            _("Invalid email address."),
            code="invalid_email",
        )

    new_email = new_email.strip().lower()

    User._meta.get_field("email").clean(
        new_email,
        request.user,
    )

    if not verify_current_password(
        user=request.user,
        password=current_password,
    ):
        raise ValidationError(
            _(
                "Invalid current password or "
                "temporarily restricted access."
            ),
            code="invalid_current_password",
        )


    with transaction.atomic():
        user = User.objects.select_for_update().get(
            pk=request.user.pk
        )

        if (
            not user.is_active
            or user.email_verified_at is None
        ):
            raise ValidationError(
                _("Your account is not eligible."),
                code="invalid_account",
            )

        if not check_password(
            current_password,
            user.password,
        ):
            raise ValidationError(
                _("Your credentials have changed."),
                code="credentials_changed",
            )

        if not has_valid_registered_session(request):
            raise ValidationError(
                _("Your session is no longer valid."),
                code="invalid_session",
            )

        if user.email.lower() == new_email:
            raise ValidationError(
                _("Choose a different email address."),
                code="email_unchanged",
            )

        now = timezone.now()

        recent_requests = EmailChangeRequest.objects.filter(
            user=user,
            created_at__gte=now - EMAIL_CHANGE_WINDOW,
        )

        if recent_requests.count() >= EMAIL_CHANGE_LIMIT:
            raise ValidationError(
                _("Too many requests. Please try again later."),
                code="email_change_limit",
            )

        if recent_requests.filter(
            created_at__gt=now - EMAIL_CHANGE_COOLDOWN
        ).exists():
            raise ValidationError(
                _("Please wait before requesting another link."),
                code="email_change_cooldown",
            )

        if User.objects.filter(
            email__iexact=new_email
        ).exclude(pk=user.pk).exists():
            raise ValidationError(
                _("This email address is unavailable."),
                code="email_unavailable",
            )

        EmailChangeRequest.objects.filter(
            user=user,
            used_at__isnull=True,
            revoked_at__isnull=True,
        ).update(
            revoked_at=now,
        )

        request.user = user

        require_two_factor_confirmation(
            request=request,
            action="change_email",
        )

        token = generate_email_change_token()

        EmailChangeRequest.objects.create(
            user=user,
            old_email=user.email,
            new_email=new_email,
            token_hash=hash_email_change_token(token),
            created_at=now,
            expires_at=now + EMAIL_CHANGE_TIMEOUT,
        )

        record_security_event(
            user=user,
            event_type=EventType.EMAIL_CHANGE_REQUESTED,
            outcome=Outcome.SUCCESS,
            request=request,
        )

        return {
            "old_email": user.email,
            "new_email": new_email,
            "token": token,
        }
