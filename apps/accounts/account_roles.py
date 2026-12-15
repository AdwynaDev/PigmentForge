"""Public role labels for the current account. A label never grants a permission."""

from django.utils.translation import gettext_lazy as _


ADMINISTRATORS = "Administrators"
MODERATORS = "Moderators"
CATALOG_MANAGERS = "CatalogManagers"

ROLE_LABELS = {
    ADMINISTRATORS: _("Administrator"),
    MODERATORS: _("Moderator"),
    CATALOG_MANAGERS: _("Catalogue manager"),
}
PRIVILEGED_GROUPS = tuple(ROLE_LABELS)


def account_role_labels(user):
    if not user.is_authenticated:
        return (_("Guest"),)
    if not user.is_active:
        return ()
    groups = set(
        user.groups.filter(name__in=PRIVILEGED_GROUPS).values_list("name", flat=True)
    )
    labels = []
    if user.is_superuser:
        labels.append(_("Super administrator"))
    labels.extend(label for group, label in ROLE_LABELS.items() if group in groups)
    if user.is_staff and not user.is_superuser and ADMINISTRATORS not in groups:
        labels.append(_("Staff member"))
    return tuple(labels) or (_("Member"),)
