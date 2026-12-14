import re
from unittest.mock import patch

import pytest

from .two_factor_tokens import (
    generate_two_factor_code,
    hash_two_factor_code,
    is_valid_two_factor_code,
    verify_two_factor_code,
)
from .two_factor_challenges import (
    hash_binding,
    get_session_binding,
)
from .two_factor_recovery import (
    generate_recovery_code,
    normalize_recovery_code,
    hash_recovery_code,
)


USER_ID = 42
CHALLENGE_ID = "test-challenge"
CODE = "123456"
RECOVERY_CODE = "ABCD-1234-EF56-7890"


# TEST-649
@pytest.mark.parametrize(
    "number,expected",
    [
        (0, "000000"),
        (1, "000001"),
        (9, "000009"),
        (42, "000042"),
        (999, "000999"),
        (123456, "123456"),
        (999999, "999999"),
    ],
)
def test_otp_generation_boundaries(number, expected):
    with patch(
        "apps.accounts.two_factor_tokens.secrets.randbelow",
        return_value=number,
    ) as generator:
        assert generate_two_factor_code() == expected
        generator.assert_called_once_with(1_000_000)


# TEST-650
@pytest.mark.parametrize(
    "code",
    [
        "000000",
        "000001",
        "123456",
        "999999",
    ],
)
def test_valid_otp_formats(code):
    assert is_valid_two_factor_code(code) is True


# TEST-651
@pytest.mark.parametrize(
    "code",
    [
        None,
        True,
        False,
        123456,
        123456.0,
        b"123456",
        [],
        {},
        "",
        "12345",
        "1234567",
        "abcdef",
        "12345a",
        " 123456",
        "123456 ",
        "123456\n",
        "123456\r",
        "123456\x00",
        "１２３４５６",
        "١٢٣٤٥٦",
        "+12345",
        "-12345",
        "12 345",
    ],
)
def test_invalid_otp_formats(code):
    assert is_valid_two_factor_code(code) is False


# TEST-652
def test_generated_otp_has_six_ascii_digits():
    code = generate_two_factor_code()

    assert re.fullmatch(r"[0-9]{6}", code)


# TEST-653
def test_otp_hash_format():
    result = hash_two_factor_code(
        user_id=USER_ID,
        challenge_id=CHALLENGE_ID,
        code=CODE,
    )

    assert re.fullmatch(r"[a-f0-9]{64}", result)
    assert result != CODE


# TEST-654
def test_otp_hash_is_deterministic():
    arguments = {
        "user_id": USER_ID,
        "challenge_id": CHALLENGE_ID,
        "code": CODE,
    }

    assert (
        hash_two_factor_code(**arguments)
        == hash_two_factor_code(**arguments)
    )


# TEST-655
@pytest.mark.parametrize(
    "field,value",
    [
        ("user_id", 43),
        ("challenge_id", "another-challenge"),
        ("code", "654321"),
    ],
)
def test_otp_hash_is_context_bound(field, value):
    arguments = {
        "user_id": USER_ID,
        "challenge_id": CHALLENGE_ID,
        "code": CODE,
    }

    original = hash_two_factor_code(**arguments)

    arguments[field] = value

    assert hash_two_factor_code(**arguments) != original


# TEST-656
def test_otp_hash_depends_on_secret_key(settings):
    settings.SECRET_KEY = "first-test-secret"

    arguments = {
        "user_id": USER_ID,
        "challenge_id": CHALLENGE_ID,
        "code": CODE,
    }

    original = hash_two_factor_code(**arguments)

    settings.SECRET_KEY = "second-test-secret"

    assert hash_two_factor_code(**arguments) != original


# TEST-657
@pytest.mark.parametrize(
    "code",
    [
        None,
        "",
        "12345",
        "1234567",
        "abcdef",
        123456,
    ],
)
def test_hash_rejects_invalid_otp(code):
    with pytest.raises(ValueError):
        hash_two_factor_code(
            user_id=USER_ID,
            challenge_id=CHALLENGE_ID,
            code=code,
        )


# TEST-658
def test_correct_otp_is_verified():
    expected = hash_two_factor_code(
        user_id=USER_ID,
        challenge_id=CHALLENGE_ID,
        code=CODE,
    )

    assert verify_two_factor_code(
        user_id=USER_ID,
        challenge_id=CHALLENGE_ID,
        code=CODE,
        expected_hash=expected,
    ) is True


# TEST-659
@pytest.mark.parametrize(
    "field,value",
    [
        ("user_id", 43),
        ("challenge_id", "wrong-challenge"),
        ("code", "654321"),
        ("code", "000000"),
        ("code", None),
        ("code", ""),
        ("code", 123456),
        ("code", "１２３４５６"),
        ("expected_hash", "0" * 64),
        ("expected_hash", ""),
    ],
)
def test_otp_verification_rejects_invalid_context(
    field,
    value,
):
    expected = hash_two_factor_code(
        user_id=USER_ID,
        challenge_id=CHALLENGE_ID,
        code=CODE,
    )

    arguments = {
        "user_id": USER_ID,
        "challenge_id": CHALLENGE_ID,
        "code": CODE,
        "expected_hash": expected,
    }

    arguments[field] = value

    assert verify_two_factor_code(**arguments) is False


