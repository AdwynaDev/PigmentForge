from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .access import can_manage
from .browse import CatalogueFilters, CategoryTree, browse_params
from .contributions import can_review, own_paints
from .models import Paint


def catalogue_page(request, template, context):
    response = render(request, template, context)
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Referrer-Policy"] = "same-origin"
    return response


@never_cache
@require_safe
@login_required(login_url="accounts:login", redirect_field_name=None)
def index(request):
    params = browse_params(request)
    filters = CatalogueFilters(params, Paint.objects.published())
    items = filters.results().with_details()
    page = Paginator(items, int(params["size"])).get_page(params.get("page", 1))
    params["page"] = str(page.number)
    return catalogue_page(request, "catalog/index.html", {
        "can_review": can_review(request),
        "can_manage": can_manage(request),
        "unread_count": own_paints(request.user).filter(
            last_notice__user=request.user, last_notice__read_at__isnull=True,
        ).count(),
        "filters": filters,
        "params": params,
        "page_obj": page,
        "show_filters": any(params.get(key) for key in ("brand", "range", "category", "family")),
    })


@never_cache
@require_safe
@login_required(login_url="accounts:login", redirect_field_name=None)
def detail(request, pk):
    paint = get_object_or_404(Paint.objects.published().with_details(), pk=pk)
    return catalogue_page(request, "catalog/detail.html", {
        "paint": paint,
        "categories": CategoryTree().path(paint.category_id),
        "params": browse_params(request),
    })
