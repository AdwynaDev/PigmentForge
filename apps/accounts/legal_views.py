from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST, require_safe

from .legal_services import (
    ChoiceConflict, accepted_documents, confirm_document, pending_reviews,
    published_documents, record_marketing_choice,
)
from .models import MarketingChoice


def _private(response):
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Referrer-Policy"] = "same-origin"
    return response


@never_cache
@require_safe
def legal_documents(request):
    documents = {
        doc.document_type: doc for doc in published_documents(request.LANGUAGE_CODE)
    }
    return render(request, "accounts/legal_documents.html", {"documents": documents})


def _page(queryset, number):
    if len(number) > 10 or not number.isascii() or not number.isdecimal():
        number = "1"
    return Paginator(queryset, 10).get_page(number)


def _center(request, *, status=200):
    choices = MarketingChoice.objects.filter(user=request.user)
    current = choices.first()
    context = {
        "pending": pending_reviews(request.user, request.LANGUAGE_CODE),
        "history": _page(accepted_documents(request.user), request.GET.get("page", "1")),
        "latest_choice": current,
        "choices": _page(choices, request.GET.get("choices", "1")),
        "invalid": status == 400,
        "conflict": status == 409,
    }
    return _private(render(request, "accounts/legal_center.html", context, status=status))


@never_cache
@require_safe
@login_required(login_url="accounts:login", redirect_field_name=None)
def legal_center(request):
    return _center(request)


def _number(data, name):
    values = data.getlist(name)
    if len(values) != 1:
        return None
    raw = values[0]
    if len(raw) > 19 or not raw.isascii() or not raw.isdecimal():
        return None
    value = int(raw)
    if value <= 2**63 - 1:
        return value
    return None


@never_cache
@csrf_protect
@require_POST
@login_required(login_url="accounts:login", redirect_field_name=None)
def review_document(request):
    document_id = _number(request.POST, "document_id")
    if not document_id or request.POST.getlist("confirm") != ["on"]:
        return _center(request, status=400)
    try:
        confirm_document(request, document_id)
    except ChoiceConflict:
        return _center(request, status=409)
    messages.success(request, _("Your confirmation has been recorded."))
    return _private(redirect("accounts:legal_center"))


@never_cache
@csrf_protect
@require_POST
@login_required(login_url="accounts:login", redirect_field_name=None)
def marketing_choice(request):
    revision = _number(request.POST, "revision")
    action = request.POST.getlist("action")
    consent = request.POST.getlist("opt_in")
    if revision is None or (action, consent) not in (
        (["subscribe"], ["on"]), (["withdraw"], []),
    ):
        return _center(request, status=400)
    try:
        record_marketing_choice(request, opted_in=action == ["subscribe"], revision=revision)
    except ChoiceConflict:
        return _center(request, status=409)
    messages.success(request, _("Your promotional email choice has been saved."))
    return _private(redirect("accounts:legal_center"))
