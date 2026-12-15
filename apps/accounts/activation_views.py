from django.core.exceptions import ValidationError
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from .activation import (
    activate_user,
    hash_token,
    validate_token_format,
)
from .activation_models import EmailVerificationToken
from .session_policy import is_privileged_user


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def activate(request, token):
    context = {}

    try:
        validate_token_format(token)

        if request.method == "POST":
            activate_user(raw_token=token)

            context["activation_success"] = True

        else:
            verification = (
                EmailVerificationToken.objects
                .select_related("user")
                .filter(token_hash=hash_token(token))
                .first()
            )

            if (
                verification is None
                or not verification.is_usable
                or verification.email != verification.user.email
                or verification.user.is_active
                or verification.user.email_verified_at is not None
                or is_privileged_user(verification.user)
                or verification.user.age_confirmed_at is None
            ):
                raise ValidationError(
                    "Invalid activation token."
                )

            context["activation_pending"] = True

    except ValidationError:
        context["activation_invalid"] = True

    response = render(
        request,
        "accounts/activate.html",
        context,
        status=400 if context.get("activation_invalid") else 200,
    )

    response["Referrer-Policy"] = "same-origin"
    response["X-Robots-Tag"] = "noindex, nofollow"

    return response