# TEST-660
def test_binding_hash_format():
    result = hash_binding("session", "test-session")

    assert re.fullmatch(r"[a-f0-9]{64}", result)


# TEST-661
def test_binding_hash_is_deterministic():
    assert (
        hash_binding("session", "test-session")
        == hash_binding("session", "test-session")
    )


# TEST-662
def test_binding_namespaces_are_separated():
    assert (
        hash_binding("session", "same-value")
        != hash_binding("credentials", "same-value")
    )


# TEST-663
def test_different_sessions_have_different_bindings():
    assert (
        get_session_binding("session-one")
        != get_session_binding("session-two")
    )


# TEST-664
@pytest.mark.parametrize(
    "session_key",
    [
        None,
        "",
        123,
        True,
        [],
        {},
        b"session",
    ],
)
def test_invalid_session_binding_is_rejected(session_key):
    with pytest.raises(ValueError):
        get_session_binding(session_key)


# TEST-665
def test_recovery_code_generation_format():
    code = generate_recovery_code()

    assert re.fullmatch(
        r"[A-F0-9]{4}(?:-[A-F0-9]{4}){3}",
        code,
    )


# TEST-666
def test_recovery_code_generation_uses_eight_bytes():
    with patch(
        "apps.accounts.two_factor_recovery.secrets.token_hex",
        return_value="0123456789abcdef",
    ) as generator:
        assert (
            generate_recovery_code()
            == "0123-4567-89AB-CDEF"
        )

        generator.assert_called_once_with(8)


# TEST-667
@pytest.mark.parametrize(
    "code",
    [
        RECOVERY_CODE,
        RECOVERY_CODE.lower(),
        " " + RECOVERY_CODE + " ",
        "\t" + RECOVERY_CODE + "\n",
        "abcd-1234-Ef56-7890",
    ],
)
def test_recovery_code_normalization(code):
    assert normalize_recovery_code(code) == RECOVERY_CODE


# TEST-668
@pytest.mark.parametrize(
    "code",
    [
        None,
        True,
        123456,
        b"ABCD-1234-EF56-7890",
        [],
        {},
        "",
        "ABCD1234EF567890",
        "ABCD-1234-EF56",
        "ABCD-1234-EF56-78900",
        "ABCG-1234-EF56-7890",
        "ABCD_1234_EF56_7890",
        "ABCD-1234-EF56-7890\x00",
        "ABCD-1234-EF56-7890-extra",
        "ＡＢＣＤ-1234-EF56-7890",
        "A" * 65,
    ],
)
def test_invalid_recovery_code_formats(code):
    assert normalize_recovery_code(code) is None


# TEST-669
def test_recovery_hash_format():
    result = hash_recovery_code(
        user_id=USER_ID,
        code=RECOVERY_CODE,
    )

    assert re.fullmatch(r"[a-f0-9]{64}", result)
    assert result != RECOVERY_CODE


# TEST-670
def test_recovery_hash_normalizes_input():
    original = hash_recovery_code(
        user_id=USER_ID,
        code=RECOVERY_CODE,
    )

    normalized = hash_recovery_code(
        user_id=USER_ID,
        code=" " + RECOVERY_CODE.lower() + " ",
    )

    assert original == normalized


# TEST-671
def test_recovery_hash_is_user_bound():
    assert hash_recovery_code(
        user_id=42,
        code=RECOVERY_CODE,
    ) != hash_recovery_code(
        user_id=43,
        code=RECOVERY_CODE,
    )


# TEST-672
def test_different_recovery_codes_have_different_hashes():
    assert hash_recovery_code(
        user_id=USER_ID,
        code=RECOVERY_CODE,
    ) != hash_recovery_code(
        user_id=USER_ID,
        code="0000-0000-0000-0000",
    )


# TEST-673
def test_recovery_hash_depends_on_secret_key(settings):
    settings.SECRET_KEY = "first-test-secret"

    original = hash_recovery_code(
        user_id=USER_ID,
        code=RECOVERY_CODE,
    )

    settings.SECRET_KEY = "second-test-secret"

    assert hash_recovery_code(
        user_id=USER_ID,
        code=RECOVERY_CODE,
    ) != original


# TEST-674
@pytest.mark.parametrize(
    "code",
    [
        None,
        "",
        "123456",
        "invalid",
        123456,
    ],
)
def test_recovery_hash_rejects_invalid_input(code):
    with pytest.raises(ValueError):
        hash_recovery_code(
            user_id=USER_ID,
            code=code,
        )
