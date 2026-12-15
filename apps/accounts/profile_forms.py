from urllib.parse import urlsplit

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.utils.translation import gettext_lazy as _


PROFILE_FIELDS = (
    ("initials", _("Initials when no avatar is shared")),
    ("bio", _("Bio")),
    ("country", _("Country")),
    ("website", _("Portfolio or social link")),
)

validate_https = URLValidator(schemes=["https"])


def validate_profile_link(value):
    """Accept explicit HTTPS links. Never contact the submitted host."""
    if not value:
        return
    try:
        parts = urlsplit(value)
        valid = (
            parts.scheme == "https"
            and bool(parts.hostname)
            and (parts.port is None or parts.port > 0)
            and parts.username is None
            and parts.password is None
            and "\\" not in value
            and all(c.isprintable() and not c.isspace() for c in value)
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValidationError(
            _("Enter an HTTPS link without a username or password."),
            code="invalid_profile_link",
        )
    validate_https(value)


class ProfileForm(forms.Form):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    bio = forms.CharField(
        label=_("Bio"),
        max_length=500,
        required=False,
        help_text=_("Up to 500 characters."),
        widget=forms.Textarea(attrs={"rows": 4}),
    )
    country = forms.CharField(
        label=_("Country"),
        max_length=80,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "country-name"}),
    )
    website = forms.CharField(
        label=_("Portfolio or social link"),
        max_length=320,
        required=False,
        validators=[validate_profile_link],
        widget=forms.URLInput(attrs={"placeholder": "https://"}),
    )
    visible = forms.MultipleChoiceField(
        label=_("Show on the shared profile"),
        choices=PROFILE_FIELDS,
        widget=forms.CheckboxSelectMultiple,
        required=False,
        help_text=_("Your username is always shown when sharing is on."),
    )

    def clean_country(self):
        country = self.cleaned_data["country"]
        if not country.isprintable():
            raise ValidationError(_("Enter a country on a single line."))
        return country


class SharingForm(forms.Form):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    action = forms.ChoiceField(choices=(("publish", "publish"), ("unpublish", "unpublish")))
