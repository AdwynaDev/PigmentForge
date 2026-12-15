import re

import pytest
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.translation import override

from .preference_search import preference_search_context


@pytest.mark.parametrize(("language", "query", "route", "kwargs"), [
    ("en", "  HoRaIrE  FUSEAU ", "preference_section", {"section": "region"}),
    ("fr", "reduced motion", "preference_section", {"section": "display"}),
    ("en", "non lus", "preference_section", {"section": "notifications"}),
    ("en", "SECURITE historique", "security_history", {}),
    ("fr", "two-factor", "two_factor_settings", {}),
    ("en", "RÉINITIALISER", "preferences_reset", {}),
])
def test_search_supports_both_languages_regardless_of_locale(language, query, route, kwargs):
    with override(language):
        context = preference_search_context(query)
    matches = [card["url"] for card in context["settings_cards"] if card["visible"]]
    assert matches == [reverse("accounts:" + route, kwargs=kwargs)]
    assert context["match_count"] == 1


def test_empty_search_restores_every_setting_without_duplicates():
    context = preference_search_context("  ")
    cards = context["settings_cards"]
    assert context["match_count"] == len(cards) > 0
    assert len({card["url"] for card in cards}) == len(cards)


def test_no_results_keeps_cards_hidden_for_local_refiltering_and_escapes_input():
    context = preference_search_context('<script>alert("forge")</script>')
    assert context["match_count"] == 0
    html = render_to_string("accounts/preferences.html", context)
    assert "<script>alert" not in html
    assert "&lt;script&gt;" in html
    assert reverse("accounts:avatar_settings") in html
    hidden_cards = re.findall(r'<div data-search-terms="[^"]*" hidden>', html)
    assert len(hidden_cards) == len(context["settings_cards"])
