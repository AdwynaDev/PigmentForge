from django.db import transaction

from .email_change import request_email_change
from .email_change_confirmation import confirm_email_change
from .email_change_email import (
    send_email_change_verification,
    send_email_change_warning,
    send_email_change_complete,
)


def get_request_language(request):
    language = getattr(
        request,
        "LANGUAGE_CODE",
        "en",
    ).split("-")[0].lower()

    return language if language in {"fr", "en"} else "en"


def initiate_email_change(
    *,
    request,
    new_email,
    current_password,
):
    language = get_request_language(request)

    result = request_email_change(
        request=request,
        new_email=new_email,
        current_password=current_password,
    )

    transaction.on_commit(
        lambda: send_email_change_warning(
            email=result["old_email"],
            language=language,
        ),
        robust=True,
    )

    transaction.on_commit(
        lambda: send_email_change_verification(
            email=result["new_email"],
            token=result["token"],
            language=language,
        ),
        robust=True,
    )


@transaction.atomic
def complete_email_change(*, request, token):
    language = get_request_language(request)

    result = confirm_email_change(
        request=request,
        token=token,
    )

    for recipient in (
        result["old_email"],
        result["new_email"],
    ):
        transaction.on_commit(
            lambda email=recipient: send_email_change_complete(
                email=email,
                language=language,
            ),
            robust=True,
        )

    return result
