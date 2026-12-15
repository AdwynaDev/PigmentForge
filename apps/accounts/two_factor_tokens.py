import hashlib
import hmac
import re
import secrets

from django.conf import settings


OTP_PATTERN = re.compile(r"\A[0-9]{6}\Z")


def generate_two_factor_code():
    return f"{secrets.randbelow(1_000_000):06d}"


def is_valid_two_factor_code(code):
    return (
        isinstance(code, str)
        and OTP_PATTERN.fullmatch(code) is not None
    )


def hash_two_factor_code(
    *,
    user_id,
    challenge_id,
    code,
):
    if not is_valid_two_factor_code(code):
        raise ValueError("Invalid verification code.")

    message = (
        f"pigmentforge:two-factor:"
        f"{user_id}:{challenge_id}:{code}"
    ).encode("utf-8")

    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()


def verify_two_factor_code(
    *,
    user_id,
    challenge_id,
    code,
    expected_hash,
):
    if not is_valid_two_factor_code(code):
        return False

    calculated_hash = hash_two_factor_code(
        user_id=user_id,
        challenge_id=challenge_id,
        code=code,
    )

    return hmac.compare_digest(
        calculated_hash,
        expected_hash,
    )
