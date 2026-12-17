"""Only the count, thresholds and private descriptive fields are editable."""

from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from apps.catalog.contribution_forms import CheckedBox

MAX_COUNT = 2_147_483_647


class PotCount(forms.IntegerField):
    def __init__(self, **kwargs):
        super().__init__(min_value=0, max_value=MAX_COUNT, **kwargs)

    def to_python(self, value):
        if value not in self.empty_values:
            raw = str(value).strip()
            if not raw.isascii() or not raw.isdigit() or len(raw) > 10:
                raise ValidationError(_("Enter a whole number of pots, zero or more."))
        return super().to_python(value)


class VersionForm(forms.Form):
    revision = forms.IntegerField(min_value=1, max_value=2**63 - 1, widget=forms.HiddenInput)


class InventoryForm(VersionForm):
    name = forms.CharField(label=_("Inventory name"), max_length=120)
    description = forms.CharField(
        label=_("Description"),
        max_length=1000,
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    threshold = PotCount(
        label=_("Low stock threshold"),
        initial=1,
        help_text=_("A paint is low on stock when its quantity is at or below this number."),
    )

    def __init__(self, *args, editing=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not editing:
            self.fields.pop("revision")

    def clean_name(self):
        return " ".join(self.cleaned_data["name"].split())


class StockForm(VersionForm):
    inventory_id = forms.UUIDField(widget=forms.HiddenInput)
    quantity = PotCount(label=_("Quantity (pots)"), initial=1)
    threshold = PotCount(
        label=_("Low stock threshold"),
        required=False,
        help_text=_(
            "Leave blank to use the inventory threshold. Enter 0 to flag only empty stock."
        ),
    )
    location = forms.CharField(label=_("Location"), max_length=160, required=False)
    notes = forms.CharField(
        label=_("Private notes"),
        max_length=3000,
        required=False,
        widget=forms.Textarea(attrs={"rows": 4}),
    )


class ConfirmationForm(VersionForm):
    confirm = forms.BooleanField(label=_("I confirm this action."), widget=CheckedBox)


class AdjustmentForm(VersionForm):
    delta = forms.TypedChoiceField(choices=(("1", "+1"), ("-1", "−1")), coerce=int)
