import hashlib
import re
import secrets


TOKEN_PATTERN = re.compile(
    r"\A[A-Za-z0-9_-]{43}\Z"
)


def generate_email_change_token():
    return secrets.token_urlsafe(32)


def is_valid_email_change_token(token):
    return (
        isinstance(token, str)
        and TOKEN_PATTERN.fullmatch(token) is not None
    )


def hash_email_change_token(token):
    if not is_valid_email_change_token(token):
        raise ValueError("Invalid email change token.")

    return hashlib.sha256(
        token.encode("ascii")
    ).hexdigest()
