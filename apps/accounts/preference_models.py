from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class AccountPreferences(models.Model):
    """Private, optional settings. Reading defaults never creates a record."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="account_preferences",
        primary_key=True,
    )
    revision = models.PositiveBigIntegerField(default=0, editable=False)
    language = models.CharField(
        _("Language"), max_length=4, default="auto",
        choices=[("auto", _("Browser preference")), ("fr", "Français"), ("en", "English")],
    )
    time_zone = models.CharField(_("Time zone"), max_length=100, blank=True, default="")
    currency = models.CharField(
        _("Preferred currency"), max_length=3, default="EUR",
        choices=[(code, code) for code in ("EUR", "USD", "GBP", "CHF", "CAD", "AUD", "JPY", "NZD", "PLN", "SEK", "NOK", "DKK")],
        help_text=_("Used for future budget entries. No amounts are converted."),
    )
    date_format = models.CharField(
        _("Date format"), max_length=6, default="locale",
        choices=[
            ("locale", _("Language default")), ("dmy", "31/12/2026"),
            ("mdy", "12/31/2026"), ("iso", "2026-12-31"),
        ],
    )
    start_page = models.CharField(
        _("Page after sign-in"), max_length=20, default="dashboard",
        choices=[
            ("dashboard", _("Dashboard")), ("account_overview", _("My account")),
            ("profile_edit", _("My profile")), ("notifications", _("Notifications")),
            ("preferences", _("Settings")),
        ],
    )
    page_size = models.PositiveSmallIntegerField(
        _("Items per page"), default=25,
        choices=[(n, str(n)) for n in (10, 25, 50, 100)],
        help_text=_("Applies to notifications and security history."),
    )
    theme = models.CharField(
        _("Theme"), max_length=6, default="dark",
        choices=[("dark", _("Dark")), ("light", _("Light")), ("system", _("System default"))],
    )
    accent = models.CharField(
        _("Accent colour"), max_length=10, default="copper",
        choices=[("copper", _("Copper")), ("jade", _("Jade")), ("violet", _("Violet")), ("blue", _("Blue"))],
    )
    text_size = models.CharField(
        _("Text size"), max_length=8, default="normal",
        choices=[("normal", _("Standard")), ("large", _("Large")), ("xl", _("Extra large"))],
    )
    density = models.CharField(
        _("Display density"), max_length=12, default="comfortable",
        choices=[("comfortable", _("Comfortable")), ("compact", _("Compact"))],
    )
    reduce_motion = models.BooleanField(_("Reduce animations"), default=False)
    notification_filter = models.CharField(
        _("Default notification filter"), max_length=6, default="all",
        choices=[("all", _("All")), ("unread", _("Unread")), ("read", _("Read"))],
    )
    inactivity_reminder = models.BooleanField(
        _("Email me after 12 months without activity"), default=False,
    )
    stock_email = models.BooleanField(_("Stock alerts by email"), default=False)
    collaboration_email = models.BooleanField(_("Collaboration updates by email"), default=False)
    digest = models.CharField(
        _("Email summary"), max_length=6, default="off",
        choices=[("off", _("Off")), ("daily", _("Daily")), ("weekly", _("Weekly"))],
    )

    class Meta:
        default_permissions = ()
