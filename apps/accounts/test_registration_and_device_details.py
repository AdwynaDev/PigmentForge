from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from .forms import RegistrationForm
from .registration import register_user
from .security_event_models import SecurityEvent
from .session_models import UserSession
from .two_factor_models import TwoFactorSettings


pytestmark = pytest.mark.django_db
PASSWORD = "the forge awakens beneath distant stars"


@pytest.mark.parametrize("name", ["Root", "Admin-Equipe", "pIgMeNt_FoRgE"])
def test_reserved_name_rejected_in_registration_form(name):
    form = RegistrationForm(data={"username": name})
    assert form.has_error("username", "reserved_username")


def test_regular_username_still_passes_field_validation():
    form = RegistrationForm(data={"username": "Atelier_Cuivre-42"})
    assert not form.has_error("username")
    assert form.cleaned_data["username"] == "Atelier_Cuivre-42"


@pytest.mark.parametrize("name", ["sUpPoRt", "Admin-Equipe", "\uff21dmin"])
def test_registration_service_checks_reserved_name_before_password(name):
    with patch("apps.accounts.registration.validate_password") as check:
        with pytest.raises(ValidationError) as caught:
            register_user(
                username=name,
                email="reserved-name@example.com",
                password=PASSWORD,
                language="en",
                age_confirmed=True,
                terms_accepted=True,
                privacy_acknowledged=True,
                terms_document_id=1,
                privacy_document_id=2,
            )
    assert caught.value.code == "reserved_username"
    check.assert_not_called()
    assert not get_user_model().objects.filter(email="reserved-name@example.com").exists()


def create_user(name):
    return get_user_model().objects.create_user(
        username=name, password=PASSWORD, email=f"{name.lower()}@example.com",
        is_active=True, age_confirmed_at=timezone.now(), email_verified_at=timezone.now(),
    )


def sign_in(client, user, ip):
    return client.post(
        reverse("accounts:login"),
        {"username": user.username, "password": PASSWORD},
        REMOTE_ADDR=ip,
    )


@pytest.mark.parametrize("address,network", [
    ("192.0.2.41", "192.0.2.0/24"),
    ("2001:db8:14:2::7", "2001:db8:14::/48"),
])
def test_device_shows_only_original_masked_network(client, address, network):
    user = create_user("DeviceNetworks")
    assert sign_in(client, user, address).url == reverse("accounts:dashboard")
    session = UserSession.objects.get(user=user)
    assert session.login_event.user_id == user.pk
    assert session.login_event.event_type == SecurityEvent.EventType.LOGIN
    response = client.get(reverse("accounts:connected_devices"), REMOTE_ADDR="198.51.100.55")
    assert response.status_code == 200
    assert response.context["devices"][0]["masked_ip"] == network
    assert network.encode() in response.content
    assert address.encode() not in response.content
    assert session.ip_hash.encode() not in response.content
    assert b"198.51.100.0/24" not in response.content


def test_two_factor_session_uses_final_proof_request(client):
    user = create_user("DeviceVerified")
    TwoFactorSettings.objects.create(user=user, enabled=True, enabled_at=timezone.now())
    with patch("apps.accounts.two_factor_challenges.generate_two_factor_code", return_value="641235"):
        assert sign_in(client, user, "192.0.2.21").url == reverse("accounts:two_factor_login")
    assert not UserSession.objects.filter(user=user).exists()
    response = client.post(
        reverse("accounts:two_factor_login"), {"code": "641235"}, REMOTE_ADDR="198.51.100.24",
    )
    assert response.url == reverse("accounts:dashboard")
    event = UserSession.objects.get(user=user).login_event
    assert event.user_id == user.pk
    assert event.event_type == SecurityEvent.EventType.LOGIN
    assert event.outcome == SecurityEvent.Outcome.SUCCESS
    assert event.masked_ip == "198.51.100.0/24"
    assert b"198.51.100.0/24" in client.get(reverse("accounts:connected_devices")).content


def test_no_guess_for_unlinked_session_and_journal_cleanup(client):
    user = create_user("DeviceLegacy")
    sign_in(client, user, "192.0.2.44")
    session = UserSession.objects.get(user=user)
    session.login_event.delete()
    session.refresh_from_db()
    assert session.login_event_id is None
    response = client.get(reverse("accounts:connected_devices"))
    assert response.status_code == 200
    assert response.context["devices"][0]["masked_ip"] == ""
    assert b"192.0.2.0/24" not in response.content


def test_foreign_login_is_never_displayed_even_if_mislinked(client):
    user = create_user("DeviceOwner")
    other = create_user("DeviceOther")
    sign_in(client, user, "192.0.2.44")
    foreign = SecurityEvent.objects.create(
        user=other,
        event_type=SecurityEvent.EventType.LOGIN,
        outcome=SecurityEvent.Outcome.SUCCESS,
        masked_ip="203.0.113.0/24",
    )
    UserSession.objects.filter(user=user).update(login_event=foreign)
    response = client.get(reverse("accounts:connected_devices"))
    assert response.status_code == 200
    assert response.context["devices"][0]["masked_ip"] == ""
    assert b"203.0.113.0/24" not in response.content
