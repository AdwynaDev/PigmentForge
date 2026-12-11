import hashlib
from http.client import IncompleteRead
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import (
    check_password,
    identify_hasher,
    make_password,
)
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError

from .password_security import (
    NoRedirectHandler,
    PasswordSecurityUnavailable,
    fetch_password_range,
    is_password_compromised,
)
from .validators import (
    CompromisedPasswordValidator,
    MaximumLengthValidator,
)


SAFE_PASSWORD = "the forge awakens beneath distant stars"


@pytest.fixture(autouse=True)
def isolate_password_security_tests():
    cache.clear()

    try:
        yield
    finally:
        cache.clear()


@pytest.fixture
def safe_password_check():
    with patch(
        "apps.accounts.validators.is_password_compromised",
        return_value=False,
    ) as mocked_check:
        yield mocked_check


def build_api_response(content, status=200, headers=None):
    response = MagicMock()
    response.status = status
    response.headers = headers or {}
    response.read.return_value = content
    response.__enter__.return_value = response

    return response


def get_password_hash(password):
    return hashlib.sha1(
        password.encode("utf-8"),
        usedforsecurity=False,
    ).hexdigest().upper()


# TEST-074
def test_password_below_minimum_length(safe_password_check):
    with pytest.raises(ValidationError) as error:
        validate_password("a" * 14)

    assert "password_too_short" in [
        item.code for item in error.value.error_list
    ]


# TEST-075
def test_password_minimum_length(safe_password_check):
    validate_password("forge night sky")


# TEST-076
def test_password_maximum_length():
    validator = MaximumLengthValidator()

    validator.validate("a" * 128)


# TEST-077
def test_password_exceeds_maximum_length():
    validator = MaximumLengthValidator()

    with pytest.raises(ValidationError) as error:
        validator.validate("a" * 129)

    assert error.value.code == "password_too_long"


# TEST-078
def test_passphrase_accepted(safe_password_check):
    validate_password(SAFE_PASSWORD)


# TEST-079
def test_numeric_password_without_composition_rule(
    safe_password_check,
):
    validate_password("839472615028493761")


# TEST-080
def test_common_password_rejected(safe_password_check):
    with pytest.raises(ValidationError) as error:
        validate_password("password")

    assert "password_too_common" in [
        item.code for item in error.value.error_list
    ]


# TEST-081
def test_password_similar_to_username(safe_password_check):
    User = get_user_model()

    user = User(
        username="CustodesForgeGuardian",
        email="guardian@example.com",
    )

    with pytest.raises(ValidationError) as error:
        validate_password("CustodesForgeGuardian", user=user)

    assert "password_too_similar" in [
        item.code for item in error.value.error_list
    ]


# TEST-082
def test_argon2id_password_hashing():
    encoded = make_password(SAFE_PASSWORD)

    assert identify_hasher(encoded).algorithm == "argon2"
    assert encoded.startswith("argon2$argon2id$")
    assert encoded != SAFE_PASSWORD
    assert check_password(SAFE_PASSWORD, encoded)


# TEST-083
def test_argon2_random_salt():
    first_hash = make_password(SAFE_PASSWORD)
    second_hash = make_password(SAFE_PASSWORD)

    assert first_hash != second_hash
    assert check_password(SAFE_PASSWORD, first_hash)
    assert check_password(SAFE_PASSWORD, second_hash)


# TEST-084
def test_pbkdf2_backward_compatibility():
    encoded = make_password(
        SAFE_PASSWORD,
        hasher="pbkdf2_sha256",
    )

    assert check_password(SAFE_PASSWORD, encoded)


# TEST-085
def test_compromised_password_rejected():
    validator = CompromisedPasswordValidator()

    with patch(
        "apps.accounts.validators.is_password_compromised",
        return_value=True,
    ):
        with pytest.raises(ValidationError) as error:
            validator.validate(SAFE_PASSWORD)

    assert error.value.code == "password_compromised"


# TEST-086
def test_non_compromised_password_accepted():
    validator = CompromisedPasswordValidator()

    with patch(
        "apps.accounts.validators.is_password_compromised",
        return_value=False,
    ):
        validator.validate(SAFE_PASSWORD)


# TEST-087
def test_unavailable_security_service_rejected():
    validator = CompromisedPasswordValidator()

    with patch(
        "apps.accounts.validators.is_password_compromised",
        side_effect=PasswordSecurityUnavailable,
    ):
        with pytest.raises(ValidationError) as error:
            validator.validate(SAFE_PASSWORD)

    assert error.value.code == "password_security_unavailable"


