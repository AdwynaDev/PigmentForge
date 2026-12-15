from html.parser import HTMLParser

import pytest
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.translation import gettext, override

from .forms import RegistrationForm
from .lifecycle_forms import RestoreConfirmForm
from .login_forms import LoginForm


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.elements = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))

    def by_id(self, identifier):
        [element] = [attrs for _, attrs in self.elements if attrs.get("id") == identifier]
        return element

    def assert_labelled(self, identifier):
        assert any(
            tag == "label" and attrs.get("for") == identifier
            for tag, attrs in self.elements
        )


@pytest.mark.django_db
def test_login_skip_link_precedes_navigation_and_targets_focusable_main(client):
    response = client.get(reverse("accounts:login"))
    assert response.status_code == 200
    page = Page(response.content.decode())
    first_link = next(attrs for tag, attrs in page.elements if tag == "a")
    assert first_link["href"] == "#main-content"
    assert page.by_id("main-content")["tabindex"] == "-1"
    assert not any("autofocus" in attrs for _, attrs in page.elements)


@pytest.mark.parametrize("language", ["en", "fr"])
def test_password_enhancement_has_localized_labels_and_native_fallback(language):
    with override(language):
        html = render_to_string("accounts/login.html", {"form": LoginForm()})
        page = Page(html)
        script = next(attrs for tag, attrs in page.elements if tag == "script"
                      and "account_accessibility.js" in attrs.get("src", ""))
        assert "defer" in script
        assert script["data-show-password"] == gettext("Show password")
        assert script["data-hide-password"] == gettext("Hide password")
    page.assert_labelled("id_password")
    assert page.by_id("id_password")["type"] == "password"
    assert page.by_id("id_password")["autocomplete"] == "current-password"


def test_registration_error_and_hint_are_associated_without_echoing_passwords():
    form = RegistrationForm({"username": "!", "password": "short-test", "password_confirmation": "no-echo"})
    html = render_to_string("accounts/register.html", {"form": form})
    page = Page(html)
    page.assert_labelled("id_username")
    field = page.by_id("id_username")
    assert field["value"] == "!"
    assert field["aria-invalid"] == "true"
    references = field["aria-describedby"].split()
    assert set(references) == {"id_username_error", "id_username_helptext"}
    for reference in references:
        page.by_id(reference)
    assert "short-test" not in html and "no-echo" not in html
    for name in ("id_password", "id_password_confirmation"):
        page.assert_labelled(name)
        assert page.by_id(name)["type"] == "password"
        assert page.by_id(name)["autocomplete"] == "new-password"


def test_non_field_login_error_is_announced_without_repopulating_password():
    form = LoginForm(data={"username": "", "password": "test-not-for-display"})
    form.add_error(None, "Check the account details.")
    html = render_to_string("accounts/login.html", {"form": form})
    assert 'role="alert"' in html
    assert "Check the account details." in html
    assert "test-not-for-display" not in html


def test_reactivation_code_is_distinct_from_password_and_remains_masked():
    form = RestoreConfirmForm({"code": "65432187", "password": "never-echo"})
    html = render_to_string("accounts/restore_confirm.html", {"form": form})
    page = Page(html)
    assert "65432187" not in html and "never-echo" not in html
    assert page.by_id("id_code")["type"] == "password"
    assert page.by_id("id_code")["autocomplete"] == "one-time-code"
    assert page.by_id("id_password")["autocomplete"] == "current-password"
