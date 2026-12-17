"""Read-only search of published references, independent of any inventory."""

from django import forms
from django.db.models import F, Q, Value
from django.db.models.functions import Lower, NullIf
from django.http import QueryDict
from django.utils.translation import gettext_lazy as _

from .models import Brand, Category, ColourFamily, PaintRange

PAGE_SIZES = (25, 50, 100)
SORTS = (
    ("name", _("Name (A to Z)")), ("-name", _("Name (Z to A)")),
    ("brand", _("Brand (A to Z)")), ("-brand", _("Brand (Z to A)")),
    ("reference", _("Reference (ascending)")), ("-reference", _("Reference (descending)")),
    ("price", _("Lowest price first")), ("-price", _("Highest price first")),
)
VIEWS = (("grid", _("Grid")), ("list", _("List")))


def page_params(**values):
    """Build a QueryDict with just the fields allowed in this list's page links."""
    params = QueryDict(mutable=True)
    for name, value in values.items():
        if value is not None:
            params[name] = str(value)
    return params


def browse_params(request):
    """Keep only known catalogue fields in navigation and return links."""
    params = request.GET.copy()
    for key in list(params):
        if key not in {"q", "brand", "range", "category", "family", "sort", "view", "size", "page"}:
            del params[key]

    preferred = request.account_preferences.page_size
    if params.get("size") not in {str(n) for n in PAGE_SIZES}:
        params["size"] = str(preferred if preferred in PAGE_SIZES else 25)
    for key, choices in (("sort", SORTS), ("view", VIEWS)):
        if params.get(key) not in dict(choices):
            params[key] = choices[0][0]
    page = params.get("page", "")
    if len(page) > 9 or not page.isascii() or not page.isdecimal() or int(page) < 1:
        params.pop("page", None)
    if "q" in params:
        params["q"] = params["q"].strip()
    return params


class CategoryTree:
    """Load parent links once and build paths without recursive database queries."""

    def __init__(self):
        self.nodes = Category.objects.in_bulk()

    def path(self, pk):
        path = []
        seen = set()
        while pk in self.nodes and pk not in seen:
            seen.add(pk)
            path.append(self.nodes[pk])
            pk = self.nodes[pk].parent_id
        return path[::-1]

    def choices(self, paints):
        ids = paints.values_list("category_id", flat=True).distinct()
        included = {node.pk for pk in ids for node in self.path(pk)}
        choices = [
            (str(pk), " › ".join(node.label for node in self.path(pk)))
            for pk in included
        ]
        return sorted(choices, key=lambda pair: pair[1].casefold())

    def with_descendants(self, selected):
        selected_ids = {int(value) for value in selected}
        return [
            pk for pk in self.nodes
            if any(node.pk in selected_ids for node in self.path(pk))
        ]


class CatalogueFilters(forms.Form):
    q = forms.CharField(label=_("Name, brand, range or reference"), max_length=120, required=False,
                        widget=forms.TextInput(attrs={"type": "search", "size": 35}))
    brand = forms.MultipleChoiceField(label=_("Brands"), required=False, widget=forms.CheckboxSelectMultiple)
    range = forms.MultipleChoiceField(label=_("Ranges"), required=False, widget=forms.CheckboxSelectMultiple)
    category = forms.MultipleChoiceField(label=_("Categories"), required=False, widget=forms.CheckboxSelectMultiple)
    family = forms.MultipleChoiceField(label=_("Colour families"), required=False, widget=forms.CheckboxSelectMultiple)
    sort = forms.ChoiceField(label=_("Sort by"), choices=SORTS)
    view = forms.ChoiceField(label=_("Display"), choices=VIEWS)
    size = forms.ChoiceField(label=_("Per page"), choices=[(str(n), str(n)) for n in PAGE_SIZES])

    def __init__(self, params, paints):
        super().__init__(params)
        self.paints = paints
        self.tree = CategoryTree()
        brands = Brand.objects.filter(pk__in=paints.values("brand_id")).order_by(Lower("name"))
        self.fields["brand"].choices = [(str(item.pk), item.name) for item in brands]
        ranges = PaintRange.objects.filter(
            pk__in=paints.values("paint_range_id")
        ).select_related("brand").order_by(Lower("brand__name"), Lower("name"))
        self.fields["range"].choices = [
            (str(item.pk), f"{item.brand.name} · {item.name}") for item in ranges
        ]
        self.fields["category"].choices = self.tree.choices(paints)
        families = ColourFamily.objects.filter(paints__in=paints).distinct()
        self.fields["family"].choices = sorted(
            [(str(item.pk), item.label) for item in families], key=lambda pair: pair[1].casefold()
        ) + [("unknown", _("Unclassified"))]

    def clean_q(self):
        query = self.cleaned_data["q"]
        if len(query.split()) > 12:
            raise forms.ValidationError(_("Search for up to 12 words at a time."))
        return query

    def results(self):
        if not self.is_valid():
            return self.paints.none()

        items = self.paints
        data = self.cleaned_data
        search = Q()
        for term in data["q"].split():
            search &= (
                Q(name__icontains=term) | Q(lookup_brand__icontains=term)
                | Q(reference__icontains=term) | Q(lookup_range__icontains=term)
                | Q(barcode__icontains=term)
            )
        if search:
            items = items.matching_or_merged(search)
        if data["brand"]:
            items = items.filter(brand_id__in=data["brand"])
        if data["range"]:
            items = items.filter(paint_range_id__in=data["range"])
        if data["category"]:
            items = items.filter(category_id__in=self.tree.with_descendants(data["category"]))
        if data["family"]:
            families = set(data["family"])
            match = Q(families__in=families - {"unknown"})
            if "unknown" in families:
                match |= Q(families__isnull=True)
            items = items.filter(match).distinct()

        sort = data["sort"]
        column = {
            "name": Lower("name"),
            "brand": Lower("brand__name"),
            "reference": NullIf(Lower("reference"), Value("")),
            "price": F("price_eur"),
        }[sort.lstrip("-")]
        ordering = column.desc(nulls_last=True) if sort.startswith("-") else column.asc(nulls_last=True)
        return items.order_by(ordering, Lower("name"), "pk")