# TEST-088
def test_invalid_length_skips_external_check():
    validator = CompromisedPasswordValidator()

    with patch(
        "apps.accounts.validators.is_password_compromised",
    ) as mocked_check:
        validator.validate("short")
        validator.validate("a" * 129)

    mocked_check.assert_not_called()


# TEST-089
def test_password_hash_prefix_only_transmitted():
    password_hash = get_password_hash(SAFE_PASSWORD)
    prefix = password_hash[:5]
    suffix = password_hash[5:]

    response = build_api_response(
        f"{suffix}:42\n".encode("ascii")
    )

    with patch(
        "apps.accounts.password_security.urlopen",
        return_value=response,
    ) as mocked_urlopen:
        assert is_password_compromised(SAFE_PASSWORD)

    request = mocked_urlopen.call_args.args[0]

    assert request.full_url == (
        f"https://api.pwnedpasswords.com/range/{prefix}"
    )
    assert SAFE_PASSWORD not in request.full_url
    assert password_hash not in request.full_url
    assert mocked_urlopen.call_args.kwargs["timeout"] == 3


# TEST-090
def test_api_padding_header():
    response = build_api_response(
        f"{'A' * 35}:10\n".encode("ascii")
    )

    with patch(
        "apps.accounts.password_security.urlopen",
        return_value=response,
    ) as mocked_urlopen:
        fetch_password_range("ABCDE")

    request = mocked_urlopen.call_args.args[0]
    headers = {
        key.lower(): value
        for key, value in request.header_items()
    }

    assert headers["add-padding"] == "true"


# TEST-091
def test_zero_count_padding_not_compromised():
    suffix = get_password_hash(SAFE_PASSWORD)[5:]

    response = build_api_response(
        f"{suffix}:0\n".encode("ascii")
    )

    with patch(
        "apps.accounts.password_security.urlopen",
        return_value=response,
    ):
        assert not is_password_compromised(SAFE_PASSWORD)


# TEST-092
def test_missing_hash_suffix_not_compromised():
    suffix = get_password_hash(SAFE_PASSWORD)[5:]
    other_suffix = "A" * 35

    if suffix == other_suffix:
        other_suffix = "B" * 35

    response = build_api_response(
        f"{other_suffix}:25\n".encode("ascii")
    )

    with patch(
        "apps.accounts.password_security.urlopen",
        return_value=response,
    ):
        assert not is_password_compromised(SAFE_PASSWORD)


# TEST-093
def test_password_range_cache():
    suffix = "A" * 35

    response = build_api_response(
        f"{suffix}:15\n".encode("ascii")
    )

    with patch(
        "apps.accounts.password_security.urlopen",
        return_value=response,
    ) as mocked_urlopen:
        first_result = fetch_password_range("ABCDE")
        second_result = fetch_password_range("ABCDE")

    assert first_result == second_result
    assert first_result[suffix] == 15
    mocked_urlopen.assert_called_once()


# TEST-094
def test_api_network_failure():
    with patch(
        "apps.accounts.password_security.urlopen",
        side_effect=URLError("Simulated network failure"),
    ):
        with pytest.raises(PasswordSecurityUnavailable):
            fetch_password_range("ABCDE")


# TEST-095
def test_api_timeout():
    with patch(
        "apps.accounts.password_security.urlopen",
        side_effect=TimeoutError,
    ):
        with pytest.raises(PasswordSecurityUnavailable):
            fetch_password_range("ABCDE")


# TEST-096
def test_api_malformed_response():
    response = build_api_response(b"invalid-response")

    with patch(
        "apps.accounts.password_security.urlopen",
        return_value=response,
    ):
        with pytest.raises(PasswordSecurityUnavailable):
            fetch_password_range("ABCDE")


# TEST-097
def test_api_empty_response():
    response = build_api_response(b"")

    with patch(
        "apps.accounts.password_security.urlopen",
        return_value=response,
    ):
        with pytest.raises(PasswordSecurityUnavailable):
            fetch_password_range("ABCDE")


# TEST-098
def test_api_oversized_response():
    response = build_api_response(b"A" * 200_001)

    with patch(
        "apps.accounts.password_security.urlopen",
        return_value=response,
    ):
        with pytest.raises(PasswordSecurityUnavailable):
            fetch_password_range("ABCDE")


# TEST-099
def test_invalid_hash_prefix():
    with pytest.raises(ValueError):
        fetch_password_range("INVALID")


