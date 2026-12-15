import re

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _


RESERVED_USERNAMES = frozenset({
    "admin",
    "administrator",
    "administrateur",
    "superadmin",
    "root",
    "system",
    "systeme",
    "support",
    "moderator",
    "moderateur",
    "staff",
    "official",
    "officiel",
    "pigmentforge",
    "pigmentforgesupport",
    "pigmentforgeadmin",
    "security",
    "securite",
    "webmaster",
})


RESERVED_PREFIXES = (
    "admin",
    "superadmin",
    "moderator",
    "moderateur",
    "pigmentforge",
)


def normalize_username_for_security(username):
    return re.sub(
        r"[^a-z0-9]",
        "",
        username.lower(),
    )


def validate_username_security(username):
    if not isinstance(username, str):
        raise ValidationError(
            _("Invalid username."),
            code="invalid_username",
        )

    normalized = normalize_username_for_security(
        username
    )

    if not normalized:
        raise ValidationError(
            _("Invalid username."),
            code="invalid_username",
        )

    if (
        normalized in RESERVED_USERNAMES
        or normalized.startswith(RESERVED_PREFIXES)
    ):
        raise ValidationError(
            _("This username is reserved."),
            code="reserved_username",
        )
