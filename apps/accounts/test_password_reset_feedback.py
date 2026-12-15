from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from .password_reset import request_password_reset
from .password_reset_tokens import password_reset_token_generator
from .password_reset_views import RESET_SESSION_KEY
from .password_security import PasswordSecurityUnavailable


pytestmark = pytest.mark.django_db
PASSWORD = "the forge awakens beneath distant stars"
NEW_PASSWORD = "Another bright star over the forge 7!"
CHECK_PASSWORD = "apps.accounts.validators.is_password_compromised"


@pytest.fixture
def reset_form(client, rf):
    user = get_user_model().objects.create_user(
        username="ResetPainter",
        email="reset-painter@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )
    link = request_password_reset(
        request=rf.post("/", REMOTE_ADDR="192.0.2.18"),
        email=user.email,
    )
    response = client.get(reverse(
        "accounts:password_reset_confirm",
        kwargs={"uidb64": link["uid"], "token": link["token"]},
    ))
    assert response.status_code == 302
    assert link["token"] not in response.url
    assert client.get(response.url).status_code == 200
    user.refresh_from_db()
    return user, response.url


def password_data(password):
    return {"new_password": password, "new_password_confirmation": password}


@pytest.mark.parametrize(("result", "code"), [
    (True, "password_compromised"),
    (PasswordSecurityUnavailable(), "password_security_unavailable"),
])
def test_reset_validation_feedback_allows_retry(client, reset_form, result, code):
    user, url = reset_form
    version = user.password_reset_version
    with patch(CHECK_PASSWORD, side_effect=[result, False]):
        response = client.post(url, password_data("First choice for the forge!"))
        assert response.status_code == 200
        errors = response.context["form"].non_field_errors()
        assert code in [error.code for error in errors.as_data()]
        assert str(errors) in response.content.decode()
        assert RESET_SESSION_KEY in client.session
        user.refresh_from_db()
        assert user.check_password(PASSWORD)
        assert user.password_reset_version == version

        retry = client.post(url, password_data(NEW_PASSWORD))

    assert retry.status_code == 302
    assert retry.url == reverse("accounts:password_reset_complete")
    assert RESET_SESSION_KEY not in client.session
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)
    assert user.password_reset_version == version + 1


def test_reset_link_expires_during_password_validation(client, reset_form, settings):
    user, url = reset_form
    generator = password_reset_token_generator
    now = generator._now()

    # The form is valid on arrival. The link expires before the final check.
    with patch.object(generator, "_now", return_value=now) as clock:
        def finish_check(password):
            clock.return_value = now + timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT + 1)
            return False

        with patch(CHECK_PASSWORD, side_effect=finish_check) as check:
            response = client.post(url, password_data(NEW_PASSWORD))
        check.assert_called_once_with(NEW_PASSWORD)

    assert response.status_code == 400
    assert "accounts/password_reset_invalid.html" in [t.name for t in response.templates]
    assert RESET_SESSION_KEY not in client.session
    user.refresh_from_db()
    assert user.check_password(PASSWORD)