# TEST-100
def test_http_redirect_handler():
    handler = NoRedirectHandler()

    result = handler.redirect_request(
        None,
        None,
        302,
        "Found",
        {},
        "http://example.com",
    )

    assert result is None


# TEST-101
def test_api_http_error():
    error = HTTPError(
        "https://api.pwnedpasswords.com/range/ABCDE",
        503,
        "Service unavailable",
        {},
        None,
    )

    with patch(
        "apps.accounts.password_security.urlopen",
        side_effect=error,
    ):
        with pytest.raises(PasswordSecurityUnavailable):
            fetch_password_range("ABCDE")


# TEST-102
def test_api_non_success_status():
    response = build_api_response(
        b"",
        status=302,
    )

    with patch(
        "apps.accounts.password_security.urlopen",
        return_value=response,
    ):
        with pytest.raises(PasswordSecurityUnavailable):
            fetch_password_range("ABCDE")


# TEST-103
def test_api_incomplete_read():
    response = build_api_response(b"")
    response.read.side_effect = IncompleteRead(b"partial")

    with patch(
        "apps.accounts.password_security.urlopen",
        return_value=response,
    ):
        with pytest.raises(PasswordSecurityUnavailable):
            fetch_password_range("ABCDE")


# TEST-104
def test_api_content_length_mismatch():
    response = build_api_response(
        f"{'A' * 35}:10\n".encode("ascii"),
        headers={"Content-Length": "999"},
    )

    with patch(
        "apps.accounts.password_security.urlopen",
        return_value=response,
    ):
        with pytest.raises(PasswordSecurityUnavailable):
            fetch_password_range("ABCDE")


# TEST-105
def test_api_duplicate_suffix_rejected():
    suffix = "A" * 35

    response = build_api_response(
        f"{suffix}:10\n{suffix}:20\n".encode("ascii")
    )

    with patch(
        "apps.accounts.password_security.urlopen",
        return_value=response,
    ):
        with pytest.raises(PasswordSecurityUnavailable):
            fetch_password_range("ABCDE")


# TEST-106
def test_api_invalid_encoding():
    response = build_api_response(b"\xff\xfe")

    with patch(
        "apps.accounts.password_security.urlopen",
        return_value=response,
    ):
        with pytest.raises(PasswordSecurityUnavailable):
            fetch_password_range("ABCDE")


# TEST-107
def test_cache_duration():
    suffix = "A" * 35

    response = build_api_response(
        f"{suffix}:10\n".encode("ascii")
    )

    with (
        patch(
            "apps.accounts.password_security.urlopen",
            return_value=response,
        ),
        patch(
            "apps.accounts.password_security.cache.set",
        ) as mocked_cache_set,
    ):
        fetch_password_range("ABCDE")

    mocked_cache_set.assert_called_once_with(
        "pigmentforge:pwned-passwords:v1:ABCDE",
        {suffix: 10},
        timeout=86400,
    )


# TEST-108
def test_api_failure_not_cached():
    with patch(
        "apps.accounts.password_security.urlopen",
        side_effect=URLError("Simulated failure"),
    ):
        with pytest.raises(PasswordSecurityUnavailable):
            fetch_password_range("ABCDE")

    assert cache.get(
        "pigmentforge:pwned-passwords:v1:ABCDE"
    ) is None


# TEST-109
def test_security_logging_without_sensitive_data(caplog):
    password_hash = get_password_hash(SAFE_PASSWORD)
    prefix = password_hash[:5]

    with patch(
        "apps.accounts.password_security.urlopen",
        side_effect=URLError(
            f"Simulated failure involving {password_hash}"
        ),
    ):
        with pytest.raises(PasswordSecurityUnavailable):
            is_password_compromised(SAFE_PASSWORD)

    assert "Password security verification unavailable." in caplog.text
    assert SAFE_PASSWORD not in caplog.text
    assert password_hash not in caplog.text
    assert prefix not in caplog.text


# TEST-110
@pytest.mark.django_db
def test_pbkdf2_automatic_upgrade_to_argon2id():
    User = get_user_model()

    user = User.objects.create_user(
        username="LegacyCustodes",
        email="legacy@example.com",
        password=SAFE_PASSWORD,
    )

    user.password = make_password(
        SAFE_PASSWORD,
        hasher="pbkdf2_sha256",
    )
    user.save(update_fields=["password"])

    assert identify_hasher(user.password).algorithm == "pbkdf2_sha256"

    assert user.check_password(SAFE_PASSWORD)

    user.refresh_from_db()

    assert identify_hasher(user.password).algorithm == "argon2"
    assert user.password.startswith("argon2$argon2id$")
