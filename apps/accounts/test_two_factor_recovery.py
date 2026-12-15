import pytest

from django.contrib.auth import get_user_model
from django.utils import timezone

from .two_factor_models import (
    TwoFactorRecoveryCode,
    TwoFactorSettings,
)
from .two_factor_recovery import (
    generate_recovery_codes,
    consume_recovery_code,
    revoke_recovery_codes,
    hash_recovery_code,
)


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"


def create_account(username):
    user = User.objects.create_user(
        username=username,
        email=f"{username.lower()}@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )

    TwoFactorSettings.objects.create(
        user=user,
        enabled=True,
        enabled_at=timezone.now(),
    )

    return user


@pytest.fixture
def user():
    return create_account("RecoveryCustodes")


@pytest.fixture
def other_user():
    return create_account("RecoveryOther")


def active_codes(user):
    return TwoFactorRecoveryCode.objects.filter(
        user=user,
        used_at__isnull=True,
        revoked_at__isnull=True,
    )


# TEST-707
def test_generates_ten_recovery_codes(user):
    codes = generate_recovery_codes(user=user)

    assert len(codes) == 10


# TEST-708
def test_generated_codes_are_unique(user):
    codes = generate_recovery_codes(user=user)

    assert len(set(codes)) == 10


# TEST-709
def test_ten_codes_are_stored_in_database(user):
    generate_recovery_codes(user=user)

    assert active_codes(user).count() == 10


# TEST-710
def test_recovery_codes_are_stored_as_hashes(user):
    codes = generate_recovery_codes(user=user)

    stored = set(
        active_codes(user).values_list(
            "code_hash",
            flat=True,
        )
    )

    expected = {
        hash_recovery_code(
            user_id=user.pk,
            code=code,
        )
        for code in codes
    }

    assert stored == expected
    assert stored.isdisjoint(codes)


# TEST-711
def test_recovery_code_consumption(user):
    codes = generate_recovery_codes(user=user)

    assert consume_recovery_code(
        user=user,
        code=codes[0],
    ) is True


# TEST-712
def test_consumption_records_timestamp(user):
    codes = generate_recovery_codes(user=user)

    consume_recovery_code(
        user=user,
        code=codes[0],
    )

    record = TwoFactorRecoveryCode.objects.get(
        user=user,
        code_hash=hash_recovery_code(
            user_id=user.pk,
            code=codes[0],
        ),
    )

    assert record.used_at is not None
    assert record.revoked_at is None


# TEST-713
def test_recovery_code_cannot_be_reused(user):
    codes = generate_recovery_codes(user=user)

    assert consume_recovery_code(
        user=user,
        code=codes[0],
    ) is True

    assert consume_recovery_code(
        user=user,
        code=codes[0],
    ) is False


# TEST-714
def test_consumption_preserves_other_codes(user):
    codes = generate_recovery_codes(user=user)

    consume_recovery_code(
        user=user,
        code=codes[0],
    )

    assert active_codes(user).count() == 9


# TEST-715
@pytest.mark.parametrize(
    "formatting",
    [
        "lowercase",
        "spaces",
        "tabs",
        "mixed",
    ],
)
def test_normalized_recovery_code_is_accepted(
    user,
    formatting,
):
    codes = generate_recovery_codes(user=user)

    code = codes[0]

    variants = {
        "lowercase": code.lower(),
        "spaces": " " + code + " ",
        "tabs": "\t" + code + "\n",
        "mixed": " " + code.lower() + " ",
    }

    assert consume_recovery_code(
        user=user,
        code=variants[formatting],
    ) is True


# TEST-716
@pytest.mark.parametrize(
    "code",
    [
        None,
        "",
        123456,
        True,
        "123456",
        "invalid",
        "ABCD1234EF567890",
        "ABCG-1234-EF56-7890",
        "A" * 65,
    ],
)
def test_invalid_recovery_code_is_rejected(
    user,
    code,
):
    generate_recovery_codes(user=user)

    assert consume_recovery_code(
        user=user,
        code=code,
    ) is False

    assert active_codes(user).count() == 10


# TEST-717
def test_unknown_recovery_code_is_rejected(user):
    codes = generate_recovery_codes(user=user)

    unknown = next(
        f"0000-0000-0000-{number:04X}"
        for number in range(11)
        if f"0000-0000-0000-{number:04X}" not in codes
    )

    assert consume_recovery_code(
        user=user,
        code=unknown,
    ) is False

    assert active_codes(user).count() == 10


# TEST-718
def test_other_account_cannot_use_recovery_code(
    user,
    other_user,
):
    codes = generate_recovery_codes(user=user)

    assert consume_recovery_code(
        user=other_user,
        code=codes[0],
    ) is False

    assert active_codes(user).count() == 10


# TEST-719
def test_revocation_removes_all_available_codes(user):
    generate_recovery_codes(user=user)

    assert revoke_recovery_codes(user=user) == 10
    assert active_codes(user).count() == 0


# TEST-720
def test_revoked_codes_cannot_be_consumed(user):
    codes = generate_recovery_codes(user=user)

    revoke_recovery_codes(user=user)

    for code in codes:
        assert consume_recovery_code(
            user=user,
            code=code,
        ) is False


# TEST-721
def test_revocation_is_idempotent(user):
    generate_recovery_codes(user=user)

    assert revoke_recovery_codes(user=user) == 10
    assert revoke_recovery_codes(user=user) == 0


# TEST-722
def test_revocation_preserves_consumed_records(user):
    codes = generate_recovery_codes(user=user)

    consume_recovery_code(
        user=user,
        code=codes[0],
    )

    assert revoke_recovery_codes(user=user) == 9

    consumed = TwoFactorRecoveryCode.objects.get(
        user=user,
        used_at__isnull=False,
    )

    assert consumed.revoked_at is None


# TEST-723
def test_revocation_is_account_specific(
    user,
    other_user,
):
    generate_recovery_codes(user=user)
    generate_recovery_codes(user=other_user)

    revoke_recovery_codes(user=user)

    assert active_codes(user).count() == 0
    assert active_codes(other_user).count() == 10


# TEST-724
def test_regeneration_revokes_previous_codes(user):
    previous = generate_recovery_codes(user=user)
    replacement = generate_recovery_codes(user=user)

    assert len(replacement) == 10
    assert active_codes(user).count() == 10

    assert TwoFactorRecoveryCode.objects.filter(
        user=user,
        revoked_at__isnull=False,
    ).count() == 10

    for code in previous:
        assert consume_recovery_code(
            user=user,
            code=code,
        ) is False


# TEST-725
def test_inactive_account_cannot_generate_codes(user):
    user.is_active = False
    user.save(update_fields=["is_active"])

    with pytest.raises(ValueError):
        generate_recovery_codes(user=user)

    assert active_codes(user).count() == 0


# TEST-726
def test_inactive_account_cannot_consume_codes(user):
    codes = generate_recovery_codes(user=user)

    user.is_active = False
    user.save(update_fields=["is_active"])

    assert consume_recovery_code(
        user=user,
        code=codes[0],
    ) is False

    assert active_codes(user).count() == 10


# TEST-727
def test_disabled_two_factor_prevents_generation(user):
    TwoFactorSettings.objects.filter(
        user=user
    ).update(
        enabled=False,
        enabled_at=None,
    )

    with pytest.raises(ValueError):
        generate_recovery_codes(user=user)


# TEST-728
def test_disabled_two_factor_prevents_consumption(user):
    codes = generate_recovery_codes(user=user)

    TwoFactorSettings.objects.filter(
        user=user
    ).update(
        enabled=False,
        enabled_at=None,
    )

    assert consume_recovery_code(
        user=user,
        code=codes[0],
    ) is False

    assert active_codes(user).count() == 10
