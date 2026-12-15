from datetime import timedelta
from unittest.mock import patch

import pytest
from django.urls import reverse
from django.utils import timezone

from .lifecycle_models import AccountHold
from .test_account_lifecycle import ACTIONS, CONFIRMED, PASSWORD, make_painter, recovery_code, restore
from .two_factor_challenges import CHALLENGE_COOLDOWN
from .two_factor_models import TwoFactorSettings
from .two_factor_proof_models import TwoFactorActionProof


pytestmark = pytest.mark.django_db

GENERATE_CODE = "apps.accounts.two_factor_challenges.generate_two_factor_code"


def start_sign_in(browser, owner, code):
    with patch(GENERATE_CODE, return_value=code):
        response = browser.post(
            reverse("accounts:login"), {"username": owner.username, "password": PASSWORD},
        )
    assert response.status_code == 302
    assert response.url == reverse("accounts:two_factor_login")
    assert "_auth_user_id" not in browser.session


def after_cooldown():
    return patch(
        "django.utils.timezone.now",
        return_value=timezone.now() + CHALLENGE_COOLDOWN + timedelta(seconds=1),
    )


@pytest.fixture
def verified_owner(client):
    owner = make_painter("VerifiedPainter")
    TwoFactorSettings.objects.create(user=owner, enabled=True, enabled_at=timezone.now())
    start_sign_in(client, owner, "641235")
    response = client.post(reverse("accounts:two_factor_login"), {"code": "641235"})
    assert response.url == reverse("accounts:dashboard")
    with after_cooldown():
        yield owner


def prompt(action):
    return reverse("accounts:step_up_request", kwargs={"action": action})


def authorize(browser, action):
    with patch(GENERATE_CODE, return_value="782164"):
        response = browser.post(prompt(action))
    assert response.url == reverse("accounts:step_up_verify")
    verified = browser.post(response.url, {"code": "782164"})
    assert verified.url == reverse("accounts:" + action)
    assert browser.get(verified.url).status_code == 200


@pytest.mark.parametrize("action", ACTIONS)
def test_verified_login_alone_cannot_authorize_account_hold(client, verified_owner, action):
    url = reverse("accounts:" + action)
    assert client.get(url).url == prompt(action)
    assert client.post(url, CONFIRMED).url == prompt(action)
    verified_owner.refresh_from_db()
    assert verified_owner.is_active
    assert not AccountHold.objects.exists()


@pytest.mark.parametrize(("authorized", "attempted"), [ACTIONS, ACTIONS[::-1]])
def test_proof_cannot_authorize_a_different_hold(client, verified_owner, authorized, attempted):
    authorize(client, authorized)
    url = reverse("accounts:" + attempted)
    assert client.get(url).url == prompt(attempted)
    assert client.post(url, CONFIRMED).url == prompt(attempted)
    verified_owner.refresh_from_db()
    assert verified_owner.is_active
    assert not AccountHold.objects.exists()


@pytest.mark.parametrize("action", ACTIONS)
def test_hold_consumes_proof_and_recovery_preserves_two_factor_login(
    client, verified_owner, action, django_capture_on_commit_callbacks, mailoutbox,
):
    authorize(client, action)
    proof = TwoFactorActionProof.objects.get(challenge__user=verified_owner, action=action)
    assert proof.consumed_at is None
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(reverse("accounts:" + action), CONFIRMED)
    assert response.status_code == 302
    assert "_auth_user_id" not in client.session
    proof.refresh_from_db()
    assert proof.consumed_at is not None
    verified_owner.refresh_from_db()
    assert not verified_owner.is_active
    code = recovery_code(mailoutbox, verified_owner)
    assert restore(client, verified_owner, code).url == reverse("accounts:login")
    assert "_auth_user_id" not in client.session
    assert TwoFactorSettings.objects.filter(user=verified_owner, enabled=True).exists()
    with after_cooldown():
        start_sign_in(client, verified_owner, "436197")
        verified = client.post(reverse("accounts:two_factor_login"), {"code": "436197"})
        assert verified.url == reverse("accounts:dashboard")
        assert client.get(reverse("accounts:dashboard")).status_code == 200
