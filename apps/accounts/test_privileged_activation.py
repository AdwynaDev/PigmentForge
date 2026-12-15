from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from . import activation_resend
from .account_roles import PRIVILEGED_GROUPS
from .activation import activate_user, issue_verification_token
from .activation_models import EmailVerificationToken


pytestmark = pytest.mark.django_db


@pytest.fixture
def pending():
    return get_user_model().objects.create_user(
        username="PendingPainter",
        email="pendingpainter@example.com",
        is_active=False,
        age_confirmed_at=timezone.now(),
    )


def add_group(user, name):
    user.groups.add(Group.objects.get_or_create(name=name)[0])


@pytest.mark.parametrize("role", PRIVILEGED_GROUPS)
def test_privileged_group_blocks_new_activation_token(pending, role):
    add_group(pending, role)
    with pytest.raises(ValidationError) as error:
        issue_verification_token(user=pending)
    assert error.value.code == "activation_not_allowed"
    assert not EmailVerificationToken.objects.filter(user=pending).exists()


def test_resend_to_privileged_member_is_neutral(client, pending, django_capture_on_commit_callbacks):
    add_group(pending, "Moderators")
    url = reverse("accounts:resend_activation")
    with patch.object(activation_resend, "deliver_activation_email") as deliver:
        with django_capture_on_commit_callbacks(execute=True):
            blocked = client.post(url, {"email": pending.email})
            unknown = client.post(url, {"email": "missing@example.com"})
        deliver.assert_not_called()
    assert blocked.status_code == unknown.status_code == 302
    assert blocked.url == unknown.url == reverse("accounts:resend_activation_complete")
    assert not EmailVerificationToken.objects.filter(user=pending).exists()


@pytest.mark.parametrize("role", PRIVILEGED_GROUPS)
def test_activation_rechecks_roles_after_issuance(client, pending, role):
    token = issue_verification_token(user=pending)
    url = reverse("accounts:activate", kwargs={"token": token})
    assert client.get(url).context["activation_pending"]
    add_group(pending, role)

    with pytest.raises(ValidationError) as error:
        activate_user(raw_token=token)
    assert error.value.code == "invalid_activation_token"
    for response in (client.get(url), client.post(url)):
        assert response.status_code == 400
        assert response.context["activation_invalid"]
        assert role.encode() not in response.content
    pending.refresh_from_db()
    assert not pending.is_active
    assert pending.email_verified_at is None
    assert EmailVerificationToken.objects.get(user=pending).used_at is None


def test_unrelated_group_permits_email_activation(client, pending):
    add_group(pending, "Painting club")
    token = issue_verification_token(user=pending)
    url = reverse("accounts:activate", kwargs={"token": token})
    assert client.get(url).context["activation_pending"]
    response = client.post(url)
    assert response.status_code == 200
    assert response.context["activation_success"]
    pending.refresh_from_db()
    assert pending.is_active
    assert pending.email_verified_at is not None
