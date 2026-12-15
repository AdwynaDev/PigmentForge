"""Public labels and bilingual search terms for the private settings menu."""

from unicodedata import combining, normalize

from django.urls import reverse
from django.utils.translation import gettext_lazy as _


# Search the fixed navigation catalogue, never the contents of an account.
_LINKS = (
    (
        "region",
        _("Language and region"),
        _("Language, time zone, currency and date format"),
        "langue région français anglais fuseau horaire devise monnaie date format "
        "french english language region timezone time zone currency euro",
    ),
    (
        "display",
        _("Display and navigation"),
        _("Start page, pagination and appearance"),
        "affichage navigation accueil connexion pagination apparence thème "
        "texte taille densité couleur contraste animations mouvements réduits "
        "home login page size theme dark light text density accent contrast reduced motion",
    ),
    (
        "notifications",
        _("Notification preferences"),
        _("Default filter and optional messages"),
        "notifications filtre défaut lu non lus messages facultatifs alertes résumé "
        "read unread filter optional messages digest inactivité rappel inactivity reminder",
    ),
    (
        "account_overview",
        _("My account"),
        _("Account status"),
        "conservation conserver désactiver désactivation suppression annulation "
        "retention keep deactivate deactivation deletion cancellation",
    ),
    (
        "profile_edit",
        _("My profile"),
        _("Bio, country, portfolio and sharing"),
        "profil biographie pays portfolio réseaux sociaux partage visibilité confidentialité "
        "profile bio country privacy social link sharing",
    ),
    (
        "avatar_settings",
        _("Manage avatar"),
        _("Gallery, uploads and avatar visibility"),
        "avatar photo image galerie importer initiales visibilité "
        "gallery upload initials visibility",
    ),
    ("change_username", _("Change username"), "", "pseudo pseudonyme identifiant username"),
    ("change_email", _("Change email address"), "", "adresse e-mail email mail courriel"),
    ("change_password", _("Change password"), "", "mot de passe password"),
    (
        "two_factor_settings",
        _("Two-factor authentication"),
        _("Verification and recovery codes"),
        "2fa otp double authentification deux facteurs vérification codes secours "
        "récupération two factor authentication verification recovery codes",
    ),
    (
        "connected_devices",
        _("Connected devices"),
        _("View or disconnect sessions"),
        "appareils connectés sessions déconnexion devices disconnect sessions",
    ),
    (
        "security_settings",
        _("Security settings"),
        _("Account protection and session duration"),
        "sécurité paramètres compte protection durée session security settings timeout",
    ),
    (
        "security_history",
        _("Security history"),
        _("Recent account activity"),
        "sécurité historique journal activité connexions security history activity login",
    ),
    (
        "preferences_reset",
        _("Reset preferences"),
        "",
        "réinitialiser préférences rétablir valeurs défaut reset restore preferences defaults",
    ),
)

_SECTIONS = {"region", "display", "notifications"}


def _fold(value):
    decomposed = normalize("NFKD", value.lower())
    return "".join(char for char in decomposed if not combining(char)).replace("-", " ")


def preference_search_context(query):
    query = query[:80]
    words = _fold(query).split()
    cards = []
    for key, title, description, aliases in _LINKS:
        if key in _SECTIONS:
            url = reverse("accounts:preference_section", kwargs={"section": key})
        else:
            url = reverse("accounts:" + key)
        terms = _fold(f"{title} {description} {aliases}")
        cards.append({
            "title": title,
            "description": description,
            "url": url,
            "terms": terms,
            "visible": all(word in terms for word in words),
        })
    return {
        "search_query": query,
        "settings_cards": cards,
        "match_count": sum(card["visible"] for card in cards),
    }
