"""Form allowlists. No owner, publication status or reviewer ID comes from a browser."""

from decimal import Decimal

from django import forms
from django.utils.translation import gettext_lazy as _

from .models import Category, ContributionEvent, Paint
from .validators import validate_barcode


class ProductFields(forms.Form):
    name = forms.CharField(label=_("Paint name"), max_length=150)
    brand = forms.CharField(label=_("Brand"), max_length=150)
    paint_range = forms.CharField(label=_("Range"), max_length=150, required=False)
    reference = forms.CharField(label=_("Manufacturer reference"), max_length=80, required=False)
    barcode = forms.CharField(
        label=_("Barcode"),
        max_length=13,
        required=False,
        validators=[validate_barcode],
    )
    volume_ml = forms.DecimalField(
        label=_("Volume (ml)"),
        required=False,
        min_value=Decimal("0.01"),
        max_digits=8,
        decimal_places=2,
        localize=True,
    )
    hex_colour = forms.RegexField(
        label=_("Colour code"),
        regex=r"\A#[0-9A-Fa-f]{6}\Z",
        required=False,
        help_text=_("Use the format #RRGGBB."),
        error_messages={"invalid": _("Use the format #RRGGBB.")},
        max_length=7,
    )
    source = forms.CharField(
        label=_("Source"),
        max_length=255,
        help_text=_(
            "For example, the bottle label or the manufacturer's catalogue. Avoid personal details."
        ),
    )

    def clean(self):
        data = super().clean()
        for key in ("name", "brand", "paint_range", "category", "reference", "source"):
            if key in data:
                data[key] = " ".join(data[key].split())
        if data.get("hex_colour"):
            data["hex_colour"] = data["hex_colour"].upper()
        return data


def revision_field():
    return forms.IntegerField(min_value=1, max_value=2**63 - 1, widget=forms.HiddenInput)


class PrivatePaintForm(ProductFields):
    category = forms.CharField(label=_("Category"), max_length=150)
    notes = forms.CharField(
        label=_("Personal notes"),
        max_length=3000,
        required=False,
        help_text=_("Only you can see these notes. They are never submitted for review."),
        widget=forms.Textarea(attrs={"rows": 4}),
    )
    field_order = ("name", "brand", "paint_range", "category")

    def __init__(self, *args, editing=False, **kwargs):
        super().__init__(*args, **kwargs)
        if editing:
            self.fields["revision"] = revision_field()


class SubmitForm(forms.Form):
    revision = revision_field()
    confirm = forms.ChoiceField(choices=[("on", _("Submit for review"))])


class CategoryChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return " › ".join(c.label for c in self.tree.path(obj.pk))


class CheckedBox(forms.CheckboxInput):
    """Only accept the value sent by a checked, standard HTML checkbox."""

    def value_from_datadict(self, data, files, name):
        if hasattr(data, "getlist"):
            return data.getlist(name) == ["on"]
        return data.get(name) == "on"


class PublishForm(ProductFields):
    revision = revision_field()
    category_id = CategoryChoice(label=_("Catalogue category"), queryset=Category.objects.none())
    verified = forms.BooleanField(
        widget=CheckedBox, label=_("I have checked the source and the publication rights.")
    )

    def __init__(self, *args, tree, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category_id"].queryset = Category.objects.order_by("name", "pk")
        self.fields["category_id"].tree = tree


class PaintChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return " · ".join(
            filter(
                None,
                (
                    obj.brand.name,
                    str(obj.paint_range or ""),
                    obj.name,
                    obj.reference,
                    obj.barcode,
                    str(obj.pk),
                ),
            )
        )


class LinkForm(forms.Form):
    revision = revision_field()
    target = PaintChoice(label=_("Existing catalogue paint"), queryset=Paint.objects.none())
    verified = forms.BooleanField(
        widget=CheckedBox, label=_("I have checked the source and the match.")
    )


class FeedbackForm(forms.Form):
    revision = revision_field()
    kind = forms.ChoiceField(
        label=_("Decision"),
        choices=[
            ("", _("Select a decision")),
            (ContributionEvent.Kind.CHANGES, _("Request more information")),
            (ContributionEvent.Kind.REJECTED, _("Decline the submission")),
        ],
    )
    message = forms.CharField(
        label=_("Message to the painter"),
        max_length=1000,
        help_text=_("Explain what is missing or why the submission was declined."),
        widget=forms.Textarea(attrs={"rows": 4}),
    )
