from datetime import timedelta
from uuid import uuid4

import pytest

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone

from .two_factor_challenges import (
    issue_two_factor_challenge,
    consume_two_factor_challenge,
    get_session_binding,
    get_credential_binding,
)
from .two_factor_models import TwoFactorChallenge
from .two_factor_tokens import hash_two_factor_code


pytestmark = pytest.mark.django_db

User = get_user_model()
Purpose = TwoFactorChallenge.Purpose

SESSION_KEY = "shield-test-session"
PASSWORD = "the forge awakens beneath distant stars"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="ShieldCustodes",
        email="shield@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def other_user():
    return User.objects.create_user(
        username="ShieldOther",
        email="shield-other@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


def issue(user, purpose=Purpose.LOGIN):
    return issue_two_factor_challenge(
        user=user,
        purpose=purpose,
        session_key=SESSION_KEY,
    )


def consume(user, challenge, code, **overrides):
    arguments = {
        "user": user,
        "challenge_id": challenge.pk,
        "purpose": challenge.purpose,
        "session_key": SESSION_KEY,
        "code": code,
    }

    arguments.update(overrides)

    return consume_two_factor_challenge(**arguments)


def age_challenge(challenge, minutes):
    created_at = timezone.now() - timedelta(
        minutes=minutes
    )

    TwoFactorChallenge.objects.filter(
        pk=challenge.pk
    ).update(
        created_at=created_at,
        expires_at=created_at + timedelta(minutes=5),
    )

    challenge.refresh_from_db()


# TEST-675
@pytest.mark.parametrize("purpose", Purpose.values)
def test_challenge_creation(user, purpose):
    challenge, code = issue(user, purpose)

    assert challenge.user_id == user.pk
    assert challenge.purpose == purpose
    assert challenge.failed_attempts == 0
    assert challenge.used_at is None
    assert challenge.revoked_at is None
    assert len(code) == 6


# TEST-676
def test_challenge_expiration_duration(user):
    challenge, _ = issue(user)

    assert (
        challenge.expires_at - challenge.created_at
        == timedelta(minutes=5)
    )


# TEST-677
def test_challenge_stores_hashed_code(user):
    challenge, code = issue(user)

    assert challenge.code_hash != code

    assert challenge.code_hash == hash_two_factor_code(
        user_id=user.pk,
        challenge_id=challenge.pk,
        code=code,
    )


# TEST-678
def test_challenge_session_binding(user):
    challenge, _ = issue(user)

    assert challenge.session_binding_hash == (
        get_session_binding(SESSION_KEY)
    )


# TEST-679
def test_challenge_credential_binding(user):
    challenge, _ = issue(user)

    assert challenge.credential_binding_hash == (
        get_credential_binding(user)
    )


# TEST-680
@pytest.mark.parametrize(
    "purpose",
    ["", "invalid", "LOGIN", None, 123],
)
def test_invalid_challenge_purpose(user, purpose):
    with pytest.raises(ValueError):
        issue(user, purpose)

    assert TwoFactorChallenge.objects.count() == 0


# TEST-681
@pytest.mark.parametrize(
    "session_key",
    [None, "", 123, True, b"session"],
)
def test_invalid_session_cannot_issue_challenge(
    user,
    session_key,
):
    with pytest.raises(ValueError):
        issue_two_factor_challenge(
            user=user,
            purpose=Purpose.LOGIN,
            session_key=session_key,
        )


# TEST-682
def test_inactive_account_cannot_issue_challenge(user):
    user.is_active = False
    user.save(update_fields=["is_active"])

    with pytest.raises(ValidationError) as error:
        issue(user)

    assert error.value.code == "invalid_account"


# TEST-683
def test_unverified_account_cannot_issue_challenge(user):
    user.email_verified_at = None
    user.save(update_fields=["email_verified_at"])

    with pytest.raises(ValidationError) as error:
        issue(user)

    assert error.value.code == "invalid_account"


# TEST-684
@pytest.mark.parametrize("purpose", Purpose.values)
def test_valid_challenge_consumption(user, purpose):
    challenge, code = issue(user, purpose)

    assert consume(user, challenge, code) is True

    challenge.refresh_from_db()

    assert challenge.used_at is not None
    assert challenge.revoked_at is None


# TEST-685
def test_challenge_cannot_be_reused(user):
    challenge, code = issue(user)

    assert consume(user, challenge, code) is True
    assert consume(user, challenge, code) is False


# TEST-686
def test_expired_challenge_is_rejected(user):
    challenge, code = issue(user)

    age_challenge(challenge, 6)

    assert consume(user, challenge, code) is False

    challenge.refresh_from_db()

    assert challenge.used_at is None


# TEST-687
def test_revoked_challenge_is_rejected(user):
    challenge, code = issue(user)

    challenge.revoked_at = timezone.now()
    challenge.save(update_fields=["revoked_at"])

    assert consume(user, challenge, code) is False


# TEST-688
def test_other_account_cannot_consume_challenge(
    user,
    other_user,
):
    challenge, code = issue(user)

    assert consume(
        other_user,
        challenge,
        code,
    ) is False

    challenge.refresh_from_db()

    assert challenge.used_at is None
    assert challenge.failed_attempts == 0


# TEST-689
def test_other_session_cannot_consume_challenge(user):
    challenge, code = issue(user)

    assert consume(
        user,
        challenge,
        code,
        session_key="different-session",
    ) is False

    challenge.refresh_from_db()

    assert challenge.failed_attempts == 0
    assert challenge.used_at is None


# TEST-690
@pytest.mark.parametrize(
    "purpose",
    [Purpose.ENABLE, Purpose.DISABLE, Purpose.REAUTH],
)
def test_challenge_cannot_change_purpose(user, purpose):
    challenge, code = issue(user)

    assert consume(
        user,
        challenge,
        code,
        purpose=purpose,
    ) is False


# TEST-691
@pytest.mark.parametrize(
    "challenge_id",
    [None, "", "invalid-uuid", uuid4()],
)
def test_unknown_challenge_is_rejected(
    user,
    challenge_id,
):
    challenge, code = issue(user)

    assert consume(
        user,
        challenge,
        code,
        challenge_id=challenge_id,
    ) is False


# TEST-692
def test_wrong_code_increments_attempts(user):
    challenge, code = issue(user)

    wrong_code = "000000" if code != "000000" else "111111"

    assert consume(
        user,
        challenge,
        wrong_code,
    ) is False

    challenge.refresh_from_db()

    assert challenge.failed_attempts == 1
    assert challenge.revoked_at is None


# TEST-693
def test_fifth_failure_revokes_challenge(user):
    challenge, code = issue(user)

    wrong_code = "000000" if code != "000000" else "111111"

    for attempt in range(1, 6):
        assert consume(
            user,
            challenge,
            wrong_code,
        ) is False

        challenge.refresh_from_db()

        assert challenge.failed_attempts == attempt

        if attempt < 5:
            assert challenge.revoked_at is None

    assert challenge.revoked_at is not None
    assert consume(user, challenge, code) is False


# TEST-694
def test_correct_code_after_four_failures(user):
    challenge, code = issue(user)

    wrong_code = "000000" if code != "000000" else "111111"

    for _ in range(4):
        assert consume(
            user,
            challenge,
            wrong_code,
        ) is False

    assert consume(user, challenge, code) is True

    challenge.refresh_from_db()

    assert challenge.failed_attempts == 4
    assert challenge.used_at is not None


# TEST-695
@pytest.mark.parametrize(
    "code",
    [None, "", "abcdef", "12345", 123456],
)
def test_invalid_code_counts_as_failed_attempt(
    user,
    code,
):
    challenge, _ = issue(user)

    assert consume(user, challenge, code) is False

    challenge.refresh_from_db()

    assert challenge.failed_attempts == 1


# TEST-696
def test_password_change_invalidates_challenge(user):
    challenge, code = issue(user)

    user.set_password(
        "another password beneath distant stars"
    )
    user.save(update_fields=["password"])

    assert consume(user, challenge, code) is False


# TEST-697
def test_email_change_invalidates_challenge(user):
    challenge, code = issue(user)

    user.email = "changed@example.com"
    user.save(update_fields=["email"])

    assert consume(user, challenge, code) is False


# TEST-698
def test_verification_date_change_invalidates_challenge(
    user,
):
    challenge, code = issue(user)

    user.email_verified_at += timedelta(seconds=1)
    user.save(update_fields=["email_verified_at"])

    assert consume(user, challenge, code) is False


# TEST-699
def test_account_deactivation_invalidates_challenge(user):
    challenge, code = issue(user)

    user.is_active = False
    user.save(update_fields=["is_active"])

    assert consume(user, challenge, code) is False


# TEST-700
@pytest.mark.parametrize("purpose", Purpose.values)
def test_cooldown_applies_across_purposes(user, purpose):
    issue(user)

    with pytest.raises(ValidationError) as error:
        issue(user, purpose)

    assert error.value.code == "challenge_cooldown"

    assert TwoFactorChallenge.objects.filter(
        user=user
    ).count() == 1


# TEST-701
def test_cooldown_expires(user):
    challenge, _ = issue(user)

    age_challenge(challenge, 2)

    replacement, _ = issue(user)

    assert replacement.pk != challenge.pk


# TEST-702
def test_new_challenge_revokes_previous_challenge(user):
    original, old_code = issue(user)

    age_challenge(original, 2)

    replacement, new_code = issue(user)

    original.refresh_from_db()

    assert original.revoked_at is not None

    assert consume(user, original, old_code) is False

    assert consume(
        user,
        replacement,
        new_code,
    ) is True


# TEST-703
def test_other_purpose_is_not_revoked(user):
    original, _ = issue(user, Purpose.LOGIN)

    age_challenge(original, 2)

    issue(user, Purpose.REAUTH)

    original.refresh_from_db()

    assert original.revoked_at is None


# TEST-704
def test_hourly_challenge_limit(user):
    for index in range(5):
        challenge, _ = issue(user)

        age_challenge(
            challenge,
            20 - index * 2,
        )

    with pytest.raises(ValidationError) as error:
        issue(user)

    assert error.value.code == "challenge_limit"

    assert TwoFactorChallenge.objects.filter(
        user=user
    ).count() == 5


# TEST-705
def test_old_challenges_do_not_count_toward_limit(user):
    for index in range(5):
        challenge, _ = issue(user)

        age_challenge(
            challenge,
            70 + index,
        )

    challenge, _ = issue(user)

    assert challenge.pk is not None


# TEST-706
def test_challenge_limits_are_account_specific(
    user,
    other_user,
):
    issue(user)

    challenge, _ = issue(other_user)

    assert challenge.user_id == other_user.pk
