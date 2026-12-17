"""Private inventory pages. Every write goes through the same owner-locked services."""

from functools import wraps
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from apps.catalog.browse import browse_params, page_params

from . import selectors, services
from .forms import AdjustmentForm, ConfirmationForm, InventoryForm, StockForm, VersionForm
from .models import Inventory, StockEvent

show_or_submit = require_http_methods(["GET", "HEAD", "POST"])
member = login_required(login_url="accounts:login", redirect_field_name=None)


def _page(request, template, *, status=200, **context):
    response = render(request, "inventory/" + template + ".html", context, status=status)
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Referrer-Policy"] = "same-origin"
    return response


def private(view):
    @never_cache
    @member
    @csrf_protect
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except services.Conflict as exc:
            return _page(request, "conflict", status=409, problem=str(exc))

    return wrapped


def _pages(request, items, **filters):
    options = browse_params(request)
    size = int(options["size"])
    return {
        "page_obj": Paginator(items, size).get_page(options.get("page", 1)),
        "params": page_params(size=size, **filters),
    }


def _done(request, message, target="index", **kwargs):
    messages.success(request, message)
    return redirect(reverse("inventory:" + target, kwargs=kwargs, fragment="main-content"))


def _posted(request):
    return request.POST if request.method == "POST" else None


@private
@require_safe
def index(request):
    current = selectors.current_inventory(request.user)
    q = request.GET.get("q", "").replace("\x00", "").strip()[:160]
    state = request.GET.get("state")
    if state not in ("low", "zero"):
        state = "all"
    lines = selectors.stock(request.user, current)
    return _page(
        request,
        "index",
        current=current,
        q=q,
        state=state,
        **selectors.totals(lines),
        **_pages(
            request,
            selectors.filtered(lines, q, state),
            q=q or None,
            state=state if state != "all" else None,
        ),
    )


@private
@require_safe
def inventory_list(request):
    archived = request.GET.get("archived") == "1"
    items = selectors.inventories(request.user, archived)
    return _page(
        request,
        "list",
        archived=archived,
        current=selectors.current_inventory(request.user),
        **_pages(request, items, archived=1 if archived else None),
    )


@private
@require_safe
def history(request):
    current = selectors.current_inventory(request.user)
    items = StockEvent.objects.filter(inventory=current, inventory__owner=request.user)
    return _page(request, "history", current=current, **_pages(request, items))


@private
@show_or_submit
def inventory_form(request, pk=None):
    item = None
    initial = {}
    resume = None
    if pk:
        item = get_object_or_404(Inventory, owner=request.user, pk=pk, is_archived=False)
        initial = {
            field: getattr(item, field)
            for field in ("name", "description", "threshold", "revision")
        }
    elif request.GET.get("kind") in ("shared", "private"):
        try:
            product_id = UUID(request.GET.get("product", ""))
        except ValueError as exc:
            raise Http404 from exc
        resume = {"kind": request.GET["kind"], "pk": product_id}
        selectors.source(request.user, **resume)
    form = InventoryForm(_posted(request), initial=initial, editing=bool(pk))
    if form.is_valid():
        item = services.save_inventory(request, form.cleaned_data, pk)
        if resume:
            return _done(request, _("Inventory created"), "add", **resume)
        return _done(
            request,
            _("Inventory updated") if pk else _("Inventory created"),
            "index" if item.is_active else "list",
        )
    return _page(request, "form", form=form, inventory=item)


@private
@require_POST
def activate(request, pk):
    get_object_or_404(Inventory, owner=request.user, pk=pk, is_archived=False)
    form = VersionForm(request.POST)
    if not form.is_valid():
        raise services.Conflict(_("Check your selection and try again."))
    services.change_inventory(request, pk, StockEvent.Action.ACTIVATE, form.cleaned_data)
    return _done(request, _("Inventory selected"))


@private
@show_or_submit
def inventory_state(request, pk, action):
    restoring = action == StockEvent.Action.RESTORE
    item = get_object_or_404(Inventory, owner=request.user, pk=pk, is_archived=restoring)
    form = ConfirmationForm(_posted(request), initial={"revision": item.revision})
    if form.is_valid():
        services.change_inventory(request, pk, action, form.cleaned_data)
        if restoring:
            return _done(request, _("Inventory restored"))
        return _done(request, _("Inventory archived"), "list")
    return _page(
        request,
        "confirm",
        form=form,
        inventory=item,
        action=action,
        **selectors.totals(selectors.stock(request.user, item)),
    )


def _line(request, pk):
    current = selectors.current_inventory(request.user)
    return get_object_or_404(selectors.details(selectors.stock(request.user, current)), pk=pk)


@private
@show_or_submit
def stock_form(request, pk, kind=None):
    line = None
    if kind:
        product = selectors.source(request.user, kind, pk)
        current = selectors.current_inventory(request.user)
        if current is None:
            if request.method == "POST":
                raise services.Conflict(_("Check your selection and try again."))
            return redirect(
                reverse(
                    "inventory:create", query={"kind": kind, "product": pk}, fragment="main-content"
                )
            )
        if request.method != "POST":
            existing = (
                selectors.stock(request.user, current)
                .filter(**selectors.source_key(product))
                .first()
            )
            if existing:
                return redirect("inventory:line_edit", pk=existing.pk)
        initial = {"inventory_id": current.pk, "revision": current.revision}
        target = {"kind": kind, "product_id": pk}
    else:
        line = _line(request, pk)
        current = line.inventory
        product = line.product
        initial = {
            field: getattr(line, field)
            for field in ("inventory_id", "revision", "quantity", "location", "threshold", "notes")
        }
        target = {"pk": pk}
    form = StockForm(_posted(request), initial=initial)
    if form.is_valid():
        services.change_stock(request, form.cleaned_data, **target)
        return _done(request, _("Stock updated") if line else _("Paint added"))
    return _page(
        request,
        "stock_form",
        current=current,
        product=product,
        private=bool(line.private_paint_id) if line else kind == "private",
        line=line,
        form=form,
    )


@private
@require_POST
def adjust(request, pk):
    _line(request, pk)
    form = AdjustmentForm(request.POST)
    if not form.is_valid():
        raise services.Conflict(_("Check your selection and try again."))
    services.change_stock(request, form.cleaned_data, pk=pk)
    return _done(request, _("Stock updated"))


@private
@show_or_submit
def remove(request, pk):
    line = _line(request, pk)
    form = ConfirmationForm(_posted(request), initial={"revision": line.revision})
    if form.is_valid():
        services.change_stock(request, form.cleaned_data, pk=pk, remove=True)
        return _done(request, _("Paint removed"))
    return _page(
        request, "confirm", inventory=line.inventory, line=line, form=form, action="remove"
    )
