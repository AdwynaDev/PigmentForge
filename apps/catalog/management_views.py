"""Member-only catalogue administration. Every write also rechecks the staff grant."""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_safe

from .access import can_manage
from .browse import CategoryTree, browse_params, page_params
from .catalog_management import (
    Action,
    Conflict,
    Kind,
    StaleForm,
    apply_change,
    check_operation,
    entries,
    version_token,
)
from .management_forms import EntryForm, StateForm
from .models import CatalogChange
from .views import catalogue_page


def _manager(view):
    @never_cache
    @login_required(login_url="accounts:login", redirect_field_name=None)
    @wraps(view)
    def checked(request, *args, **kwargs):
        if not can_manage(request):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return checked


def _label(tree, item):
    item.path_label = " › ".join(c.label for c in tree.path(item.pk))


@_manager
@require_safe
def manage(request):
    kind = request.GET.get("kind", Kind.BRAND)
    rows = entries(kind)
    params = browse_params(request)
    size = int(params["size"])
    query = " ".join(params.get("q", "").split())[:150]
    if query:
        match = Q(name__icontains=query)
        if kind == Kind.RANGE:
            match |= Q(brand__name__icontains=query)
        elif kind == Kind.CATEGORY:
            match |= Q(name_fr__icontains=query)
        rows = rows.filter(match)
    page = Paginator(rows, size).get_page(params.get("page"))
    if kind == Kind.CATEGORY:
        tree = CategoryTree()
        for item in page:
            _label(tree, item)
    return catalogue_page(
        request,
        "catalog/manage.html",
        {
            "kind": kind,
            "q": query,
            "page_obj": page,
            "params": page_params(kind=kind, size=size, q=query or None),
        },
    )


@_manager
@require_safe
def history(request):
    params = browse_params(request)
    size = int(params["size"])
    events = CatalogChange.objects.defer("reassignment")
    return catalogue_page(
        request,
        "catalog/manage_history.html",
        {
            "page_obj": Paginator(events, size).get_page(params.get("page")),
            "params": page_params(size=size),
        },
    )


def _form_page(request, kind, pk, action):
    check_operation(kind, action)
    item, initial = None, {}
    if pk is not None:
        if pk > 2**63 - 1:
            raise Http404
        item = get_object_or_404(entries(kind), pk=pk)
        if kind == Kind.CATEGORY:
            _label(CategoryTree(), item)
        if request.method != "POST":
            initial["token"] = version_token(request.user, kind, item, action)
    data = request.POST if request.method == "POST" else None
    if action in (Action.CREATE, Action.UPDATE):
        form = EntryForm(data, initial=initial, item=item, kind=kind)
        template = "catalog/manage_form.html"
    else:
        form = StateForm(data, initial=initial, item=item, action=action)
        template = "catalog/manage_confirm.html"
    context = {"item": item, "kind": kind, "action": action, "form": form}
    if form.is_valid():
        try:
            apply_change(request, kind, pk, action, form.cleaned_data)
        except Conflict as exc:
            context["problem"] = str(exc)
            context["reload_required"] = isinstance(exc, StaleForm)
        else:
            messages.success(request, _("Catalogue updated."), fail_silently=True)
            return redirect(reverse("catalog:manage") + "?kind=" + kind + "#main-content")
    response = catalogue_page(request, template, context)
    if "problem" in context:
        response.status_code = 409
    return response


@_manager
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def edit(request, kind, pk=None):
    return _form_page(request, kind, pk, Action.CREATE if pk is None else Action.UPDATE)


@_manager
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def change_state(request, kind, pk, action):
    if action not in (Action.ARCHIVE, Action.RESTORE, Action.DELETE):
        raise Http404
    return _form_page(request, kind, pk, action)
