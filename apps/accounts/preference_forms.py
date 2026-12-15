from functools import lru_cache
from zoneinfo import available_timezones

from django import forms
from django.utils.translation import gettext_lazy as _

from .preference_models import AccountPreferences


@lru_cache(maxsize=1)
def _time_zones():
    return tuple(
        (zone, zone.replace("_", " "))
        for zone in sorted(available_timezones())
        if zone == "UTC" or ("/" in zone and not zone.startswith(("posix/", "right/")))
    )


class RevisionForm(forms.Form):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)


class ResetPreferencesForm(RevisionForm):
    confirm = forms.BooleanField(label=_("Restore the default preferences for my account."))


class PreferenceForm(forms.ModelForm):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)

    class Meta:
        model = AccountPreferences
        fields = ()


class RegionForm(PreferenceForm):
    time_zone = forms.ChoiceField(label=_("Time zone"), required=False)

    class Meta(PreferenceForm.Meta):
        fields = ("language", "time_zone", "currency", "date_format")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["time_zone"].choices = [
            ("", _("Site default")), *_time_zones(),
        ]


class DisplayForm(PreferenceForm):
    class Meta(PreferenceForm.Meta):
        fields = (
            "start_page", "page_size", "theme", "accent",
            "text_size", "density", "reduce_motion",
        )


class NotificationForm(PreferenceForm):
    class Meta(PreferenceForm.Meta):
        fields = (
            "notification_filter", "inactivity_reminder", "stock_email",
            "collaboration_email", "digest",
        )


SECTIONS = {
    "region": (_("Language and region"), RegionForm),
    "display": (_("Display and navigation"), DisplayForm),
    "notifications": (_("Notification preferences"), NotificationForm),
}
