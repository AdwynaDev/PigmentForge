from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from .activation_forms import ResendActivationForm
from .activation_resend import resend_activation_email


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def resend_activation(request):
    language = getattr(
        request,
        "LANGUAGE_CODE",
        "en",
    ).split("-")[0]

    if language not in ("fr", "en"):
        language = "en"

    if request.method == "POST":
        form = ResendActivationForm(request.POST)

        if form.is_valid():
            resend_activation_email(
                email=form.cleaned_data["email"],
                language=language,
            )

            return redirect(
                "accounts:resend_activation_complete"
            )

    else:
        form = ResendActivationForm()

    return render(
        request,
        "accounts/resend_activation.html",
        {"form": form},
    )


@never_cache
@require_http_methods(["GET"])
def resend_activation_complete(request):
    return render(
        request,
        "accounts/resend_activation_complete.html",
    )
