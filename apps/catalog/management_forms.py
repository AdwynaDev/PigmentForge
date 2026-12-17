"""Small, explicit sets of writable fields. No status, actor or owner fields."""

from django import forms
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from .browse import CategoryTree
from .catalog_management import Action, Kind
from .contribution_forms import CategoryChoice, CheckedBox
from .models import Brand, Category


def _token():
    return forms.CharField(max_length=64, widget=forms.HiddenInput)


def _categories(item, *, required):
    tree = CategoryTree()
    excluded = tree.with_descendants([item.pk]) if item else set()
    field = CategoryChoice(
        label=_("Replacement category") if required else _("Parent category"),
        queryset=Category.objects.exclude(pk__in=excluded).order_by("name", "pk"),
        required=required,
        empty_label=_("Choose a destination") if required else _("Top level"),
    )
    field.tree = tree
    if required and not field.queryset.exists():
        field.help_text = _("Create a category outside this branch first.")
    return field


class EntryForm(forms.Form):
    name = forms.CharField(max_length=150, label=_("Name"))

    def __init__(self, *args, kind, item, **kwargs):
        super().__init__(*args, **kwargs)
        if item:
            self.initial["name"] = item.name
            self.fields["token"] = _token()
        if kind == Kind.RANGE:
            allowed = Q(is_archived=False)
            if item:
                self.initial["brand"] = item.brand_id
                own = Q(pk=item.brand_id)
                allowed = own if item.paint_count else allowed | own
            self.fields["brand"] = forms.ModelChoiceField(
                label=_("Brand"), queryset=Brand.objects.filter(allowed).order_by("name", "pk")
            )
        elif kind == Kind.CATEGORY:
            self.fields["name_fr"] = forms.CharField(
                max_length=150, required=False, label=_("French name")
            )
            self.fields["parent"] = _categories(item, required=False)
            if item:
                self.initial.update(name_fr=item.name_fr, parent=item.parent_id)

    def clean(self):
        data = super().clean()
        for field in ("name", "name_fr"):
            if field in data:
                data[field] = " ".join(data[field].split())
        return data


class StateForm(forms.Form):
    token = _token()

    def __init__(self, *args, action, item, **kwargs):
        super().__init__(*args, **kwargs)
        if action == Action.DELETE and (item.paint_count or item.child_count):
            self.fields["replacement"] = _categories(item, required=True)
        self.fields["confirm"] = forms.BooleanField(
            label=_("I confirm this change."), widget=CheckedBox
        )
