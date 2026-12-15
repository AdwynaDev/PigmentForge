from django import forms
from django.utils.translation import gettext_lazy as _

from .avatar_presets import PRESET_KEYS, preset_png
from .avatar_processing import prepare_avatar


PRESET_LABELS = {
    "copper-drop": _("Copper drop"),
    "emerald-gem": _("Emerald gem"),
    "crimson-brush": _("Crimson brush"),
    "amethyst-palette": _("Amethyst palette"),
}
PRESETS = tuple((key, PRESET_LABELS[key]) for key in PRESET_KEYS)
ACTIONS = ("upload", "preset", "show", "hide", "remove")


class AvatarForm(forms.Form):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    action = forms.ChoiceField(choices=[(key, key) for key in ACTIONS])
    image = forms.FileField(
        required=False,
        label=_("Choose an image"),
        widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
    )
    preset = forms.ChoiceField(choices=PRESETS, required=False)

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        action = data["action"]
        upload = data.get("image")
        preset = data.get("preset")
        if (
            bool(upload) != (action == "upload")
            or bool(preset) != (action == "preset")
            or set(self.files) - {"image"}
            or (hasattr(self.files, "getlist") and len(self.files.getlist("image")) > 1)
        ):
            raise forms.ValidationError(_("Select one image or one gallery avatar."))
        if action == "upload":
            data["png"] = prepare_avatar(upload)
        elif action == "preset":
            data["png"] = preset_png(preset)
        return data
