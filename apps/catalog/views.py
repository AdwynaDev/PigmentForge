from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from apps.inventory.selectors import attach_stock

from .access import can_manage, can_merge
from .browse import CatalogueFilters, CategoryTree, browse_params
from .contributions import can_review, own_paints
from .models import Paint, PaintMerge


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
        "can_merge": can_merge(request),
        "unread_count": own_paints(request.user).filter(
            last_notice__user=request.user, last_notice__read_at__isnull=True,
        ).count(),
        "current_inventory": attach_stock(request.user, page),
        "filters": filters,
        "params": params,
        "page_obj": page,
        "show_filters": any(params.get(key) for key in ("brand", "range", "category", "family")),
    })


@never_cache
@require_safe
@login_required(login_url="accounts:login", redirect_field_name=None)
def detail(request, pk):
    paint = Paint.objects.published().with_details().filter(pk=pk).first()
    if paint is None:
        retired = get_object_or_404(
            PaintMerge.objects.filter(target__in=Paint.objects.published()).only("target_id"),
            other_id=pk, other__status=Paint.Status.ARCHIVED,
        )
        params = browse_params(request) if request.GET else None
        return redirect(reverse("catalog:detail", args=[retired.target_id], query=params))
    return catalogue_page(request, "catalog/detail.html", {
        "current_inventory": attach_stock(request.user, [paint]),
        "paint": paint,
        "categories": CategoryTree().path(paint.category_id),
        "params": browse_params(request),
    })
