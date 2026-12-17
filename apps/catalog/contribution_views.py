"""Authenticated owner pages and separately authorized moderation for catalogue paints."""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import (
    require_http_methods,
    require_POST,
    require_safe,
)

from apps.inventory.selectors import attach_stock

from . import contributions as flow
from .browse import CategoryTree, browse_params, page_params
from .contribution_forms import (
    FeedbackForm,
    LinkForm,
    PrivatePaintForm,
    PublishForm,
    SubmitForm,
)
from .models import Category, Paint
from .views import catalogue_page

member = login_required(login_url="accounts:login", redirect_field_name=None)
show_or_submit = require_http_methods(["GET", "HEAD", "POST"])


def _page(request, template, context, status=200):
    response = catalogue_page(request, "catalog/" + template + ".html", context)
    response.status_code = status
    return response


def _list_page(request, items, *, reviewing=False):
    params = browse_params(request)
    size = int(params["size"])
    page = Paginator(items, size).get_page(params.get("page", 1))
    return _page(
        request,
        "moderation_queue" if reviewing else "private_list",
        {
            "current_inventory": None if reviewing else attach_stock(request.user, page, private=True),
            "page_obj": page,
            "params": page_params(size=size),
            "can_review": flow.can_review(request),
        },
    )


@never_cache
@require_safe
@member
def private_list(request):
    items = flow.own_paints(request.user).order_by("-updated_at", "pk")
    return _list_page(request, items)


@never_cache
@show_or_submit
@csrf_protect
@member
def private_form(request, pk=None):
    item = None
    initial = {}
    if pk is not None:
        item = get_object_or_404(flow.own_paints(request.user), pk=pk, status__in=flow.EDITABLE)
        initial = {key: getattr(item, key) for key in (*flow.PRIVATE, "revision")}
    form = PrivatePaintForm(
        request.POST if request.method == "POST" else None,
        initial=initial,
        editing=item is not None,
    )
    context = {"item": item, "form": form}
    if form.is_valid():
        try:
            saved = flow.save_private(request, form.cleaned_data, pk)
        except flow.Conflict as exc:
            return _page(request, "private_form", dict(context, problem=str(exc)), 409)
        return redirect("catalog:private_detail", pk=saved.pk)
    return _page(request, "private_form", context)


def _details(request, item, problem="", status=200):
    shared = None
    if item.shared_paint_id:
        shared = (
            Paint.objects.published()
            .select_related("brand")
            .filter(pk=item.shared_paint_id)
            .first()
        )
    return _page(
        request,
        "private_detail",
        {
            "item": item,
            "current_inventory": attach_stock(request.user, [item], private=True),
            "can_edit": item.status in flow.EDITABLE,
            "can_submit": item.status == flow.Status.PRIVATE,
            "shared": shared,
            "matches": flow.shared_matches(item)[:10],
            "personal_matches": flow.personal_matches(item),
            "history": item.events.only("kind", "created_at", "message")[:25],
            "problem": problem,
        },
        status,
    )


@never_cache
@require_safe
@member
def private_detail(request, pk):
    return _details(request, get_object_or_404(flow.own_paints(request.user), pk=pk))


@never_cache
@require_POST
@csrf_protect
@member
def private_submit(request, pk):
    item = get_object_or_404(flow.own_paints(request.user), pk=pk)
    form = SubmitForm(request.POST)
    if not form.is_valid():
        return _details(request, item, _("Confirm sharing before submitting this version."), 400)
    try:
        flow.submit(request, pk, form.cleaned_data)
    except flow.Conflict as exc:
        return _details(
            request, get_object_or_404(flow.own_paints(request.user), pk=pk), str(exc), 409
        )
    return redirect("catalog:private_detail", pk=pk)


@never_cache
@require_POST
@csrf_protect
@member
def mark_read(request, pk):
    item = get_object_or_404(flow.own_paints(request.user), pk=pk)
    revision = request.POST.get("revision")
    if revision != str(item.revision):
        return _details(
            request, item, _("Check the latest decision before marking it as read."), 409
        )
    try:
        flow.acknowledge(request, pk, item.revision)
    except flow.Conflict as exc:
        return _details(
            request, get_object_or_404(flow.own_paints(request.user), pk=pk), str(exc), 409
        )
    return redirect("catalog:private_detail", pk=pk)


@never_cache
@require_safe
@member
def moderation_queue(request):
    if not flow.can_review(request):
        raise PermissionDenied
    items = flow.pending_for(request.user).order_by("updated_at", "pk")
    return _list_page(request, items, reviewing=True)


def _review_forms(item, action, data, matches):
    initial = {"revision": item.revision}
    suggested = Category.objects.filter(
        Q(name__iexact=item.category) | Q(name_fr__iexact=item.category)
    ).values_list("pk", flat=True)[:2]
    fields = {key: getattr(item, key) for key in flow.PRODUCT}
    if len(suggested) == 1:
        fields["category_id"] = suggested[0]
    publish = PublishForm(
        data if action == "approve" else None,
        initial={**initial, **fields},
        auto_id="publish_%s",
        tree=CategoryTree(),
    )
    link = LinkForm(data if action == "link" else None, initial=initial, auto_id="link_%s")
    link.fields["target"].queryset = matches
    feedback = FeedbackForm(
        data if action == "feedback" else None,
        initial=initial,
        auto_id="feedback_%s",
    )
    return {"approve": publish, "link": link, "feedback": feedback}


@never_cache
@show_or_submit
@csrf_protect
@member
def review(request, pk):
    if not flow.can_review(request):
        raise PermissionDenied
    item = get_object_or_404(flow.pending_for(request.user), pk=pk)
    matches = flow.shared_matches(item)
    action = request.POST.get("action") if request.method == "POST" else None
    forms = _review_forms(item, action, request.POST, matches)
    problem, status = "", 200
    if request.method == "POST":
        if action not in forms:
            raise Http404
        if forms[action].is_valid():
            try:
                flow.decide(request, item.pk, action, forms[action].cleaned_data)
            except flow.Conflict as exc:
                problem, status = str(exc), 409
            else:
                return redirect("catalog:moderation_queue")
    return _page(
        request,
        "review",
        {
            "item": item,
            "matches": matches,
            "problem": problem,
            "history": item.events.only("kind", "message", "created_at")[:25],
            "publish_form": forms["approve"],
            "link_form": forms["link"],
            "feedback_form": forms["feedback"],
        },
        status,
    )
