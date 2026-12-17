"""Authenticated review pages for duplicates in the published catalogue."""

from datetime import date
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.formats import date_format
from django.utils.translation import get_language, gettext_lazy
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_safe

from .access import can_merge
from .browse import browse_params, page_params
from .contribution_forms import CheckedBox
from .duplicates import candidates
from .models import PaintMerge
from .paint_merges import StaleReview, merge, review
from .views import catalogue_page


class MergeForm(forms.Form):
    token = forms.CharField(max_length=128, widget=forms.HiddenInput)
    confirm = forms.BooleanField(
        widget=CheckedBox,
        label=gettext_lazy("I checked both sources and confirm which paint to keep."),
    )


def _reviewer(view):
    @never_cache
    @login_required(login_url="accounts:login", redirect_field_name=None)
    @wraps(view)
    def checked(request, *args, **kwargs):
        if not can_merge(request):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return checked


def _listing(request, template, entries):
    params = browse_params(request)
    size = int(params["size"])
    page = Paginator(entries, size).get_page(params.get("page"))
    return catalogue_page(request, template, {"page_obj": page, "params": page_params(size=size)})


@_reviewer
@require_safe
def duplicates(request):
    return _listing(request, "catalog/duplicate_list.html", candidates())


@_reviewer
@require_safe
def history(request):
    return _listing(request, "catalog/duplicate_history.html", PaintMerge.objects.all())


def _rows(current, date_pattern):
    french = (get_language() or "").startswith("fr")

    def labels(values):
        return [fr if french and fr else name for _, name, fr in values]

    def render(key, value):
        if key == "category_path":
            return " › ".join(labels(value))
        if key == "price_date" and value:
            return date_format(date.fromisoformat(value), date_pattern)
        if key == "families":
            return " · ".join(sorted(labels(value), key=str.casefold))
        if key in {"price_eur", "volume_ml"} and value:
            return value.replace(".", ",") if french else value
        return value

    for key, label in (
        ("name", _("Paint name")),
        ("brand", _("Brand")),
        ("range", _("Range")),
        ("reference", _("Manufacturer reference")),
        ("barcode", _("Barcode")),
        ("category_path", _("Category path")),
        ("families", _("Colour families")),
        ("hex_colour", _("Colour code")),
        ("volume_ml", _("Volume (ml)")),
        ("description", _("Description")),
        ("source", _("Source")),
        ("source_url", _("Source URL")),
        ("price_eur", _("Indicative price (EUR)")),
        ("price_source", _("Price source")),
        ("price_date", _("Price date")),
    ):
        left, right = current.keep_before[key], current.other_before[key]
        yield {
            "label": label,
            "keep": render(key, left),
            "other": render(key, right),
            "different": left != right,
        }


@_reviewer
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def preview(request, keep_id, other_id):
    template = "catalog/duplicate_preview.html"
    submitted = request.method == "POST"
    form = MergeForm(request.POST if submitted else None)
    try:
        if form.is_valid():
            merge(request, keep_id, other_id, form.cleaned_data)
            messages.success(request, _("Paints merged."), fail_silently=True)
            return redirect(reverse("catalog:duplicates") + "#main-content")
        current = review(request.user, keep_id, other_id)
    except StaleReview as exc:
        if not submitted:
            raise Http404 from exc
        problem = _("This comparison is out of date. Review the current paints before merging.")
        response = catalogue_page(request, template, {"problem": problem})
        response.status_code = 409
        return response

    if submitted:
        # Keep validation errors but never echo or carry forward a previous consent.
        form.data = {"token": current.token}
    else:
        form.initial["token"] = current.token
    pair = current.pair
    families = set(pair.keep.families.all()) | set(pair.other.families.all())
    return catalogue_page(
        request,
        template,
        {
            "form": form,
            "pair": pair,
            "rows": list(_rows(current, request.forge_date)),
            "family_union": sorted((c.label for c in families), key=str.casefold),
            "keep_count": current.keep_count,
            "other_count": current.other_count,
            "redirect_count": current.redirect_count,
        },
    )
