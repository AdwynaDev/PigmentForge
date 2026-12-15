from django.db import transaction

from .password_reset import request_password_reset
from .password_reset_confirmation import reset_account_password
from .password_reset_email import (
    send_password_reset_email,
    send_password_reset_complete_email,
)
from .preference_services import recipient_email_language, recipient_language


def get_request_language(request):
    language = getattr(
        request,
        "LANGUAGE_CODE",
        "en",
    ).split("-")[0].lower()

    if language not in {"fr", "en"}:
        return "en"

    return language


def initiate_password_recovery(*, request, email):
    language = get_request_language(request)

    result = request_password_reset(
        request=request,
        email=email,
    )

    if result is None:
        return

    transaction.on_commit(
        lambda: send_password_reset_email(
            email=result["email"],
            uid=result["uid"],
            token=result["token"],
            language=recipient_email_language(result["email"], language),
        ),
        robust=True,
    )


@transaction.atomic
def complete_password_recovery(
    *,
    request,
    uid,
    token,
    new_password,
):
    language = get_request_language(request)

    user = reset_account_password(
        uid=uid,
        token=token,
        new_password=new_password,
    )

    recipient = user.email

    transaction.on_commit(
        lambda: send_password_reset_complete_email(
            email=recipient,
            language=recipient_language(user, language),
        ),
        robust=True,
    )
    